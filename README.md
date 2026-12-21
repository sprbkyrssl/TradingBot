# Binance Quant AI 0.17.0
**Начните с [инструкции для Ubuntu](START_RU.md).** Для запуска с мониторингом и резервными копиями используйте bash start.sh. Остальные способы запуска ниже предназначены для отдельных модулей.
[Binance Futures Testnet](docs/testnet.md) · проверка доступа, баланса и позиций Binance Demo, проверка параметров и отдельный запуск автоматических демоордеров. Торговля реальными средствами отключена.
[Виртуальный счёт](docs/paper.md) · по умолчанию новые входы выключены. Для автоматического анализа нужны зависимости requirements-ml.txt.
Откройте app/terminal.html в браузере либо запустите API и перейдите на http://127.0.0.1:8000/ · [Гид по терминалу](docs/terminal.md)
[Сравнение версий и автоматическое переобучение](docs/learning.md) · откройте app/learning.html без установки Python. В API доступен GET /learning/dashboard.
[Историческая проверка](docs/backtest.md) · откройте app/backtest.html в браузере без установки Python или запустите GET /backtest/chart.
[Симулятор риска и виртуальный баланс](docs/risk.md). Пример шести сделок доступен через GET /risk/example.
[Ансамбль и причины HOLD](docs/ensemble.md). Проверочный отчёт доступен через GET /ensemble/report.
[Расширенная проверка на LTC и BCH](docs/experiment71.md). Отчёт доступен через GET /ml/experiment71.
[Обучение и результаты Phase 7](docs/ml.md). Отчёт по семи моделям доступен через GET /ml/report.
[Математические модели и проверка](docs/models.md). Результаты в samples/evaluation.json.
Технический анализ — [методика и запуск](docs/technical.md). Пример расчёта по шести парам в samples/technical.json.
Сканер рынка — [инструкция](docs/scanner.md). Пример отчёта в samples/scan.json.

Для работы с историей см. [инструкцию](docs/history.md). В архив включён снимок BTCUSDT.


Локальный сервис публичных котировок и проверки прогнозов. Ключи не нужны. Ручной журнал и расчёты ансамбля разделены. Все сделки виртуальные.

## Рыночные данные

После запуска откройте http://127.0.0.1:8000/market/contracts для просмотра активных бессрочных контрактов USDⓈ-M всех валют котировки. Включены также индексы, тип указан в kind. Поле skipped показывает контракты без пригодных данных. last и mark — последняя цена и цена маркировки, last_funding_rate — ставка в долях единицы. Объёмы за сутки приведены в базовой валюте и валюте котировки. Время рынка в миллисекундах UTC, журнал прогнозов использует секунды.

http://127.0.0.1:8000/market/contracts/BTCUSDT возвращает открытый интерес и закрытые четырёхчасовые свечи для одного контракта. Замените BTCUSDT на symbol из первого запроса. Проверяется непрерывность полученного ряда, история новых пар может быть короткой. Снимок хранится в памяти до 60 секунд. Для записи истории используйте отдельный загрузчик.

Нужен доступ к fapi.binance.com и точные системные часы. Ответ 502 означает ошибку источника, времени или данных. При 429 дождитесь Retry-After. Используйте один процесс. Локальный ограничитель резервирует по 60 условных единиц на запрос, максимум 1200 в минуту или меньше при снижении лимита биржи. Учитывается заголовок использованного веса, но счётчик и паузы не синхронизируются между приложениями и сбрасываются при перезапуске. Справочник https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data

## Быстрая проверка на Windows

Распакуйте ZIP. Откройте папку BinanceQuantAI с файлом demo.py, в адресной строке Проводника введите cmd и нажмите Enter. Для этого способа нужен Python 3.12 с командой py. Интернет нужен при установке пакетов.

```
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-ml.txt
.venv\Scripts\python.exe demo.py
.venv\Scripts\python.exe -m unittest -v
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Демо использует временную базу. На вымышленных данных ожидается LONG → SHORT и INSUFFICIENT_DATA. Одного наблюдения мало для проверки поправки.

## Linux с Python 3.12 и venv

```
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-ml.txt
.venv/bin/python demo.py
.venv/bin/python -m unittest -v
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Запуск через Docker Compose

При наличии Docker с Compose из папки проекта выполните `docker compose up --build`. Не запускайте два сервера на одном порту. Для остановки нажмите Ctrl+C. Команда `docker compose down` сохраняет именованный том forecasts. Удаление тома стирает журнал. Локальный Python хранит отдельную базу в data/forecasts.sqlite. Переменная BQA_DB задаёт путь для Python, BQA_LOG_LEVEL задаёт уровень журналирования, по умолчанию INFO.

## Проверка API

Откройте http://127.0.0.1:8000/health и проверьте trading=false. На http://127.0.0.1:8000/docs откройте нужный метод, нажмите Try it out, заполните поля и нажмите Execute. Доступ без пароля, оставьте сервис на localhost.

1. POST /forecasts записывает прогноз. Пример на вымышленных данных для отдельной версии demo.

```json
{"model":"demo","symbol":"BTCUSDT","hours":4,"issued":1700000000,"entry":100,"predicted":0.02,"band":0.005}
```

2. POST /results принимает цену на конец интервала. Время внесения результата сервер фиксирует сам. При повторе уже сохранённой записи ответ 409 ожидаем.

```json
{"model":"demo","symbol":"BTCUSDT","hours":4,"issued":1700000000,"close_time":1700014400,"closing":99}
```

3. GET /review принимает model=demo, symbol=BTCUSDT, hours=4. Ожидается один переход LONG → SHORT. Времена указаны в секундах Unix. Поддерживаются 4, 24, 168 и 720 часов. Доходность и граница HOLD заданы в долях единицы.

Для остановки Python нажмите Ctrl+C. Подробнее о расчётах см. docs/feedback.md.
