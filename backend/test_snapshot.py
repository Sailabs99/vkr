import csv
import io
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from .data import GROUPS, RAW, REGISTRY, district_areas
from .ranking import evaluate, group_scores, metric_means
from .snapshot import import_snapshot, read_snapshot
from .study import write_table


class ImportTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.db = self.root / "analytics.sqlite3"

    def test_repeat_import_and_join(self):
        first = import_snapshot(self.db)
        self.assertEqual(import_snapshot(self.db), first)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM districts").fetchone()[0], 125)
        data, geometry = read_snapshot(self.db, first["version"])
        ids = {d["district_id"] for d in data["districts"]}
        self.assertEqual(len(ids), 125)
        self.assertEqual(ids, {f["properties"]["district_id"] for f in geometry["features"]})
        self.assertEqual(len({d["slug"] for d in data["districts"]}), 125)
        self.assertEqual(sum(first["coverage"].values()), 1000)
        self.assertEqual(len(first["skipped"]), 2)
        self.assertEqual(first["areas"], 10)
        by_slug = {d["slug"]: d for d in data["districts"]}
        self.assertEqual(by_slug["арбат"]["area"], "Центральный")
        self.assertEqual(by_slug["тёплый-стан"]["area"], "Юго-Западный")
        self.assertEqual(by_slug["крюково"]["area"], "Зеленоградский")
        self.assertTrue(all(d["area"] for d in data["districts"]))

    def test_area_join_requires_unique_complete_labels(self):
        props = {"NAME": "Арбат", "TYPE_MO": "Муниципальный округ", "NAME_AO": "Центральный"}
        feature = {"properties": props}
        for features in ([], [feature, feature], [{"properties": {**props, "NAME_AO": ""}}],
                         [{"properties": {**props, "NAME": "Беговой"}}]):
            with self.subTest(features=features), self.assertRaises(ValueError):
                district_areas({"features": features}, {"арбат"})

    def test_means_include_zero_but_skip_unknowns(self):
        rows = [{"metrics": {"x": x, "y": None}} for x in (0, 8, None)]
        self.assertEqual(metric_means(rows, ["x", "y"]), {"x": 4, "y": None})

    def test_changed_source_and_invalid_import_preserve_original(self):
        original = import_snapshot(self.db)
        raw = self.root / "raw"
        shutil.copytree(RAW, raw)
        metric = raw / "realstat" / "sport-count.csv"
        lines = metric.read_text(encoding="utf-8-sig").splitlines()
        name, _, unit = lines[1].split(",")
        lines[1] = f"{name},,{unit}"
        metric.write_text("\n".join(lines), encoding="utf-8")
        changed = import_snapshot(self.db, raw)
        self.assertNotEqual(changed["version"], original["version"])
        self.assertEqual(changed["coverage"]["sport-count"], 124)
        metric.write_text("\n".join(lines + [lines[1]]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Некорректная запись"):
            import_snapshot(self.db, raw)
        for report in (original, changed):
            data, _ = read_snapshot(self.db, report["version"])
            self.assertEqual(data["report"], report)

    def test_duplicate_registry_key(self):
        registry = self.root / "registry.csv"
        lines = REGISTRY.read_text(encoding="utf-8").splitlines()
        registry.write_text("\n".join(lines + [lines[1]]), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "справочника"):
            import_snapshot(self.db, registry=registry)
        self.assertFalse(self.db.exists())

    def test_table_selection_matches_ranking_and_contributions(self):
        version = import_snapshot(self.db)["version"]
        data, _ = read_snapshot(self.db, version)
        districts = data["districts"]
        names = {d["id"]: d["name"] for d in districts}
        scores = group_scores(districts, GROUPS)
        stream = io.StringIO()
        write_table(data, stream)
        stream.seek(0)
        table = list(csv.DictReader(stream, delimiter=";"))
        self.assertEqual(len(table), 125)
        self.assertEqual({r["Версия"] for r in table}, {version})
        priced = [r for r in table if r["Медиана, ₽/м²"] and int(r["Медиана, ₽/м²"]) <= 400000]
        self.assertEqual(len(priced), 8)
        for group, leaders in [("Транспорт", ["Тёплый Стан", "Измайлово"]),
                               ("Образование", ["Марьино", "Бибирево"])]:
            with self.subTest(group=group):
                ordered = sorted(priced, key=lambda r: -float(r[group].replace(",", ".")))
                self.assertEqual([r["Район"] for r in ordered[:2]], leaders)
                weights = {key: 100 if key == group else 0 for key in GROUPS}
                ranking = evaluate(districts, scores, weights, max_price=400000)
                eligible = [r for r in ranking if r["status"] == "eligible"]
                self.assertEqual([names[r["id"]] for r in eligible], [r["Район"] for r in ordered])
                for row, record in zip(eligible, ordered):
                    self.assertAlmostEqual(row["score"], float(record[group].replace(",", ".")))
        for weights in (dict.fromkeys(GROUPS, 50), dict(zip(GROUPS, [2, 15, 0, 67, 25]))):
            for row in evaluate(districts, scores, weights):
                self.assertAlmostEqual(sum(row["contributions"].values()), row["score"])
