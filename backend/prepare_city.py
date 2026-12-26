"""Подготовить обезличенный слой районов из локальных выгрузок, без сетевых запросов."""
import argparse
import hashlib
import json
import os
import zipfile
from collections import Counter
from pathlib import Path

from shapely import STRtree
from shapely.geometry import shape

from .data import CITY, RAW, REGISTRY, csv_rows, district_key

DATASETS = {
    2039: ("areas", "2025-02-03", "территориальные единицы"),
    624: ("metro", "2026-12-21", "входы и выходы метро"),
    62890: ("rail", "2026-01-23", "проходы железнодорожных станций"),
    503: ("adult", "2026-12-25", "записи о взрослых поликлиниках"),
    505: ("child", "2026-12-25", "записи о детских поликлиниках"),
    629: ("sport", "2026-12-08", "записи о спортивных объектах"),
    1465: ("park", "2026-12-26", "парковые территории"),
}
RECEIVED = "2026-12-26"


def read_register(folder: Path, number: int, sources: dict) -> list[dict]:
    key, date, unit = DATASETS[number]
    archive = folder / f"mos-{number}.zip"
    passport = json.loads((folder / f"meta_{number}.json").read_text(
        encoding="cp1251" if number == 62890 else "utf-8-sig"))
    with zipfile.ZipFile(archive) as z:
        filename, = z.namelist()
        expected = {f"data-{number}-{d}.json" for d in (date, "-".join(reversed(date.split("-"))))}
        if filename not in expected or passport["modified"] not in ("", date):
            raise ValueError(f"Другая версия набора {number}: {filename}")
        rows = json.loads(z.read(filename).decode("cp1251" if number in (2039, 62890) else "utf-8-sig"))
    keys = [row["global_id"] for row in rows]
    if not keys or None in keys or len(set(keys)) != len(keys):
        raise ValueError(f"Пустой набор или дубли global_id: {number}")
    sources[key] = dict(origin=passport["creator"], url=f"https://data.mos.ru/opendata/{number}",
                        updated=date, received=RECEIVED, period=f"Срез реестра от {date}", unit=unit,
                        terms="Открытые данные Правительства Москвы. Указывать поставщика и ссылку на набор.",
                        version=filename, sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), rows=len(rows))
    return rows


def classify(rows: list[dict]) -> dict[str, dict]:
    areas = {r["Kod"][:2]: r["Name"].removesuffix(" административный округ")
             for r in rows if r["Type"] == "02"}
    if len(areas) != 12 or len({r["Kod"] for r in rows}) != len(rows):
        raise ValueError("Неполный справочник округов или дубли кодов ОМК")
    districts = {}
    for r in rows:
        if r["Type"] == "02":
            continue
        key, code = district_key(r["Name"]), r["Kod"]
        if r["Type"] != "03" or not key or key in districts or not areas.get(code[:2]):
            raise ValueError(f"Неоднозначная запись ОМК: {code}")
        districts[key] = dict(area=areas[code[:2]], omk=code, counts={})
    return districts


def extract_boundaries(path: Path) -> list[dict]:
    # osmium требуется только для повторной подготовки исходного PBF.
    import osmium
    factory = osmium.geom.GeoJSONFactory()
    features = []

    class Districts(osmium.SimpleHandler):
        def area(self, obj):
            if obj.tags.get("admin_level") == "8" and obj.tags.get("boundary") == "administrative":
                features.append(dict(type="Feature", properties=dict(
                    name=obj.tags["name"], osm_id=obj.orig_id(), version=obj.version,
                    timestamp=str(obj.timestamp), osm_type="way" if obj.from_way() else "relation"),
                    geometry=json.loads(factory.create_multipolygon(obj))))

    # Нативная библиотека Windows не открывает кириллицу в пути к PBF.
    filename = os.path.relpath(path) if path.drive == Path.cwd().drive else str(path)
    if filename.isascii():
        Districts().apply_file(filename, locations=True, idx="flex_mem")
    else:
        Districts().apply_buffer(path.read_bytes(), "pbf", locations=True, idx="flex_mem")
    return features


