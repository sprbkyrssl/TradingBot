import threading
import unittest
from decimal import Decimal
from app import autonomous50 as a
from app.market50 import Quote
from app.analytics50 import analyze_trades
from app.session85 import review_session


class LongSessionTests(unittest.TestCase):
    def test_24h_synthetic_with_disconnection_and_daily_deadline(self):
        start=1000.
        now=start
        s=a.new_state(1440,start)
        s["status"]="running"
        events=[]
        def persist(_state,event=None):
            if event: events.append(event)
        session=a.Session(s,lambda:now,persist=persist,stop_event=threading.Event(),replay=True)
        # Recorded callback trace over 24 hours. One symbol; every 5 seconds
        # outside a two-minute outage. No price fabrication during outage.
        for i in range(17281):
            now=start+i*5
            if i==500:
                session.feed_status({"state":"reconnecting"})
            if 500<=i<524:
                continue
            if i==524:
                session.feed_status({"state":"streaming"})
            price=Decimal(str(100 + (i%120)*.015))
            session.quote(Quote("BTCUSDT",int(now*1000),price,price,Decimal(10),Decimal(10)))
        self.assertEqual(s["status"],"done")
        self.assertIsNone(session.portfolio.position)
        self.assertEqual(s["finished_at"],start+86400)
        self.assertLessEqual(len(s["events"]),a.MAX_EVENTS)
        self.assertLessEqual(session.portfolio.snapshot()["params"]["max_notional"],25)
        stats=analyze_trades(events,fee_rate=.0005,slippage=.0002)
        audit=review_session(s,stats)
        self.assertTrue(audit["closed_ledger_matches"])
        self.assertEqual(audit["elapsed_seconds"],86400)
        self.assertFalse(audit["continuous_market_proven"])
        self.assertFalse(audit["recording_complete"])

    def test_unknown_finish_and_mismatched_ledger(self):
        state=a.new_state(1440,1000.)
        p=state["portfolio"]
        self.assertIsNone(review_session(state, analyze_trades([]))["elapsed_seconds"])
        p["balance"]=51
        self.assertFalse(review_session(state, analyze_trades([]))["closed_ledger_matches"])
