import gzip
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from app import autonomous50 as a
from app.market50 import Quote
from app import record55 as r


def quote(t, price=100, symbol="BTCUSDT"):
    p = Decimal(str(price))
    return Quote(symbol, int(t*1000), p, p, Decimal("100"), Decimal("100"))


class TestRecord55(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "records"
        self.state = a.new_state(30, 1000.0)
        self.state["universe"] = 1

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, *, stop=True, last_quote=True):
        rec = r.Recorder(self.state, self.root)
        rec.feed({"state": "streaming"}, 1000)
        for i in range(13):
            rec.quote(quote(1000+i*5, 100+i*.07), 1000+i*5)
        if stop:
            rec.stop(1061)
        if last_quote:
            rec.quote(quote(1065, 101), 1065)
        rec.feed({"state": "stopped"}, 1066)
        rec.finish("done", 1066)
        return rec

    def test_record_and_replay_causal_isolated_repeatable(self):
        rec = self.record()
        self.assertTrue(rec.summary()["complete"])
        self.assertEqual(rec.summary()["quotes"], 14)
        entries = r.list_recordings(self.root)
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["complete"])
        self.assertTrue(entries[0]["replayable"])
        global_stop = a.STOP.is_set()
        with patch.object(a, "save", side_effect=AssertionError("database write")), patch.object(a, "discover_symbols", side_effect=AssertionError("network call")):
            result = r.replay(self.state["id"], root=self.root)
            repeat = r.replay(self.state["id"], root=self.root)
        self.assertEqual(result, repeat)
        self.assertEqual(a.STOP.is_set(), global_stop)
        self.assertTrue(result["paper_only"])
        self.assertTrue(result["complete"])
        self.assertEqual(result["statistics"]["overall"]["trades"], 1)
        enter, exit = result["events"]
        self.assertGreater(enter["quote_time"], enter["signal_quote_time"])
        self.assertGreaterEqual(enter["quote_time"], enter["decision_at"])
        self.assertEqual(exit["quote_time"], 1065)
        self.assertIsNone(result["portfolio"]["position"])
        comparison = r.compare(self.state["id"], root=self.root)
        self.assertFalse(comparison["baseline"]["adaptive_enabled"])
        self.assertTrue(comparison["adaptive"]["adaptive_enabled"])

    def test_truncated_without_last_quote_never_invents_exit(self):
        rec = self.record(last_quote=False)
        result = r.replay(rec.run_id, root=self.root)
        self.assertFalse(result["complete"])
        self.assertTrue(result["coverage"]["unresolved_position"])
        self.assertIsNotNone(result["portfolio"]["position"])
        self.assertEqual(result["statistics"]["overall"]["trades"], 0)

    def test_incomplete_capture_and_disconnect_preserved(self):
        rec = r.Recorder(self.state, self.root)
        rec.feed({"state": "streaming"}, 1000)
        rec.quote(quote(1000), 1000)
        rec.feed({"state": "reconnecting"}, 1001)
        rec.feed({"state": "streaming"}, 1010)
        rec.quote(quote(1010), 1010)
        rec.finish("interrupted", 1011)
        result = r.replay(rec.run_id, root=self.root)
        self.assertFalse(result["complete"])
        self.assertEqual(result["coverage"]["disconnects"], 1)
        self.assertEqual(result["coverage"]["quotes"], 2)

    def test_row_cap(self):
        rec = r.Recorder(self.state, self.root)
        with patch.object(r, "MAX_ROWS", 2):
            for i in range(8):
                rec.quote(quote(1000+i), 1000+i)
            self.assertEqual(rec.summary()["status"], "truncated")
            rec.finish("done", 1020)
            result = r.replay(rec.run_id, root=self.root)
        self.assertFalse(result["complete"])
        self.assertEqual(result["coverage"]["quotes"], 2)

    def test_total_quota_and_collision_safe(self):
        rec = self.record()
        collision = r.Recorder(self.state, self.root)
        self.assertEqual(collision.summary()["status"], "disabled")
        self.assertTrue(r.list_recordings(self.root)[0]["complete"])
        with patch.object(r, "MAX_TOTAL_BYTES", 1):
            new = r.Recorder(a.new_state(30, 2000.), self.root)
            self.assertEqual(new.summary()["status"], "disabled")
            new.quote(quote(2000), 2000)
            self.assertEqual(new.summary()["quotes"], 0)

    def test_unfinalized_not_replayable_and_no_path_traversal(self):
        rec = r.Recorder(self.state, self.root)
        rec.quote(quote(1000), 1000)
        self.assertFalse(r.list_recordings(self.root)[0]["replayable"])
        with self.assertRaises(r.RecordingError):
            r.replay(rec.run_id, root=self.root)
        with self.assertRaises(r.RecordingError):
            r.replay("../private", root=self.root)
        rec.finish("interrupted", 1001)

    def test_corruption_refused(self):
        rec = self.record()
        path = self.root / r.FINAL_NAME.format(rec.run_id)
        path.write_bytes(b"not gzip")
        with self.assertRaises(r.RecordingError):
            r.replay(rec.run_id, root=self.root)

    def test_clock_regression_reported(self):
        rec = r.Recorder(self.state, self.root)
        rec.quote(quote(1000), 1000)
        rec.quote(quote(1001), 1002)
        rec.quote(quote(1001), 1001)
        rec.stop(1003)
        rec.finish("done", 1004)
        out = r.replay(rec.run_id, root=self.root)
        self.assertFalse(out["complete"])
        self.assertEqual(out["coverage"]["clock_regressions"], 1)

    def test_footer_mismatch_refused(self):
        rec = self.record()
        path = self.root / r.FINAL_NAME.format(rec.run_id)
        with gzip.open(path, "rt") as f:
            rows = [json.loads(line) for line in f]
        rows[-1][1]["quotes"] += 1
        with gzip.open(path, "wt") as f:
            for row in rows:
                f.write(json.dumps(row)+"\n")
        with self.assertRaises(r.RecordingError):
            r.replay(rec.run_id, root=self.root)
