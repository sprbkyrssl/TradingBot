import unittest,json
from fastapi.testclient import TestClient
from app.main import app


class Terminal(unittest.TestCase):
    def test_offline_data(self):
        with TestClient(app) as client:
            response=client.get('/').raise_for_status()
            self.assertIn('text/html',response.headers['content-type'])
            bundle,_=json.JSONDecoder().raw_decode(response.text.split('const D=',1)[1])
            self.assertFalse(bundle['pred']['trading'])
            self.assertEqual(len(bundle['bars']),6)
            for s,intervals in bundle['bars'].items():
                for k,rows in intervals.items():
                    self.assertEqual(len(rows),500)
                    self.assertEqual(rows[-1][4],bundle['tech'][s][k]['close'])
                for h in ['4','24','168','720']:
                    self.assertIn(s,bundle['pred']['hours'][h])
