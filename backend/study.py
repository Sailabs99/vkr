"""Подготовить локальную таблицу для сравнения способов подбора по STUDY.md."""
import csv
from pathlib import Path
from typing import TextIO

from .data import GROUPS, RAW
from .ranking import prepare_model
from .snapshot import database_path, import_snapshot, read_snapshot


def write_table(snapshot: dict, stream: TextIO) -> None:
    districts = snapshot["districts"]
    model = prepare_model(districts, GROUPS)
    writer = csv.writer(stream, delimiter=";")
    writer.writerow(["Район", "Медиана, ₽/м²", *model.active, "Версия"])
    for district in sorted(districts, key=lambda d: d["name"].casefold().replace("ё", "е")):
        scores = model.scores[district["id"]]
        # Выводим оценки отдельных групп на шкале 0–100 без предварительного отбора.
        points = [str(100 * scores[key]).replace(".", ",") if scores[key] is not None else ""
                  for key in model.active]
        writer.writerow([district["name"], district["price"], *points, snapshot["version"]])


def export_table(folder: Path) -> Path:
    db = database_path()
    report = import_snapshot(db)
    snapshot, _ = read_snapshot(db, report["version"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"study-{report['version'][:12]}.csv"
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        write_table(snapshot, stream)
    return path


if __name__ == "__main__":
    try:
        print(export_table(RAW.parent / "processed"))
    except FileExistsError as error:
        print(f"Таблица уже существует, файл сохранён без изменений: {error.filename}")
