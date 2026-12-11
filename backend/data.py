import csv
import json
import math
import re
import unicodedata
from pathlib import Path

from shapely.geometry import shape

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
GROUPS = {
    "Транспорт": {"transit-count": "Станции метро, ж/д и крупные транспортные узлы"},
    "Образование": {"school-count": "Школы", "kindergarten-count": "Детские сады"},
    "Здравоохранение": {"clinic-count": "Поликлиники, больницы и врачебные кабинеты", "pharmacy-count": "Аптеки"},
    "Озеленение": {"green-count": "Парки и сады"},
    "Спорт и досуг": {"sport-count": "Спортивные объекты", "cafe-food-count": "Кафе, рестораны и точки быстрого питания"},
}
REQUIREMENTS = {
    "Станции или крупные транспортные узлы": "transit-count",
    "Парки или сады в данных OSM": "green-count",
    "Спортобъекты в данных OSM": "sport-count",
    "Поликлиники, больницы или врачебные кабинеты": "clinic-count",
}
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
        return list(csv.DictReader(file))


def load_data(raw=RAW):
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
    for metric in labels:
        expected = set(districts)
        seen = set()
        for row in csv_rows(raw / "realstat" / f"{metric}.csv"):
            name = row["Район"]
            key = district_key(name)
            value = float(row["Значение"])
            if not key or key in seen or not math.isfinite(value) or value < 0:
                raise ValueError(f"Некорректная запись {metric}: {name}")
            seen.add(key)
            district = districts.setdefault(key, {
                "id": key, "name": name, "metrics": {}, "price": None, "listing_count": None,
            })
            if row["Единица измерения"] != "на км²":
                raise ValueError(f"Неверная единица измерения: {metric}")
            district["metrics"][metric] = value
        if not seen or len(seen) != metadata[metric]["rows"] or (expected and expected != seen):
            raise ValueError(f"Неполный набор районов: {metric}")
    price_keys = set()
    for row in csv_rows(raw / "metrexpert" / "obyavleniya-i-sdelki-moskva-2026.csv"):
        key = district_key(row["Район"])
        price = int(row["Объявления, медиана ₽/м²"])
        count = int(row["Объявлений"])
        if key in price_keys or key not in districts or price <= 0 or count <= 0:
            raise ValueError(f"Некорректная запись цены: {row['Район']}")
        price_keys.add(key)
        districts[key].update(price=price, listing_count=count)

    source = json.loads((raw / "boundaries" / "osm-timurkanaz.geojson").read_bytes())
    if source.get("type") != "FeatureCollection":
        raise ValueError("Границы должны быть коллекцией объектов GeoJSON")
    features = {}
    for feature in source["features"]:
        key = district_key(feature["properties"]["district"])
        if key not in districts:
            continue
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in {"Polygon", "MultiPolygon"} or geometry.is_empty:
            raise ValueError(f"Нет полигона района: {key}")
        west, south, east, north = geometry.bounds
        if key in features or not geometry.is_valid or not (36 < west < east < 39 and 54 < south < north < 57):
            raise ValueError(f"Некорректная геометрия: {key}")
        features[key] = {"type": "Feature", "properties": {"id": key}, "geometry": feature["geometry"]}
    if set(features) != set(districts):
        raise ValueError("Состав районов в статистике и на карте различается")
    for district in districts.values():
        district["flags"] = {
            label: True if district["metrics"][metric] > 0 else None
            for label, metric in REQUIREMENTS.items()
        }
    return (
        list(districts.values()),
        {"type": "FeatureCollection", "features": list(features.values())},
        {slug: {"label": label, "updated": metadata[slug]["updated"],
                "source": "https://www.real-stats.ru/reyting/msk/" + slug + "/"}
         for slug, label in labels.items()},
    )
