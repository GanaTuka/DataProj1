import tempfile
import unittest
from pathlib import Path
from basket3x3.store import Store
from basket3x3.analytics import shot_summary, tactic_summary, wilson
from basket3x3.demo import seed


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.temp.name)/"test.sqlite"))
        self.gid = seed(self.store)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def data(self):
        return self.store.records(self.gid, "shot"), self.store.records(self.gid, "possession")

    def test_weighted_points_and_unknown(self):
        shots, poss = self.data()
        row = {r["group"]: r for r in shot_summary(shots, poss)}["Example A"]
        self.assertEqual((row["attempts"], row["made"], row["unknown_results"]), (2, 2, 1))
        self.assertEqual(row["fg_points_per_attempt"], 1.5)

    def test_drafts_do_not_affect_results(self):
        shots, poss = self.data()
        shots[0]["status"] = "draft"
        self.assertEqual(sum(r["attempts"] for r in shot_summary(shots, poss)), 3)

    def test_excluded_parent_suppresses_shot(self):
        shots, poss = self.data()
        poss[0]["status"] = "excluded"
        self.assertEqual(sum(r["attempts"] for r in shot_summary(shots, poss)), 3)

    def test_only_complete_possessions(self):
        _, poss = self.data()
        result = tactic_summary(poss)
        self.assertEqual(sum(p["possessions"] for p in result), 4)
        self.assertEqual(next(p for p in result if p["action"] == "handoff")["points_per_possession"], 1)

    def test_revision_conflict_and_audit(self):
        shots, _ = self.data()
        shot = shots[0]; shot["notes"] = "corrected"
        self.assertEqual(self.store.save(self.gid, "shot", shot, 1), 2)
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", shot, 1)
        count = self.store.db.execute("SELECT count(*) FROM history WHERE kind='shot' AND id='s001'").fetchone()[0]
        self.assertEqual(count, 2)

    def test_bad_shot_time(self):
        shots, _ = self.data(); shot = shots[0]; shot["video_s"] = 0
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", shot, 1)

    def test_impossible_point_value(self):
        shots, _ = self.data(); shot = shots[0]; shot["value"] = 1
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", shot, 1)

    def test_unknown_player_not_in_roster(self):
        shots, _ = self.data(); shot = shots[0]; shot["player"] = "invented actual identity"
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", shot, 1)

    def test_nan_time_rejected(self):
        shots, _ = self.data(); shot = shots[0]; shot["video_s"] = float("nan")
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", shot, 1)

    def test_possession_edit_cannot_orphan_shot(self):
        _, poss = self.data(); p = poss[0]; p["end_s"] = p["start_s"] + 1
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "possession", p, 1)

    def test_missing_parent(self):
        shots, _ = self.data(); s = shots[0]; s["possession_id"] = "missing"
        with self.assertRaises(ValueError):
            self.store.save(self.gid, "shot", s, 1)

    def test_duplicate_game_does_not_overwrite(self):
        with self.assertRaises(ValueError):
            self.store.add_game(self.store.game(self.gid))
        self.assertEqual(len(self.store.games()), 1)

    def test_unknown_outcomes_have_no_percentage(self):
        shots, poss = self.data()
        rows = shot_summary([shots[-1]], poss)
        self.assertIsNone(rows[0]["fg_pct"])
        self.assertEqual(rows[0]["unknown_results"], 1)

    def test_wilson(self):
        self.assertEqual(wilson(0, 0), (None, None))
        low, high = wilson(5, 10)
        self.assertAlmostEqual(low, 0.23659, places=4)
        self.assertAlmostEqual(high, 0.76341, places=4)


if __name__ == "__main__":
    unittest.main()
