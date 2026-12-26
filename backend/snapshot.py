"""Проверка и сохранение версий районных агрегатов отдельно от аккаунтов."""
import argparse
import csv
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .data import CITY, GROUPS, SCHOOL_FILE, PRICE_FILE, RAW, REGISTRY, REQUIREMENTS, load_data, price_path
from .ranking import prepare_model
from .prepare_prices import PAGE_SHA256

SOURCES = {
    "densities": {"origin": "РеалСтат / OpenStreetMap", "url": "https://www.real-stats.ru/data/",
                  "terms": "Указать РеалСтат и OSM (ODbL). Условия публикации производной БД требуют сверки.",
                  "received": None},
    "price": {"origin": "Атлас Москвы", "primary": "Объявления Циана, вторичное жильё",
              "url": "https://www.mskatlas.ru/housing.html", "primary_url": "https://www.cian.ru/",
              "period": "2026-11-07", "updated": None, "received": "2026-12-26",
              "version": "mskatlas-2026-11-07", "page_sha256": PAGE_SHA256,
              "terms": "Локальная учебная работа с указанием источника. Открытая лицензия не подтверждена.",
              "unit": "₽/м²", "aggregation": "Медиана цены предложения по выборке до 84 свежих объявлений на район",
              "listing_count": "Число объявлений во всей выдаче на дату сбора"},
    "schools": {"origin": "РеалСтат / RAEX топ-500 школ, 2025", "period": "2025",
                "url": "https://www.real-stats.ru/data/export/msk/school-rating-score.csv",
                "updated": "2026-06-29", "received": "2026-12-26", "unit": "балл",
                "terms": "CC BY 4.0, указать РеалСтат и первоисточник",
                "usage": "Только положительная сумма баллов подтверждает наличие в наборе РеалСтат."},
}


def database_path() -> Path:
    return Path(os.environ.get("VKR_DATA_DB") or RAW.parent / "analytics.sqlite3")


def encode(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def manifest(raw: Path, registry: Path) -> dict:
    files = ["realstat/catalog.json", SCHOOL_FILE]
    files.extend(f"realstat/{key}.csv" for group in GROUPS.values() for key in group)
    paths = {name: raw / name for name in files}
    paths["districts.csv"] = registry
    paths[CITY.name] = CITY
    prices = price_path(raw)
    paths[prices.name] = prices
    sources = {**SOURCES, **json.loads(CITY.read_bytes())["sources"]}
    if prices != PRICE_FILE:
        sources["price"] = {
            "origin": "МетрЭксперт", "version": "metrexpert-2026-10-12",
            "url": "https://xn--e1aaogredfgg9i.xn--p1ai/issledovaniya/obyavleniya-i-sdelki-moskva-2026",
            "period": "2026-10-12", "updated": None, "received": None,
            "terms": "CC BY 4.0", "unit": "₽/м²",
            "aggregation": "Медиана цен предложения на вторичные 1–3-комнатные квартиры",
            "listing_count": "Число объявлений в выборке",
        }
    return {"schema": 4, "formula": "wsm-2", "groups": GROUPS, "sources": sources,
            "requirements": list(REQUIREMENTS),
            "sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}}


def import_snapshot(path: Path, raw: Path = RAW, registry: Path = REGISTRY) -> dict:
    meta = manifest(raw, registry)
    version = hashlib.sha256(encode(meta).encode()).hexdigest()
    districts, geometry, metrics = load_data(raw, registry)
    if meta != manifest(raw, registry):
        raise ValueError("Исходные файлы изменились во время импорта")
    model = prepare_model(districts, GROUPS)
    if not model.active:
        raise ValueError("Нет доступных групп для расчёта")
    coverage = {key: sum(d["metrics"][key] is not None for d in districts) for key in metrics}
    report = {
        "version": version, "districts": len(districts), "polygons": len(geometry["features"]),
        "areas": len({d["area"] for d in districts}),
        "skipped": geometry["skipped"], "prices": sum(d["price"] is not None for d in districts),
        "city_audit": geometry["audit"],
        "confirmed": {label: sum(d["flags"][label] is True for d in districts) for label in REQUIREMENTS},
        "coverage": coverage, "active": model.active, "disabled": model.disabled,
        "disabled_groups": [group for group in GROUPS if group not in model.active],
    }
    features = {f["properties"]["district_id"]: f for f in geometry["features"]}
    rows = [(version, d["district_id"], d["slug"], encode(d), encode(features[d["district_id"]]))
            for d in districts]
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS snapshots(
            version TEXT PRIMARY KEY, metadata TEXT NOT NULL, metrics TEXT NOT NULL,
            report TEXT NOT NULL, imported_utc TEXT DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS districts(
            version TEXT REFERENCES snapshots(version), district_id TEXT NOT NULL, slug TEXT NOT NULL,
            payload TEXT NOT NULL, feature TEXT NOT NULL,
            PRIMARY KEY(version, district_id), UNIQUE(version, slug))""")
        header = (encode(meta), encode(metrics), encode(report))
        inserted = db.execute("""INSERT INTO snapshots(version, metadata, metrics, report)
            VALUES (?, ?, ?, ?) ON CONFLICT(version) DO NOTHING""",
            (version, *header)).rowcount
        if inserted:
            db.executemany("INSERT INTO districts VALUES (?, ?, ?, ?, ?)", rows)
        else:
            saved_header = db.execute("SELECT metadata, metrics, report FROM snapshots WHERE version=?",
                                      (version,)).fetchone()
            stored = db.execute("SELECT * FROM districts WHERE version=? ORDER BY district_id", (version,))
            if saved_header != header or stored.fetchall() != sorted(rows):
                raise ValueError("Данные в БД расходятся со снимком")
    return report


def read_snapshot(path: Path, version: str) -> tuple[dict, dict]:
    with closing(sqlite3.connect(path)) as db:
        metadata, metrics, report = db.execute(
            "SELECT metadata, metrics, report FROM snapshots WHERE version=?", (version,)).fetchone()
        rows = db.execute("SELECT payload, feature FROM districts WHERE version=? ORDER BY district_id",
                          (version,)).fetchall()
    data = {"version": version, "metadata": json.loads(metadata), "metrics": json.loads(metrics),
            "report": json.loads(report), "districts": [json.loads(row[0]) for row in rows]}
    geometry = {"type": "FeatureCollection", "version": version,
                "features": [json.loads(row[1]) for row in rows]}
    return data, geometry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=database_path())
    args = parser.parse_args()
    try:
        report = import_snapshot(args.db)
    except (OSError, csv.Error, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Ошибка импорта: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
