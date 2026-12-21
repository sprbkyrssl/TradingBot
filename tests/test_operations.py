import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import operations as ops, paper, testnet


class Recovery(unittest.TestCase):
    def setUp(self):
        self.dir=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,BQA_DB=str(self.dir/'source.sqlite')))
        paper.change(lambda a:a.control('start',paper.now_ms()))
        testnet.control('enable')

    def test_separate_recovery(self):
        target=self.dir/'new'
        copy=ops.backup()
        ops.restore(copy,target)
        self.assertEqual(paper.load()[1].mode,'running')
        self.assertTrue(testnet.enabled())
        with patch.dict(os.environ,BQA_DB=str(target/'forecasts.sqlite')):
            self.assertFalse(testnet.enabled())
            account=paper.load()[1]
            self.assertFalse(account.auto)
            self.assertEqual(account.mode,'analysis')
        with self.assertRaises(FileExistsError):
            ops.restore(copy,target)

    def test_locked_account(self):
        paper.change(lambda a:a.control('stop',paper.now_ms()))
        ops.restore(ops.backup(),self.dir/'old')
        with patch.dict(os.environ,BQA_DB=str(self.dir/'old/forecasts.sqlite')):
            self.assertEqual(paper.load()[1].mode,'stopped')

    def test_rotation(self):
        manual=ops.backup()
        for day in range(1,9):
            (ops.copies()/f'daily-200101{day:02}-000000-000000.sqlite').touch()
        new=ops.backup(auto=True)
        self.assertTrue(new.exists())
        self.assertIsNone(ops.backup(auto=True))
        self.assertTrue(manual.exists())
        self.assertEqual(len(list(ops.copies().glob('daily-*'))),7)

    def test_reject_bad_file(self):
        bad=self.dir/'bad'
        bad.write_bytes(b'bad database')
        with self.assertRaises(sqlite3.DatabaseError):
            ops.restore(bad,self.dir/'recovered')
        self.assertFalse((self.dir/'recovered/forecasts.sqlite').exists())
