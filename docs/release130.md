# Binance Quant AI v1.3.0 — Intelligent Trading Engine (Demo candidate)

## Audit and changes

Verified against release/v1.2.0-demo commit cc1e1f9e5d3ed7a577036bd3e7f42293193d1c74. On Ubuntu the user observed active WebSocket streams but zero new trades. The previous code cleared all focused histories on every changed 90-second rotation (including retained symbols); Adaptive also returned warming_price before evaluating its older strategies. Synthetic regression reproduces the latter: a valid six-second directional sequence was rejected as warming_price in Adaptive. The actual dominant historical rejection cannot be recovered without recorded per-symbol reasons.

- Independent actual-quote windows: Adaptive 6/15/30/60/120/300 s; Scalping 6/15 s; Turbo 6 s. Momentum, trend, breakout, mean reversion and scalping; range/trend regime; ranking by net observed displacement proxy. No inferred guarantee or calibrated probability. Long and short both supported. Retains the same cost gate (spread, stressed taker fees, slippage, full funding, edge buffer), directional depth and flow gates, fresh data validation and signed executor. No force-trading.
- Up to 24 focus symbols, stable up to 18 with liquidity-weighted movement ranking, rotation every 180 s unless active position needs inclusion. Actual disconnect resets affected cache; planned subscription changes retain overlapping samples, with disconnected state and freshness gates blocking entry. General stream remains all eligible perpetual USDT contracts. No dynamic subscription protocol change.
- Up to three ranked candidates may be attempted only after a pre-intent HTTP 409 refusal with unchanged journal. At most one submitted intent per execution cycle, unchanged risk and rate bounds. No automatic order retry after ambiguity. Fresh signal and the old guarded sizing, account checks, isolated margin, FOK, server SL/TP, reconciliation and exits remain. Existing dynamic SL/TP and local net/trailing logic unchanged.
- Per-symbol reasons, horizon/strategy, cost vs gross, session counters, planned vs unplanned reconnects, event age (not measured network RTT), CPU percent and peak RSS; version-tagged new trades, old ledger version inferred from profile presence, loss exit reason breakdown (not causal attribution). Existing interface and API paths retained; /demo130 aliases /demo120.
- Shadow alternatives: only expense-qualified ideas rejected by directional confirmation, up to 24 pending observations, actual bid/ask after 30–45 s, stressed costs subtracted conservatively, missed exits recorded. Up to 10,000 completed observations retained, pending measurements not persisted. No orders, no simulated fill probability, no automatic promotion. Existing chronological shadow-review of historical trades and ML models preserved; new trained ML models not included.
- Exactly the same Demo-only host restriction, capital 1000 USDT, work 800, reserve 200, drawdown threshold 500, 5–50x leverage, minimum planned margin 10, per-trade risk 5, profile budgets and order-attempt limits, hourly fee budget 15 USDT, five-loss cooldown. No guarantee of exact execution or profitability.

## Upgrade (Windows + Ubuntu)

Pause v1.2.0 and verify no open positions or regular/conditional orders directly in Binance Demo. Stop old Uvicorn (Ctrl+C in the terminal). Do not delete data or keys.

Windows PowerShell:

    scp "$env:USERPROFILE\Downloads\BinanceQuantAI-1.3.0-update.zip" yerassyl@100.87.170.15:~/Desktop/projects/
    ssh yerassyl@100.87.170.15

Ubuntu:

    cd ~/Desktop/projects
    unzip BinanceQuantAI-1.3.0-update.zip -d bqa130-update
    cd bqa130-update
    python3 update.py --root ~/Desktop/projects/BinanceQuantAI-0.30.0 --check
    python3 update.py --root ~/Desktop/projects/BinanceQuantAI-0.30.0 --apply
    cd ~/Desktop/projects/BinanceQuantAI-0.30.0
    source .venv/bin/activate
    python -m unittest tests.test_demo130 -v
    python -m unittest discover -v
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

Installer verifies old/new hashes, refuses unresolved trades or mode other than paused/off, creates source and SQLite backup, preserves v1.2 settings/equity, models, environment and credentials. On failure stop and share the exact nonsecret message. Do not bypass checks or restore old DB over new trades.

Separate Windows PowerShell, if not already forwarded:

    ssh -N -L 8000:127.0.0.1:8000 yerassyl@100.87.170.15

Open http://127.0.0.1:8000/demo130. If local Ubuntu browser, use the same URL without forwarding.

## Demo acceptance

Verify history and profile on pause, enable Demo, ensure account flat, start Adaptive manually only after local tests pass. Inspect scanner after 2–5 minutes, then 30 minutes: per-symbol reasons, expense/move, planned vs unplanned reconnects, stream freshness, CPU/RSS, versions and shadow results. Check first actual Demo entry and exit, SL/TP and Binance ledger. If no entries, collect reasons rather than disabling safeguards. Test independent profiles only after pause and verified closure. No actual Binance signed calls performed during development; actual fill, profitability, latency and 24/7 stability remain unverified.
