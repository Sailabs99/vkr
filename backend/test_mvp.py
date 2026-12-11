import unittest

from .data import GROUPS, district_key, load_data
from .ranking import evaluate, group_scores, normalize, normalize_weights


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
        self.assertEqual(normalize([5, None, 5]), [0.5, None, 0.5])
        self.assertEqual(normalize([None]), [None])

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
    def test_real_geometry_and_statistics_match(self):
        districts, geography, metrics = load_data()
        self.assertEqual(district_key("район Хорошёво–Мнёвники"), district_key("Хорошево-Мневники"))
        self.assertEqual(len(districts), 125)
        self.assertEqual(len(geography["features"]), 125)
        self.assertEqual({d["id"] for d in districts},
                         {f["properties"]["id"] for f in geography["features"]})
        self.assertEqual(sum(d["price"] is not None for d in districts), 20)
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
