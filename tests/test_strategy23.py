import unittest
from app.strategy23 import resolve, select
from compare23 import run, ROOT


class Strategy23(unittest.TestCase):
    def test_selection(self):
        row = dict(signals={'combined':'LONG'}, regime='up', atr=2., macd_hist=.2)
        self.assertEqual(select(row,100)['reward'],8)
        self.assertEqual(select(dict(row,regime='range'),100)['risk'],3)
        self.assertEqual(select(dict(row,macd_hist=.01),100)['side'],'HOLD')
        self.assertEqual(select(dict(row,atr=.01),100)['side'],'HOLD')

    def test_exits(self):
        flat = (100,101,99,100)
        for side,d in [('LONG',1),('SHORT',-1)]:
            plan = dict(side=side,risk=2,reward=4)
            self.assertEqual(resolve(plan,[flat]*3),(2,100,'horizon'))
            self.assertEqual(resolve(plan,[(100,110,90,100)]*3),(0,100-2*d,'stop'))
            gap = 100-4*d
            self.assertEqual(resolve(plan,[flat,(gap,gap,gap,gap),flat]),(1,gap,'gap_stop'))
            win = (100,105,99,104) if d==1 else (100,101,95,96)
            self.assertEqual(resolve(plan,[flat,win,flat]),(1,100+4*d,'target'))

    def test_archive_is_not_forward_data(self):
        with self.assertRaisesRegex(ValueError,'closed'):
            run(ROOT/'raw12')
