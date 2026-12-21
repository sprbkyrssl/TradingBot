"""Runs against a disposable database without touching real forecasts."""
import os
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from app.main import app

if __name__ == "__main__":
    with TemporaryDirectory() as folder, TestClient(app) as client:
        os.environ["BQA_DB"] = folder + "/demo.sqlite"
        key = dict(model="demo", symbol="BTCUSDT", hours=4, issued=1700000000)
        client.post("/forecasts", json=dict(key, entry=100, predicted=.02, band=.005)).raise_for_status()
        client.post("/results", json=dict(key, close_time=1700014400, closing=99)).raise_for_status()
        report = client.get("/review?model=demo&symbol=BTCUSDT&hours=4").raise_for_status().json()
        print("Прогноз +2%, факт −1%. Статистика:", report["directions"], report["status"])
