import unittest
from collections import Counter

from .data import PRICE_FILE, GROUPS, REQUIREMENTS, district_key, load_data, presence, SCHOOL, CLINIC, TRANSPORT
from .ranking import evaluate, group_scores, normalize, normalize_weights, prepare_model


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.districts = [
            {"id": "a", "price": 100, "flags": {"park": True, "rail": True},
             "metrics": {"x": 0, "y": 2, "z": 6}},
            {"id": "b", "price": 200, "flags": {"park": True, "rail": False},
             "metrics": {"x": 10, "y": 4, "z": 0}},
            {"id": "c", "price": None, "flags": {"park": None, "rail": True},
             "metrics": {"x": None, "y": 4, "z": 3}},
        ]
        self.weights = {"first": 25, "second": 75}
        self.scores = group_scores(self.districts, {"first": ("x", "y"), "second": ("z",)})

    def test_normalization(self):
        self.assertEqual(normalize([5, 10, 15, None]), [0, 0.5, 1, None])
        self.assertEqual(normalize([5, 10, 15], maximize=False), [1, 0.5, 0])
        self.assertEqual(normalize([5, None, 5]), [None, None, None])
        self.assertEqual(normalize([None]), [None])

    def test_disabled_columns_and_weight_redistribution(self):
        for district in self.districts:
            district["metrics"]["fixed"] = 7
        model = prepare_model(self.districts, {"first": ("x", "fixed"), "second": ("absent",)})
        self.assertEqual(model.active, {"first": ["x"]})
        self.assertEqual(set(model.disabled), {"fixed", "absent"})
        rows = evaluate(self.districts, model.scores, self.weights)
        self.assertEqual([r["score"] for r in rows], [100, 0, None])
        self.assertEqual(rows[0]["weights"], {"first": 1})
        self.assertEqual([r["rank"] for r in rows], [1, 2, None])
        with self.assertRaises(ValueError):
            evaluate(self.districts, model.scores, {"first": 0, "second": 100})

    def test_named_ties_and_exclusion_priority(self):
        for d, name in zip(self.districts, ["Ясенево", "Арбат", "Беговой"]):
            d["name"] = name
        scores = {d["id"]: {"first": 0.5} for d in self.districts}
        rows = evaluate(self.districts, scores, {"first": 100})
        self.assertEqual([row["id"] for row in rows], ["b", "c", "a"])
        self.districts[2]["flags"]["rail"] = False
        rows = evaluate(self.districts, scores, {"first": 100}, 100, ("rail",))
        third = next(row for row in rows if row["id"] == "c")
        self.assertEqual((third["status"], third["rank"]), ("excluded", None))
        self.assertEqual(len(third["reasons"]), 2)

    def test_weights(self):
        self.assertEqual(normalize_weights(self.weights), {"first": 0.25, "second": 0.75})
        for value in (0, -1, 101, float("nan")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_weights({"first": value})

    def test_weighted_sum_and_missing(self):
        ranking = evaluate(self.districts, self.scores, self.weights)
        self.assertEqual([(r["id"], r["score"], r["status"]) for r in ranking],
                         [("a", 75, "eligible"), ("b", 25, "eligible"), ("c", None, "missing")])
        self.assertEqual(ranking[0]["contributions"], {"first": 0, "second": 75})
        self.assertIsNone(ranking[-1]["contributions"]["first"])
        no_first = evaluate(self.districts, self.scores, {"first": 0, "second": 100})
        self.assertEqual(next(row for row in no_first if row["id"] == "c")["score"], 50)

    def test_price_boundary_and_score_stability(self):
        all_results = evaluate(self.districts, self.scores, self.weights)
        filtered = evaluate(self.districts, self.scores, self.weights, max_price=100)
        self.assertEqual([r["status"] for r in filtered], ["eligible", "excluded", "missing"])
        self.assertEqual({r["id"]: r["score"] for r in all_results},
                         {r["id"]: r["score"] for r in filtered})
        self.assertIn("Нет данных о цене", filtered[-1]["reasons"])

    def test_mandatory_requirements_and_empty_results(self):
        results = evaluate(self.districts, self.scores, self.weights, required=("park", "rail"))
        self.assertEqual([r["status"] for r in results], ["eligible", "excluded", "missing"])
        empty = evaluate(self.districts, self.scores, self.weights, max_price=99, required=("park", "rail"))
        self.assertFalse(any(row["status"] == "eligible" for row in empty))

    def test_ties_have_stable_order(self):
        scores = {key: {"first": 0.5} for key in ("a", "b", "c")}
        ranking = evaluate(list(reversed(self.districts)), scores, {"first": 100})
        self.assertEqual([row["id"] for row in ranking], ["a", "b", "c"])

    def test_rounding_cannot_push_the_score_above_100(self):
        weights = dict(enumerate((32, 8, 37, 51, 90)))
        results = evaluate(self.districts[:1], {"a": dict.fromkeys(weights, 1)}, weights)
        self.assertEqual(results[0]["score"], 100)


class SnapshotTests(unittest.TestCase):
    def test_density_does_not_confirm_presence_or_absence(self):
        districts, _, _ = load_data()
        empty = dict.fromkeys(["metro", "rail", "sport", "adult", "child", "park"])
        self.assertTrue(all(v is None for v in presence(empty, 0).values()))
        flags = presence(dict(empty, rail=1, child=2), 1.5)
        for label in (TRANSPORT, CLINIC, SCHOOL):
            self.assertIs(flags[label], True)
        for d in districts:
            self.assertEqual(set(d["flags"]), set(REQUIREMENTS))
            self.assertEqual(d["flags"], presence(d["infrastructure"], d["school_score"]))

    def test_real_requirements_intersect_without_rescaling(self):
        districts, _, _ = load_data()
        scores = group_scores(districts, GROUPS)
        weights = dict.fromkeys(GROUPS, 50)
        baseline = {r["id"]: r["score"] for r in evaluate(districts, scores, weights)}
        for labels, count in zip([(k,) for k in REQUIREMENTS] + [REQUIREMENTS],
                                 [115, 92, 125, 109, 122, 75], strict=True):
            admitted = {d["id"] for d in districts if all(d["flags"][k] for k in labels)}
            self.assertEqual(len(admitted), count)
            for limit in [None, 400_000]:
                rows = evaluate(districts, scores, weights, max_price=limit, required=labels)
                expected = {d["id"] for d in districts if d["id"] in admitted
                            and (limit is None or d["price"] is not None and d["price"] <= limit)}
                self.assertEqual({r["id"] for r in rows if r["rank"] is not None}, expected)
                if labels == REQUIREMENTS and limit is not None:
                    self.assertEqual(len(expected), 28 if PRICE_FILE.is_file() else 7)
                self.assertEqual({r["id"]: r["score"] for r in rows}, baseline)

    def test_budget_coverage_and_unchanged_scores(self):
        districts, _, _ = load_data()
        scores = group_scores(districts, GROUPS)
        weights = dict.fromkeys(GROUPS, 50)
        baseline = evaluate(districts, scores, weights)
        self.assertTrue(all(row["status"] == "eligible" for row in baseline))
        expected = {row["id"]: row["score"] for row in baseline}
        if PRICE_FILE.is_file():
            cases = [(1, 0), (399_999, 46), (400_000, 47), (1_000_000, 124), (1_152_000, 125)]
            missing = 0
        else:
            cases = [(1, 0), (400_000, 8), (1_000_000, 20)]
            missing = 105
        for limit, eligible in cases:
            with self.subTest(limit=limit):
                rows = evaluate(districts, scores, weights, max_price=limit)
                self.assertEqual(Counter(row["status"] for row in rows),
                                 Counter(eligible=eligible, excluded=125 - eligible - missing, missing=missing))
                self.assertEqual({row["id"]: row["score"] for row in rows}, expected)

    def test_real_geometry_and_statistics_match(self):
        districts, geography, metrics = load_data()
        self.assertEqual(district_key("район Хорошёво–Мнёвники"), district_key("Хорошево-Мневники"))
        self.assertEqual(len(districts), 125)
        self.assertEqual(len(geography["features"]), 125)
        self.assertEqual({d["id"] for d in districts},
                         {f["properties"]["id"] for f in geography["features"]})
        self.assertEqual(sum(d["price"] is not None for d in districts), 125 if PRICE_FILE.is_file() else 20)
        self.assertEqual(len(metrics), 8)
        weights = dict.fromkeys(GROUPS, 50)
        scores = group_scores(districts, GROUPS)
        results = evaluate(districts, scores, weights)
        self.assertTrue(all(0 <= row["score"] <= 100 for row in results))

    def test_selecting_only_education_changes_the_leader(self):
        districts, _, _ = load_data()
        scores = group_scores(districts, GROUPS)
        equally_weighted = evaluate(districts, scores, dict.fromkeys(GROUPS, 50))
        education = evaluate(districts, scores, {"Образование": 100})
        self.assertEqual(equally_weighted[0]["id"], district_key("Арбат"))
        self.assertEqual(education[0]["id"], district_key("Ломоносовский"))
        self.assertEqual(education[0]["contributions"]["Образование"], 100)
