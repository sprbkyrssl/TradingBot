# Binance Quant AI v1.3.1 — Stability & Connection Update (Demo only)

Base: release/v1.3.0-demo commit 7ce2f5b2b7ed848a88e69be1cb1631863d4cbb98.
The previous Connect button called /testnet/mode/enable and public /testnet/ping, then showed a success string. The dashboard refreshed from /demo120/status every three seconds and replaced it with the initial engine message "Отключено". Public ping did not authenticate keys. No trading strategy or risk limit changed.

- Connection state (disabled, unchecked, checking, verified, stale, error) independent of execution mode and three WebSocket streams. Verification is signed read-only GET /fapi/v3/account, using OS keyring, existing Demo-only host, saved account identity check. No order or test order. An authenticated read does not prove trading permission or that positions/orders are flat. Existing guarded start separately verifies modes, identity, orders, position and risk.
- Explicit protected POST /demo120/connection/check with X-BQA-Demo: testnet and X-BQA-Execution: demo-only. Idle monitoring rechecks eligible connection every 30 s (plus worker/API time); ordinary manual retries throttled for five seconds and HTTP 429 for five minutes. Status requests do not issue Binance requests, and valid signed account snapshot/start during running refreshes last authorization. After 90 s without verification status is stale. Existing WebSocket reconnection and execution backoff retained; no automatic resume of trading or blind retry. Error status contains only internal safe messages and optional bounded negative numeric Binance error code, never raw body, key or signature.
- Startup pauses persisted running mode before workers start; graceful shutdown sets stop-entry gate, attempts to persist paused under shared engine/process lock. Pending journal, active positions, closing mode, halt, data and model history preserved. Does not close positions on shutdown. If timeout/SIGKILL or in-flight request prevents persistence, startup pauses and reconciles; no guarantee of instantaneous cancellation of already sent orders.
- All existing routes remain, /demo131 aliases new page. History new fills tagged 1.3.1. No real endpoints enabled. Capital, reserve, margin, leverage, emergency halt and all scalping settings unchanged.

## Installation

On v1.3.0 put trading on pause, verify no positions or ordinary/conditional orders directly on Binance Demo. If dashboard message is confusing, execute while old Uvicorn is running (read response filtered, no key):
    curl -fsS -X POST -H 'X-BQA-Demo: testnet' -H 'X-BQA-Execution: demo-only' http://127.0.0.1:8000/demo120/control/pause | python3 -c 'import json,sys; d=json.load(sys.stdin); print("mode:",d["mode"],"active:",d["active"])'
Expect paused (or off if no state) and active 0. Stop using Ctrl+C. If positions exist, finish closing and reconciliation before stopping; do not bypass the installer. Old v1.3.0 will not acquire the new shutdown behavior until updated.

Windows PowerShell:
    scp "$env:USERPROFILE\Downloads\BinanceQuantAI-1.3.1-update.zip" yerassyl@100.87.170.15:~/Desktop/projects/
    ssh yerassyl@100.87.170.15

Ubuntu:
    cd ~/Desktop/projects
    unzip BinanceQuantAI-1.3.1-update.zip -d bqa131-update
    cd bqa131-update
    python3 update.py --root ~/Desktop/projects/BinanceQuantAI-0.30.0 --check
    python3 update.py --root ~/Desktop/projects/BinanceQuantAI-0.30.0 --apply
    cd ~/Desktop/projects/BinanceQuantAI-0.30.0
    source .venv/bin/activate
    python -m unittest tests.test_demo131 -v
    python -m unittest discover -v
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

Existing SQLite (including demo130_shadow), profiles, keyring, models and environment are preserved. Installer checks source hashes, local processes and journal flat/paused; saves backup. If check fails stop; do not edit mode manually.

Windows separate PowerShell if no existing tunnel:
    ssh -N -L 8000:127.0.0.1:8000 yerassyl@100.87.170.15
Open http://127.0.0.1:8000/demo131 and refresh Ctrl+F5. Enable Demo. Wait for API authorization confirmed, trading paused. WS 0/3 while flat and paused is expected. Test connection only:
    curl -fsS -H 'X-BQA-Demo: testnet' http://127.0.0.1:8000/demo120/status | python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps({k:d.get(k) for k in ("version","mode","connection","last_check","retry")},ensure_ascii=False,indent=2))'

Check direct Demo absence of positions and both types of order before manual Start. Verify fresh feeds, scan and guards. Pause, stop Uvicorn, confirm saved mode on next startup; if forced termination or pending orders, verify on exchange. Local tests are synthetic; real signed account request with user's keys, live reconnects, trade execution and actual browser rendering are not verified here.
