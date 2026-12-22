FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt requirements-ml.txt ./
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir -r requirements-ml.txt && useradd -m bot && mkdir /data && chown bot /data
COPY app app
COPY train_ml.py collect71.py experiment71.py collect8.py evaluate8.py scan8.py paper_hour.py ./
COPY raw71 raw71
USER bot
ENV BQA_DB=/data/forecasts.sqlite
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","8000"]
