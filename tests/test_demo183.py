import os,tempfile,unittest
from unittest.mock import patch
from decimal import Decimal as D
from app import demo110 as b, demo120 as e, risk180 as r, learn180
from tests.test_demo110 import plan

class Demo183(unittest.TestCase):
    def setUp(self):
        path=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ,BQA_DB=path+"/test.db"))

    def test_take_profit(self):
        for gross in ("3","0.04","0.06","-1"):
            t=plan()
            t.update(entry=t["price"],entry_order="42",filled=t["qty"],exit_reason="exchange_take_profit")
            b.save(t,"protected","test",create=True)
            def fake(pair,method,path,**params):
                if path==b.INCOME:return []
                self.assertEqual(path,b.TRADES)
                return [dict(qty=t["qty"],side=side,commissionAsset="USDT",commission=".03",realizedPnl=pnl,orderId=k) for side,pnl,k in [("BUY","0",42),("SELL",gross,43)]]
            with patch.object(b,"signed",side_effect=fake):
                b.Engine().finish((),t,[])
            self.assertEqual(D(t["net"]),D(gross)-D(".06"))
            self.assertEqual("tp_anomaly" in t,D(gross)<=D(".06"))
            self.assertFalse(b.trades())

    def test_free(self):
        with patch.dict(os.environ,BQA_DEMO_FREE="1"):
            self.assertFalse(r.budget([dict(net="-301",closed=1)],2)["blocked"])
            self.assertIsNone(e.admission([dict(opened=1)]*100,"active",2))
            self.assertFalse(r.lock("X",1,{},[],[dict(symbol="X",closed=1,net="-2")],2))
        with patch.dict(os.environ,BQA_DEMO_FREE="0"):
            self.assertTrue(r.budget([dict(net="-301",closed=1)],2)["blocked"])

    def test_auto(self):
        with patch.object(learn180,"train",return_value={"1":{"status":"collecting"}}) as train:
            engine=e.Engine()
            engine.train_if_due(100)
            engine.trainer.join(3)
            engine.train_if_due(200)
            self.assertEqual(train.call_count,1)
            self.assertEqual(engine.learned["1"]["status"],"collecting")
            engine.train_if_due(1800100)
            engine.trainer.join(3)
            self.assertEqual(train.call_count,2)
