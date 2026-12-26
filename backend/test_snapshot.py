import csv
import io
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from .data import GROUPS, RAW, REGISTRY, apply_prices
from .prepare_city import addresses, classify, CoordinateError, checked_geometry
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
        self.assertEqual(len(first["skipped"]), 7)
        self.assertEqual(first["areas"], 11)
        by_slug = {d["slug"]: d for d in data["districts"]}
        self.assertEqual(by_slug["внуково"]["area"], "Новомосковский")
        self.assertEqual(by_slug["арбат"]["area"], "Центральный")
        self.assertEqual(by_slug["тёплый-стан"]["area"], "Юго-Западный")
        self.assertEqual(by_slug["крюково"]["area"], "Зеленоградский")
        self.assertTrue(all(d["area"] for d in data["districts"]))

    def test_area_join_requires_unique_complete_labels(self):
        areas = [dict(Name=f"Округ {i}", Type="02", Kod=f"{i:02}00") for i in range(1, 13)]
        district = dict(Name="район Арбат", Type="03", Kod="0101")
        self.assertEqual(classify(areas + [district])["арбат"]["area"], "Округ 1")
        for extra in [district, dict(district, Kod="0102"), dict(district, Name="Другой", Kod="9901")]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                classify(areas + [district, extra])

    def test_register_addresses_and_coordinates(self):
        row = {"ObjectAddress": [{"District": "район Арбат"}, {"District": "Арбат"}]}
        self.assertEqual(addresses(row), {"арбат"})
        self.assertEqual(addresses({"District": ["район Арбат", "Тверской район"]}), {"арбат", "тверской"})
        with self.assertRaises(CoordinateError):
            checked_geometry({"type": "Point", "coordinates": [55.7, 37.6]}, ("Point",))

    def test_means_include_zero_but_skip_unknowns(self):
        rows = [{"metrics": {"x": x, "y": None}} for x in (0, 8, None)]
        self.assertEqual(metric_means(rows, ["x", "y"]), {"x": 4, "y": None})

    def test_changed_source_and_invalid_import_preserve_original(self):
        original = import_snapshot(self.db)
        raw = self.root / "raw"
        shutil.copytree(RAW, raw, ignore=shutil.ignore_patterns("city", "mskatlas"))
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

    def test_atlas_validation(self):
        district = {"арбат": {"district_id": "msk-004"}}
        row = {"Район": "Арбат", "district_id": "msk-004",
               "Медиана предложения, ₽/м²": "886000", "Объявлений в выдаче": "369"}
        for entries in [[], [row, row], [dict(row, district_id="msk-999")],
                        [{**row, "Медиана предложения, ₽/м²": "0"}]]:
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                apply_prices(district, entries)
        apply_prices(district, [row])
        self.assertEqual(district["арбат"]["price"], 886000)
        self.assertEqual(district["арбат"]["listing_count"], 369)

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
        atlas = data["metadata"]["sources"]["price"]["origin"] == "Атлас Москвы"
        self.assertEqual(len(priced), 47 if atlas else 8)
        answers = [("Транспорт", ["Текстильщики", "Зябликово"] if atlas else ["Тёплый Стан", "Измайлово"]),
                   ("Образование", ["Северное Измайлово", "Зябликово"] if atlas else ["Марьино", "Бибирево"])]
        for group, leaders in answers:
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
