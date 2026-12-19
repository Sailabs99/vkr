import csv
import json
import math
import re
import unicodedata
from pathlib import Path

from shapely.geometry import shape

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
REGISTRY = RAW.parent / "districts.csv"
PRICE_FILE = "metrexpert/obyavleniya-i-sdelki-moskva-2026.csv"
MAP_FILE = "boundaries/osm-timurkanaz.geojson"
AREA_FILE = "boundaries/gis-lab-2014.geojson"
OUTSIDE_SAMPLE = {"Новомосковский административный округ", "Троицкий административный округ"}
GROUPS = {
    "Транспорт": {"transit-count": "Станции метро, ж/д и крупные транспортные узлы"},
    "Образование": {"school-count": "Школы", "kindergarten-count": "Детские сады"},
    "Здравоохранение": {"clinic-count": "Поликлиники, больницы и врачебные кабинеты", "pharmacy-count": "Аптеки"},
    "Озеленение": {"green-count": "Парки и сады"},
    "Спорт и досуг": {"sport-count": "Спортивные объекты", "cafe-food-count": "Кафе, рестораны и точки быстрого питания"},
}
# Сохраняем ключи старого API. В снимке есть только округлённые плотности.
LEGACY_FLAGS = (
    "Станции или крупные транспортные узлы",
    "Парки или сады в данных OSM",
    "Спортобъекты в данных OSM",
    "Поликлиники, больницы или врачебные кабинеты",
)
REQUIREMENTS: tuple[str, ...] = ()
REQUIREMENT_ALIASES = {
    "Станции в данных OSM": "Станции или крупные транспортные узлы",
    "Поликлиники или больницы в данных OSM": "Поликлиники, больницы или врачебные кабинеты",
}


def district_key(name):
    name = unicodedata.normalize("NFKC", name).strip().casefold().replace("ё", "е")
    name = re.sub(r"^(?:муниципальный округ|район)\s+|\s+район$", "", name)
    return "".join(char for char in name if char.isalnum())


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"Пустой или повторяющийся заголовок: {path.name}")
        rows = []
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Неверное число полей: {path.name}, строка {reader.line_num}")
            rows.append(row)
        return rows


def district_areas(source: dict, expected: set[str]) -> dict[str, str]:
    """Используем только подписи округов GIS-Lab, без исторической геометрии."""
    areas = {}
    for feature in source["features"]:
        props = feature["properties"]
        if props["TYPE_MO"] != "Муниципальный округ":
            continue
        key = district_key(props["NAME"])
        area = props["NAME_AO"]
        if key not in expected or key in areas or not isinstance(area, str) or not area.strip():
            raise ValueError(f"Ошибка сопоставления округа: {key}")
        areas[key] = area.strip()
    if set(areas) != expected:
        raise ValueError(f"Не найден округ для районов: {sorted(expected - set(areas))}")
    return areas


def load_data(raw=RAW, registry=REGISTRY):
    labels = {key: title for group in GROUPS.values() for key, title in group.items()}
    catalog = json.loads((raw / "realstat" / "catalog.json").read_bytes())
    metadata = {}
    for entry in catalog["datasets"]:
        metric = entry["indicator"]
        if entry["context"] != "msk" or metric not in labels:
            continue
        if metric in metadata or entry["unit"] != "на км²":
            raise ValueError(f"Некорректное описание в каталоге: {metric}")
        metadata[metric] = entry
    if set(metadata) != set(labels):
        raise ValueError("Каталог не описывает все показатели")

    districts = {}
    ids, slugs = set(), set()
    for row in csv_rows(registry):
        key = district_key(row["name"])
        uid, slug = row["district_id"], row["slug"]
        if (not key or key in districts or uid in ids or slug in slugs
                or not re.fullmatch(r"msk-[0-9]{3}", uid)
                or not re.fullmatch(r"[а-яё0-9]+(?:-[а-яё0-9]+)*", slug)):
            raise ValueError(f"Ошибка справочника районов: {row}")
        ids.add(uid)
        slugs.add(slug)
        districts[key] = {"id": key, "district_id": uid, "slug": slug, "name": row["name"],
                          "metrics": {}, "price": None, "listing_count": None}
    areas = district_areas(json.loads((raw / AREA_FILE).read_bytes()), set(districts))
    for key, district in districts.items():
        district["area"] = areas[key]
    for metric in labels:
        expected = set(districts)
        seen = set()
        for row in csv_rows(raw / "realstat" / f"{metric}.csv"):
            name = row["Район"]
            key = district_key(name)
            cell = row["Значение"].strip()
            try:
                value = float(cell) if cell else None
            except ValueError as error:
                raise ValueError(f"Неверное число {metric}: {name}") from error
            if key not in expected or key in seen or (value is not None and (not math.isfinite(value) or value < 0)):
                raise ValueError(f"Некорректная запись {metric}: {name}")
            seen.add(key)
            if row["Единица измерения"] != "на км²":
                raise ValueError(f"Неверная единица измерения: {metric}")
            districts[key]["metrics"][metric] = value
        if not seen or len(seen) != metadata[metric]["rows"] or expected != seen:
            raise ValueError(f"Охват {metric}: {len(seen)} строк, в каталоге {metadata[metric]['rows']}, "
                             f"нет ключей {sorted(expected - seen)}")
    price_keys = set()
    for row in csv_rows(raw / PRICE_FILE):
        key = district_key(row["Район"])
        price = int(row["Объявления, медиана ₽/м²"])
        count = int(row["Объявлений"])
        if key in price_keys or key not in districts or price <= 0 or count <= 0:
            raise ValueError(f"Некорректная запись цены: {row['Район']}")
        price_keys.add(key)
        districts[key].update(price=price, listing_count=count)

    source = json.loads((raw / MAP_FILE).read_bytes())
    if source.get("type") != "FeatureCollection" or "crs" in source:
        raise ValueError("Ожидается GeoJSON RFC 7946 (WGS 84, долгота и широта)")
    features = {}
    skipped = []
    for feature in source["features"]:
        if feature.get("type") != "Feature" or not isinstance(feature.get("geometry"), dict):
            raise ValueError("Некорректный объект GeoJSON")
        name = feature["properties"]["district"]
        if name in OUTSIDE_SAMPLE and name not in skipped:
            skipped.append(name)
            continue
        key = district_key(name)
        if key not in districts:
            raise ValueError(f"Граница вне справочника: {name}")
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in {"Polygon", "MultiPolygon"} or geometry.is_empty:
            raise ValueError(f"Нет полигона района: {key}")
        west, south, east, north = geometry.bounds
        if key in features or not geometry.is_valid or not (36 < west < east < 39 and 54 < south < north < 57):
            raise ValueError(f"Некорректная геометрия: {key}")
        features[key] = {"type": "Feature", "properties": {"id": key, "district_id": districts[key]["district_id"]},
                         "geometry": feature["geometry"]}
    if set(features) != set(districts):
        raise ValueError("Состав районов в статистике и на карте различается")
    for district in districts.values():
        district["flags"] = dict.fromkeys(LEGACY_FLAGS, None)
    return (
        list(districts.values()),
        {"type": "FeatureCollection", "features": list(features.values()), "skipped": skipped},
        {slug: {"label": label, "updated": metadata[slug]["updated"],
                "source": "https://www.real-stats.ru/reyting/msk/" + slug + "/",
                "url": metadata[slug]["csv"], "origin": metadata[slug]["source"],
                "period": metadata[slug]["observation_period"], "unit": metadata[slug]["unit"],
                "direction": "max", "aggregation": "Готовая плотность РеалСтат"}
         for slug, label in labels.items()},
    )
