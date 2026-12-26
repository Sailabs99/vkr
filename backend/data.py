import csv
import json
import math
import re
import unicodedata
from pathlib import Path

from shapely.geometry import shape

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"
REGISTRY = RAW.parent / "districts.csv"
PRICE_FILE = RAW.parent / "processed" / "mskatlas-2026-11-07.csv"
PUBLIC_PRICE_FILE = "metrexpert/obyavleniya-i-sdelki-moskva-2026.csv"
CITY = RAW.parent / "processed" / "city-2026-12-26.geojson"
SCHOOL_FILE = "realstat/school-rating-score.csv"
OUTSIDE_SAMPLE = {"бекасово", "вороново", "коммунарка", "краснопахорский", "троицк", "филимонковский", "щербинка"}
GROUPS = {
    "Транспорт": {"transit-count": "Станции метро, ж/д и крупные транспортные узлы"},
    "Образование": {"school-count": "Школы", "kindergarten-count": "Детские сады"},
    "Здравоохранение": {"clinic-count": "Поликлиники, больницы и врачебные кабинеты", "pharmacy-count": "Аптеки"},
    "Озеленение": {"green-count": "Парки и сады"},
    "Спорт и досуг": {"sport-count": "Спортивные объекты", "cafe-food-count": "Кафе, рестораны и точки быстрого питания"},
}
TRANSPORT = "Метро или ж/д"
SCHOOL = "Школа в рейтинге RAEX"
PARK = "Парковая территория"
SPORT = "Спортивный объект"
CLINIC = "Поликлиника"
REQUIREMENTS = (TRANSPORT, SCHOOL, PARK, SPORT, CLINIC)


def presence(counts: dict, school_score: float) -> dict[str, bool | None]:
    # Неполные реестры подтверждают наличие. Пропуски и нулевой балл не доказывают отсутствие.
    return {
        TRANSPORT: True if counts["metro"] or counts["rail"] else None,
        SCHOOL: True if school_score > 0 else None,
        PARK: True if counts["park"] else None,
        SPORT: True if counts["sport"] else None,
        CLINIC: True if counts["adult"] or counts["child"] else None,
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


def school_scores(path: Path, expected: set[str]) -> dict[str, float]:
    scores = {}
    for row in csv_rows(path):
        key = district_key(row["Район"])
        score = float(row["Значение"])
        if key in scores or row["Единица измерения"] != "балл" or not math.isfinite(score) or score < 0:
            raise ValueError(f"Ошибка показателя RAEX: {key}")
        scores[key] = score
    if set(scores) != expected:
        raise ValueError("Различается состав районов RAEX и справочника")
    return scores


def price_path(raw: Path) -> Path:
    """Выбираем целый срез. Ошибки в локальной таблице не заменяются другими ценами."""
    return PRICE_FILE if PRICE_FILE.is_file() else raw / PUBLIC_PRICE_FILE


def apply_prices(districts: dict, rows: list[dict], *, atlas: bool = True) -> None:
    prices = {}
    for row in rows:
        key = district_key(row["Район"])
        price = int(row["Медиана предложения, ₽/м²"] if atlas else row["Объявления, медиана ₽/м²"])
        count = int(row["Объявлений в выдаче"] if atlas else row["Объявлений"])
        if (key in prices or key not in districts or (atlas and row["district_id"] != districts[key]["district_id"])
                or price <= 0 or count <= 0):
            raise ValueError(f"Некорректная запись цены: {row['Район']}")
        prices[key] = price, count
    if atlas and prices.keys() != districts.keys():
        raise ValueError(f"Нет цен Атласа для районов: {sorted(districts.keys() - prices.keys())}")
    if not atlas and len(prices) != 20:
        raise ValueError("В срезе МетрЭксперта от 12.10.2026 ожидается 20 районов")
    for key, (price, count) in prices.items():
        districts[key].update(price=price, listing_count=count)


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
    schools = school_scores(raw / SCHOOL_FILE, set(districts))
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
    prices = price_path(raw)
    apply_prices(districts, csv_rows(prices), atlas=prices == PRICE_FILE)

    source = json.loads(CITY.read_bytes())
    if source.get("type") != "FeatureCollection" or "crs" in source:
        raise ValueError("Ожидается GeoJSON RFC 7946 (WGS 84, долгота и широта)")
    features = {}
    skipped = []
    for feature in source["features"]:
        if feature.get("type") != "Feature" or not isinstance(feature.get("geometry"), dict):
            raise ValueError("Некорректный объект GeoJSON")
        props = feature["properties"]
        name = props["name"]
        key = district_key(name)
        if key in OUTSIDE_SAMPLE and key not in skipped:
            skipped.append(key)
            continue
        if key not in districts:
            raise ValueError(f"Граница вне справочника: {name}")
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in {"Polygon", "MultiPolygon"} or geometry.is_empty:
            raise ValueError(f"Нет полигона района: {key}")
        west, south, east, north = geometry.bounds
        if key in features or not geometry.is_valid or not (36 < west < east < 39 and 54 < south < north < 57):
            raise ValueError(f"Некорректная геометрия: {key}")
        counts = props["counts"]
        if (set(counts) != {"metro", "rail", "adult", "child", "park", "sport"}
                or any(n is not None and (type(n) is not int or n <= 0) for n in counts.values())
                or not props["area"] or not re.fullmatch(r"[0-9]{4}", props["omk"])):
            raise ValueError(f"Ошибка в данных реестров: {name}")
        districts[key].update(area=props["area"], omk=props["omk"], infrastructure=counts,
                              school_score=schools[key], flags=presence(counts, schools[key]))
        features[key] = {"type": "Feature", "properties": {"id": key, "district_id": districts[key]["district_id"]},
                         "geometry": feature["geometry"]}
    if set(features) != set(districts) or set(skipped) != OUTSIDE_SAMPLE:
        raise ValueError("Состав районов в статистике и на карте различается")
    return (
        list(districts.values()),
        {"type": "FeatureCollection", "features": list(features.values()), "skipped": skipped, "audit": source["audit"]},
        {slug: {"label": label, "updated": metadata[slug]["updated"],
                "source": "https://www.real-stats.ru/reyting/msk/" + slug + "/",
                "url": metadata[slug]["csv"], "origin": metadata[slug]["source"],
                "period": metadata[slug]["observation_period"], "unit": metadata[slug]["unit"],
                "direction": "max", "aggregation": "Готовая плотность РеалСтат"}
         for slug, label in labels.items()},
    )
