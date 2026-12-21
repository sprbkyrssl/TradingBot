import unittest
import sqlite3
from fastapi import HTTPException
from app.history import connect, save, sync, window, bounds, STEPS
from unittest.mock import patch
import os

H = STEPS['1h']
T = 480000*H


def row(t):
    return [t,'1','3','1','2','10',t+H-1]


class History(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ,BQA_DB=':memory:'):
            self.db=connect()
        self.addCleanup(self.db.close)

    def put(self,rows):
        save(self.db,'BTCUSDT','1h',T,T+3*H,rows)

    def test_duplicates(self):
        self.put([row(T)]*2)
        self.put([row(T)])
        self.assertEqual(self.db.execute('select count(*) from candles').fetchone()[0],1)

    def test_atomic(self):
        with self.assertRaises(ValueError):
            self.put([row(T),row(T+3*H)])
        self.assertFalse(self.db.execute('select * from candles').fetchall())

    def test_asof(self):
        self.put([row(T),row(T+H)])
        for cutoff in (T+H,T+2*H-1):
            self.assertEqual(window(self.db,'BTCUSDT','1h',cutoff,1)[0]['start_ms'],T)

    def test_hole(self):
        self.put([row(T),row(T+2*H)])
        with self.assertRaises(HTTPException):
            window(self.db,'BTCUSDT','1h',T+3*H,3)
        def fetch(path,**params):
            self.assertEqual(params['startTime'],T+H)
            self.assertEqual(params['endTime'],T+2*H-1)
            return [row(T+H)]
        self.assertEqual(sync(self.db,fetch,'BTCUSDT','1h',T+3*H,T)['missing'],0)

    def test_resume(self):
        def fetch(path,**params):
            if params['startTime']>T:
                raise TimeoutError
            return [row(T+i*H) for i in range(1500)]
        with self.assertRaises(TimeoutError):
            sync(self.db,fetch,'BTCUSDT','1h',T+1501*H,T)
        a=sync(self.db,lambda *a,**k:[row(T+1500*H)],'BTCUSDT','1h',T+1501*H,T)
        self.assertEqual((a['pages'],a['stored']),(1,1501))

    def test_empty(self):
        a=sync(self.db,lambda *a,**k:[],'BTCUSDT','1h',T+H,T)
        self.assertEqual(a['missing'],1)

    def test_leap(self):
        self.assertEqual(bounds(1709164800000,1,H)[0],1614470400000)
