import json
import sqlite3
import unittest

from app.career55 import CareerBlocked, career_seed, career_summary


class TestCareer55(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE autonomous50_runs(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        self.db.execute("CREATE TABLE autonomous50_events(run_id INTEGER, seq INTEGER,payload TEXT, PRIMARY KEY(run_id,seq))")

    def tearDown(self):
        self.db.close()

    def add_run(self, run_id, *, initial=50, nets=(), peak=None, drawdown=None,
                mode="career", status="done", halted=False, opened=False,
                duration=1800, reconnects=0):
        balance = initial
        closed_peak = initial
        fees = 0
        events = []
        for net in nets:
            events.append(dict(event="entry", symbol="TESTUSDT", side="LONG"))
            balance += net
            fees += 0.025
            closed_peak = max(closed_peak, balance)
            events.append(dict(event="exit", symbol="TESTUSDT", side="LONG", net=net, balance=balance))
        pos = None
        if opened:
            fees += .0125
            balance -= .0125
            events.append(dict(event="entry", symbol="OPENUSDT", side="SHORT"))
            pos = dict(symbol="OPENUSDT", side="SHORT", entry_fee=.0125, notional=25)
        if peak is None:
            peak = closed_peak
        if drawdown is None:
            drawdown = peak - balance
        p = dict(initial=initial, balance=balance, equity=balance, realized_net=sum(nets),
                 peak_equity=peak, drawdown=drawdown, fees=fees, trades=len(nets),
                 position=pos, halted=halted, params=dict(max_notional=min(25, initial)))
        state = dict(id=run_id, mode=mode, paper_only=True, portfolio=p, status=status,
                     started=1, deadline=1+duration, last_quote=1+duration,
                     event_count=len(events), feed=dict(reconnects=reconnects))
        self.db.execute("INSERT OR REPLACE INTO autonomous50_runs VALUES (?,?)",
                        (run_id, json.dumps(state)))
        for i, e in enumerate(events, 1):
            self.db.execute("INSERT OR REPLACE INTO autonomous50_events VALUES (?,?,?)",
                            (run_id, i, json.dumps(e)))
        self.db.commit()

    def test_empty_and_experiments_do_not_count(self):
        self.add_run(1, mode="experiment", nets=[20])
        s = career_summary(self.db)
        self.assertEqual(s["balance"], 50)
        self.assertEqual(s["level"], 1)
        self.assertEqual(s["sessions"], 0)
        self.assertEqual(career_seed(self.db)["capital"], 50)
        self.assertEqual(s["next_level"]["balance"], 60)

    def test_persists_realized_profit_and_ignores_experiment(self):
        self.add_run(1, nets=[5, 6])
        self.add_run(2, mode="experiment", nets=[-10])
        self.assertEqual(career_seed(self.db)["capital"], 61)
        self.add_run(3, initial=61, nets=[2], peak=63)
        summary = career_summary(self.db)
        self.assertEqual(summary["balance"], 63)
        self.assertEqual(summary["realized_net"], 13)
        self.assertEqual(summary["trades"], 3)
        self.assertEqual(summary["wins"], 3)
        self.assertEqual(summary["level"], 2)
        self.assertEqual(summary["highest_level"], 2)
        self.assertAlmostEqual(summary["progress"], 3/15)
        self.assertEqual(career_summary(self.db), summary)
        self.assertEqual(career_seed(self.db)["max_notional"], 25)
        self.assertTrue({a["id"]:a["unlocked"] for a in summary["achievements"]}["first_10"])

    def test_level_decreases_but_achievements_persist_from_intraday_peak(self):
        self.add_run(1, nets=[10.5, -1])
        s = career_summary(self.db)
        self.assertEqual(s["level"], 1)
        self.assertEqual(s["highest_level"], 2)
        self.assertTrue({a["id"]: a["unlocked"] for a in s["achievements"]}["first_10"])

    def test_open_unresolved_and_active_flat_never_reset(self):
        self.add_run(1, nets=[1], status="interrupted", opened=True)
        s = career_summary(self.db)
        self.assertEqual(s["closed_balance"], 51)
        self.assertLess(s["balance"], s["closed_balance"])
        self.assertEqual(s["blocked_reason"], "recover_position")
        with self.assertRaisesRegex(CareerBlocked, "recover_position"):
            career_seed(self.db)
        # A different database with an active flat session.
        self.db.execute("DELETE FROM autonomous50_events")
        self.db.execute("DELETE FROM autonomous50_runs")
        self.db.commit()
        self.add_run(2, status="running")
        self.assertEqual(career_summary(self.db)["blocked_reason"], "active_session")

    def test_session_limit_not_lifetime_limit(self):
        self.add_run(1, nets=[-1.55], halted=True)
        s = career_summary(self.db)
        self.assertFalse(s["lifetime_halted"])
        self.assertAlmostEqual(career_seed(self.db)["capital"], 48.45)
        self.add_run(2, initial=48.45, peak=50, nets=[-1.5], halted=True)
        self.add_run(3, initial=46.95, peak=50, nets=[-2], halted=True)
        self.assertTrue(career_summary(self.db)["lifetime_halted"])
        with self.assertRaisesRegex(CareerBlocked, "lifetime_risk_halt"):
            career_seed(self.db)

    def test_lifetime_limit_uses_historical_high_not_starting_cash(self):
        self.add_run(1, nets=[15])
        self.add_run(2, initial=65, peak=65, nets=[-6.6], halted=True)
        self.assertTrue(career_summary(self.db)["lifetime_halted"])

    def test_journal_corruption_blocks_reseed(self):
        self.add_run(1, nets=[1])
        self.db.execute("DELETE FROM autonomous50_events WHERE run_id=1 AND seq=2")
        self.db.commit()
        with self.assertRaisesRegex(CareerBlocked, "invalid_career_journal"):
            career_seed(self.db)

    def test_reseed_with_nonmatching_capital_rejected(self):
        self.add_run(1, nets=[-1.2])
        self.add_run(2, initial=50)
        with self.assertRaisesRegex(CareerBlocked, "invalid_career_chain"):
            career_seed(self.db)

    def test_achievement_discipline_counts_only_completed_good_sessions(self):
        self.add_run(1, duration=43200, status="done")
        self.add_run(2, duration=43200, status="interrupted")
        self.add_run(3, duration=43200, reconnects=1)
        self.assertEqual(career_summary(self.db)["discipline_seconds"], 43200)
        self.add_run(4, duration=43200)
        s = career_summary(self.db)
        self.assertEqual(s["discipline_seconds"], 86400)
        self.assertTrue({a["id"]:a["unlocked"] for a in s["achievements"]}["discipline"])

    def test_flat_finalized_error_carries_money(self):
        self.add_run(1, nets=[-1], status="error")
        self.assertEqual(career_seed(self.db)["capital"], 49)

    def test_missing_tables(self):
        with sqlite3.connect(":memory:") as db:
            self.assertEqual(career_summary(db)["closed_balance"], 50)
