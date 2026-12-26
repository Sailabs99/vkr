"""Подготовить ценовой срез для ВКР из сохранённой страницы, не исполняя JavaScript."""
import csv
import hashlib
import json

from .data import PRICE_FILE, RAW, REGISTRY, csv_rows, district_key

PAGE = RAW / "mskatlas" / "housing-2026-11-07.html"
PAGE_SHA256 = "0cf818c554d2b7d44d42c80e846a334036767b11525ad9c0761f39066bef6a1a"


def extract_prices(html: str, registry: list[dict]) -> list[tuple[str, str, int, int]]:
    marker = "const DATA = "
    if "7 ноября 2026" not in html or html.count(marker) != 1:
        raise ValueError("Не подтверждены дата или структура страницы Атласа")
    data, _ = json.JSONDecoder().raw_decode(html.split(marker, 1)[1].lstrip())
    if data["type"] != "FeatureCollection":
        raise ValueError("Ожидается коллекция районов Атласа")
    prices = {}
    for feature in data["features"]:
        props = feature["properties"]
        key = district_key(props["n"])
        price, count = props["v"], props["cnt"]
        if not key or key in prices or any(type(v) is not int or v <= 0 for v in (price, count)):
            raise ValueError(f"Дубль или неверные цены и количество объявлений: {key}")
        prices[key] = price, count
    expected = {district_key(row["name"]) for row in registry}
    if len(expected) != len(registry) or prices.keys() != expected:
        raise ValueError(f"Проверить районы Атласа и справочника: {prices.keys() ^ expected}")
    return [(r["district_id"], r["name"], *prices[district_key(r["name"])]) for r in registry]


if __name__ == "__main__":
    raw = PAGE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PAGE_SHA256:
        raise ValueError("Исходная страница изменилась. Проверьте дату и методику перед обновлением.")
    rows = extract_prices(raw.decode("utf-8"), csv_rows(REGISTRY))
    PRICE_FILE.parent.mkdir(exist_ok=True)
    with PRICE_FILE.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["district_id", "Район", "Медиана предложения, ₽/м²", "Объявлений в выдаче"])
        writer.writerows(rows)
    print(f"Атлас Москвы · 07.11.2026 · {len(rows)} районов")
