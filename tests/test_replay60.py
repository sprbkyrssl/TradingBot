"""v0.60 replay cohorts and explicit experimental-policy isolation."""
import copy
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from app import autonomous50 as a
from app import record55 as r
from app.market50 import Quote


class TestReplay60(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "records"

    def tearDown(self):
        self.tmp.cleanup()

    def capture(self, start, *, done=True, stop=True, last_quote=True):
        state = a.new_state(30, start)
        # Force an old header: new profiles operate on old recorded callbacks,
        # not on the original policy or account state.
        state.update(mode="career", engine_version="0.55.0", universe=1)
        rec = r.Recorder(state, self.root)
        rec.feed({"state": "streaming"}, start)
        for i in range(13 + int(not stop)):
            price = Decimal("100") + Decimal(".07") * i
            t = start + i * 5
            rec.quote(Quote("BTCUSDT", int(t * 1000), price, price,
                            Decimal("100"), Decimal("100")), t)
        if stop:
            rec.stop(start + 61)
        if last_quote:
            rec.quote(Quote("BTCUSDT", int((start + 70) * 1000), Decimal("101"),
                            Decimal("101"), Decimal("100"), Decimal("100")), start + 70)
        rec.feed({"state": "stopped"}, start + 71)
        rec.finish("done" if done else "interrupted", start + 71)
        return rec.run_id

    def test_compare_three_on_identical_old_recording(self):
        rid = self.capture(1000.)
        old = r.compare(rid, root=self.root)
        self.assertNotIn("research", old)
        with patch.object(a, "save", side_effect=AssertionError("live journal mutation")),                 patch.object(a, "discover_symbols", side_effect=AssertionError("network")):
            comparison = r.compare(rid, root=self.root, include_research=True)
            repeat = r.compare(rid, root=self.root, include_research=True)
        self.assertEqual(comparison, repeat)
        self.assertTrue(comparison["comparable"])
        self.assertTrue(comparison["complete"])
        self.assertFalse(comparison["baseline"]["research_enabled"])
        self.assertFalse(comparison["adaptive"]["research_enabled"])
        self.assertTrue(comparison["research"]["research_enabled"])
        self.assertTrue(comparison["research"]["adaptive_enabled"])
        fingerprints = set()
        for name in ("baseline", "adaptive", "research"):
            result = comparison[name]
            self.assertEqual(result["source_engine"], "0.55.0")
            self.assertEqual(result["source_mode"], "career")
            self.assertEqual(result["portfolio"]["initial"], 50.)
            self.assertFalse(result["portfolio"]["params"].get("career", False))
            fingerprints.add(result["coverage"]["stream_sha256"])
        self.assertEqual(len(fingerprints), 1)

    def test_benchmark_only_nonoverlapping_complete_inputs(self):
        ids = [self.capture(1000.), self.capture(3000.)]
        with patch.object(a, "save", side_effect=AssertionError("live journal mutation")),                 patch.object(a, "discover_symbols", side_effect=AssertionError("network")):
            result = r.benchmark(ids, root=self.root)
        self.assertTrue(result["complete"])
        self.assertEqual(result["record_ids"], ids)
        self.assertEqual(len(result["records"]), 2)
        for name in ("baseline", "adaptive", "research"):
            stats = result["aggregates"][name]
            runs = [row[name]["statistics"]["overall"] for row in result["records"]]
            self.assertEqual(stats["sessions"], 2)
            self.assertEqual(stats["trades"], sum(x["trades"] for x in runs))
            self.assertAlmostEqual(stats["net"], sum(x["net"] for x in runs))
            self.assertAlmostEqual(stats["mean_session_net"], stats["net"] / 2)
            self.assertEqual(stats["wins"] + stats["losses"] + stats["breakeven"], stats["trades"])
            if stats["trades"]:
                self.assertAlmostEqual(stats["win_rate"], stats["wins"] / stats["trades"])

    def test_overlap_rejects_aggregation_even_if_capture_indexes_lie(self):
        ids = [self.capture(1000.), self.capture(1040.)]
        result = r.benchmark(ids, root=self.root)
        self.assertEqual(result["overlaps"], [ids])
        self.assertFalse(result["complete"])
        self.assertIsNone(result["aggregates"])
        self.assertEqual(result["reason"], "overlapping_recordings")

    def test_incomplete_or_missing_record_does_not_select_subset(self):
        complete = self.capture(1000.)
        incomplete = self.capture(3000., done=False)
        result = r.benchmark([complete, incomplete], root=self.root)
        self.assertTrue(result["records"][0]["complete"])
        self.assertFalse(result["records"][1]["complete"])
        self.assertEqual(result["records"][1]["reason"], "recording_not_complete")
        self.assertIsNone(result["aggregates"])
        self.assertFalse(result["comparable"])

    def test_replay_fingerprint_mismatch_refuses_comparable(self):
        rid = self.capture(1000.)
        result = r.compare(rid, root=self.root)
        modified = copy.deepcopy(result["adaptive"])
        modified["coverage"]["stream_sha256"] = "0" * 64
        self.assertFalse(r._comparable([result["baseline"], modified]))
        self.assertTrue(r._comparable([result["baseline"], result["adaptive"]]))

    def test_budget_exhaustion_no_unrun_results_fabricated(self):
        rid = self.capture(1000.)
        # A budget below monotonic clock granularity cannot start a policy.
        comparison = r.compare(rid, root=self.root, include_research=True, max_seconds=1e-15)
        self.assertFalse(comparison["complete"])
        for name in ("baseline", "adaptive", "research"):
            self.assertFalse(comparison[name]["complete"])
            self.assertNotIn("statistics", comparison[name])
            self.assertTrue(comparison[name]["coverage"]["timeout"])
        result = r.benchmark([rid], root=self.root, max_seconds=1e-15)
        self.assertFalse(result["complete"])
        self.assertIsNone(result["aggregates"])

    def test_selection_validation(self):
        for ids in ([], [1, 1], [1, 2, 3, 4], [True], ["../../"]):
            with self.assertRaises(r.RecordingError):
                r.benchmark(ids, root=self.root)
        with self.assertRaises(r.RecordingError):
            r.compare(1, root=self.root, max_seconds=float("nan"))


if __name__ == "__main__":
    unittest.main()
