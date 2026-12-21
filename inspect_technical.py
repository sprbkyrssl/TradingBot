import json
import sqlite3
from contextlib import closing
from pathlib import Path
from app.technical import batch

root = Path(__file__).resolve().parent / "samples"
with closing(sqlite3.connect((root/"technical.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
    report = batch(db,json.loads((root/"scan.json").read_text()))
    for x in report["results"]:
        print(x["symbol"], {k:v["trend"] for k,v in x["frames"].items()})
    if report["missing"]:
        raise RuntimeError(report["missing"])
