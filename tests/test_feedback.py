import unittest,sqlite3
from app.feedback import Feedback,signal

class Tests(unittest.TestCase):
    def setUp(self):
        self.f=Feedback(':memory:')
        self.k=('v1','BTCUSDT',4)
    def add(self,i,p=.03,delay=0):
        t=i*18000
        self.f.record(*self.k,t,100,p,.001)
        self.f.settle(*self.k,t,t+14400,99,t+14400+delay)
    def report(self):
        return self.f.review(*self.k,999999,2,2)
    def test_bias(self):
        for i in range(4): self.add(i)
        self.assertEqual(self.report()['status'],'REVIEW_CANDIDATE')
        self.assertEqual(self.report()['candidate']['accuracy'],1)
    def test_late(self):
        for i in range(4): self.add(i,delay=90000)
        self.assertEqual(self.report()['comparisons'],0)
    def test_reject(self):
        for i in range(4): self.add(i,.03 if i<2 else -.01)
        self.assertEqual(self.report()['status'],'KEEP_BASE')
    def test_duplicate(self):
        self.add(0)
        with self.assertRaises(sqlite3.IntegrityError): self.add(0)
        with self.assertRaises(ValueError): self.f.settle(*self.k,0,14400,102,15000)
    def test_time(self):
        self.f.record(*self.k,0,100,0,.01)
        with self.assertRaises(ValueError): self.f.settle(*self.k,0,14400,101,14399)
        with self.assertRaises(ValueError): self.f.settle(*self.k,0,14401,101,15000)
        self.assertEqual(self.report()['settled'],0)
    def test_hold(self):
        self.assertEqual(signal(-.01,.01),'HOLD')