def checked_geometry(geo: dict, types: tuple[str, ...]):
    geom = shape(geo)
    if geom.is_empty or geom.geom_type not in types:
        raise ValueError(f"Неверный тип геометрии: {geom.geom_type}")
    west, south, east, north = geom.bounds
    if not (36 < west <= east < 39 and 54 < south <= north < 57):
        raise CoordinateError("Координаты вне московского региона, проверьте WGS 84")
    return geom


class CoordinateError(ValueError):
    """Координаты источника непригодны для пространственного соединения."""


def addresses(row: dict) -> set[str]:
    result = set()
    for item in row.get("ObjectAddress") or [row]:
        value = item.get("District")
        for name in value if isinstance(value, list) else [value]:
            if name:
                result.add(district_key(name))
    return result


def prepare(folder: Path) -> dict:
    sources = {}
    districts = classify(read_register(folder, 2039, sources))
    sample = {district_key(r["name"]) for r in csv_rows(REGISTRY)}
    if not sample <= districts.keys():
        raise ValueError("Не все районы проекта найдены в ОМК")
    path = folder / "moscow.pbf"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != "0bfdb0fe07ababdaa2c56e0eebfe9a4a655f932a4d5b47010fd584a4f3a81c19":
        raise ValueError("Версия PBF изменилась, требуется повторная проверка")
    sources["boundaries"] = dict(
        origin="© OpenStreetMap contributors / Geo2day", terms="ODbL 1.0, https://www.openstreetmap.org/copyright",
        url="https://geo2day.com/russia/central_federal_district/moscow.pbf", updated=RECEIVED,
        period=RECEIVED, received=RECEIVED, unit="градусы WGS 84", version="OSM 2026-12-26", sha256=digest,
        usage="Слой OSM для иллюстрации и привязки выходов. Проверки и расхождение MD5 описаны в ROADMAP.md.")
    features = extract_boundaries(path)
    keys = [district_key(f["properties"]["name"]) for f in features]
    if len(keys) != len(set(keys)) or set(keys) != set(districts):
        raise ValueError("Состав районов OSM и ОМК различается")
    shapes = [checked_geometry(f["geometry"], ("Polygon", "MultiPolygon")) for f in features]
    tree = STRtree(shapes)
    for i, geom in enumerate(shapes):
        if not geom.is_valid or any(i < j and geom.intersection(shapes[j]).area > 1e-12
                                    for j in tree.query(geom)):
            raise ValueError(f"Некорректная или пересекающаяся граница {keys[i]}")

    audit = {}
    for number, (kind, _, _) in DATASETS.items():
        if number == 2039:
            continue
        counts = Counter()
        omitted = Counter()
        for row in read_register(folder, number, sources):
            if ((kind in ("metro", "rail") and row["ObjectStatus"] != "действует") or
                    (kind in ("adult", "child") and row["CloseFlag"] != "действует")):
                omitted["inactive_or_unknown"] += 1
                continue
            names = addresses(row)
            if names - districts.keys():
                raise ValueError(f"Неизвестный район в наборе {number}: {names}")
            geo = row["geoData"]
            if isinstance(geo, list):
                geo, = geo
            types = {"metro": ("Point",), "rail": ("Point",), "park": ("MultiPolygon",)}
            try:
                geom = checked_geometry(geo, types.get(kind, ("MultiPoint",)))
            except CoordinateError:
                # Для поликлиник используем район из адреса, координаты не публикуем.
                if kind not in ("adult", "child") or not names:
                    raise
                omitted["coordinates_only"] += 1
                geom = None
            if geom is not None and not geom.is_valid:
                omitted["invalid_geometry"] += 1
                continue
            if kind in ("metro", "rail"):
                hit = {keys[i] for i in tree.query(geom, predicate="within")}
                if len(hit) != 1 or (kind == "metro" and names != hit):
                    omitted["unresolved_location"] += 1
                    continue
                names = hit
            if not names:
                omitted["no_district"] += 1
            elif not names & sample:
                omitted["outside_sample"] += 1
            counts.update(names)
        audit[kind] = dict(omitted)
        for key in sample:
            districts[key]["counts"][kind] = counts.get(key)

    for key, feature in zip(keys, features):
        feature["properties"].update(districts[key])
    return dict(type="FeatureCollection", features=features, sources=sources, audit=audit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=RAW / "city")
    args = parser.parse_args()
    result = prepare(args.folder)
    CITY.parent.mkdir(exist_ok=True)
    CITY.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    print(result["audit"])
