"""Public USD-M Futures quote feed for the v0.50 paper-only experiment.

The exchange's all-bookTicker stream is intentionally sampled at its documented
5-second cadence; this is not a tick-level or execution-quality market feed.
The eligible universe is a snapshot at session start (call discover_symbols
again before starting another session).  No authentication or order calls.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import re
from threading import Event
import time
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

EXCHANGE_INFO_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
STREAM_URL = "wss://fstream.binance.com/public/ws/!bookTicker"
STREAM_INTERVAL_SECONDS = 5
MAX_QUOTE_AGE_MS = 8_000
MAX_FUTURE_MS = 1_500
MAX_METADATA_BYTES = 8 * 1024 * 1024
MAX_SYMBOLS = 3_000
MAX_MESSAGE_BYTES = 1 * 1024 * 1024
SILENCE_SECONDS = 20
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")


@dataclass(frozen=True, slots=True)
class Quote:
    symbol: str
    event_ms: int
    bid: Decimal
    ask: Decimal
    bid_qty: Decimal
    ask_qty: Decimal


class MarketDataError(RuntimeError):
    """No safe public market data available."""


class QuoteRejected(ValueError):
    """Malformed, ineligible or stale quote."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never follow an instruction to send traffic to another host.
        return None


def _valid_symbol(s: object) -> bool:
    return (isinstance(s, str) and 4 < len(s) <= 64 and s.endswith("USDT")
            and all(c.isalnum() or c == "_" for c in s))


def parse_exchange_info(payload: object) -> frozenset[str]:
    if not isinstance(payload, dict):
        raise MarketDataError("Invalid exchangeInfo")
    rows = payload.get("symbols")
    if not isinstance(rows, list) or not (0 < len(rows) <= MAX_SYMBOLS):
        raise MarketDataError("Invalid exchangeInfo symbols")
    result: set[str] = set()
    seen: set[str] = set()
    for record in rows:
        if not isinstance(record, dict):
            raise MarketDataError("Invalid exchangeInfo record")
        symbol = record.get("symbol")
        if not isinstance(symbol, str) or not symbol:
            raise MarketDataError("Missing symbol")
        if symbol in seen:
            raise MarketDataError("Duplicate symbol")
        seen.add(symbol)
        if (record.get("contractType") == "PERPETUAL"
                and record.get("status") == "TRADING"
                and record.get("quoteAsset") == "USDT"
                and record.get("marginAsset") == "USDT"
                and _valid_symbol(symbol)):
            result.add(symbol)
    if not result:
        raise MarketDataError("No eligible USDT perpetuals")
    return frozenset(result)


def discover_symbols() -> frozenset[str]:
    """Download exchange metadata once, bounded and without redirects."""
    opener = build_opener(_NoRedirect())
    req = Request(EXCHANGE_INFO_URL, headers={"Accept": "application/json"},
                  method="GET")
    try:
        with opener.open(req, timeout=10) as response:
            raw = response.read(MAX_METADATA_BYTES + 1)
        if len(raw) > MAX_METADATA_BYTES:
            raise MarketDataError("Oversized exchangeInfo")
        return parse_exchange_info(json.loads(raw))
    except HTTPError as exc:
        # A session start never loops on a rate-limit response.
        raise MarketDataError(f"exchangeInfo HTTP {exc.code}") from exc
    except (OSError, URLError, UnicodeError, ValueError, RecursionError) as exc:
        raise MarketDataError(f"exchangeInfo {type(exc).__name__}") from exc


def _uint(value: object) -> int:
    if type(value) is not int or not (0 < value <= 2**63 - 1):
        raise QuoteRejected("invalid_integer")
    return value


def _positive(value: object) -> Decimal:
    # Binance documents the numeric quote fields as fixed decimal strings.
    if not isinstance(value, str) or len(value) > 64 or not _NUMBER.fullmatch(value):
        raise QuoteRejected("invalid_number")
    try:
        n = Decimal(value)
    except InvalidOperation as exc:
        raise QuoteRejected("invalid_number") from exc
    if not n.is_finite() or n <= 0:
        raise QuoteRejected("invalid_number")
    return n


class QuoteParser:
    """Bounded per-symbol freshness/ordering state for one connection."""

    def __init__(self, symbols: frozenset[str]):
        self.symbols = symbols
        self.last: dict[str, tuple[int, int]] = {}

    def parse(self, record: object, now_ms: int) -> Quote:
        if not isinstance(record, dict) or record.get("e") != "bookTicker":
            raise QuoteRejected("invalid_event")
        symbol = record.get("s")
        if not isinstance(symbol, str) or symbol not in self.symbols:
            raise QuoteRejected("ineligible")
        if "st" in record and (type(record["st"]) is not int or record["st"] != 1):
            raise QuoteRejected("non_usdm")
        # T is the transaction timestamp, E is the event timestamp.
        # Both must be fresh; a newly emitted notice of an old quote isn't
        # evidence that the displayed price is still executable.
        t = _uint(record.get("T"))
        e = _uint(record.get("E"))
        seq = _uint(record.get("u"))
        if any(not -MAX_FUTURE_MS <= now_ms - stamp <= MAX_QUOTE_AGE_MS
               for stamp in (t, e)):
            raise QuoteRejected("stale_or_future")
        if t > e + MAX_FUTURE_MS:
            raise QuoteRejected("invalid_timestamp_order")
        old = self.last.get(symbol)
        if old is not None and (seq <= old[0] or t < old[1]):
            raise QuoteRejected("out_of_order")
        bid, ask = _positive(record.get("b")), _positive(record.get("a"))
        bid_qty, ask_qty = _positive(record.get("B")), _positive(record.get("A"))
        if bid > ask:
            raise QuoteRejected("crossed_book")
        self.last[symbol] = (seq, t)
        return Quote(symbol, t, bid, ask, bid_qty, ask_qty)


def _records(raw: str | bytes) -> list:
    # A raw bookTicker message is normally an object; also accept bounded
    # arrays/combined envelopes to support recorded-test fixtures.
    if not isinstance(raw, (str, bytes)) or len(raw) > MAX_MESSAGE_BYTES:
        raise QuoteRejected("oversized_message")
    try:
        decoded = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise QuoteRejected("invalid_json") from exc
    if isinstance(decoded, dict) and "data" in decoded:
        decoded = decoded["data"]
    if isinstance(decoded, dict):
        return [decoded]
    if isinstance(decoded, list) and len(decoded) <= MAX_SYMBOLS:
        return decoded
    raise QuoteRejected("invalid_message")


class MarketFeed:
    """Blocking worker loop. Callbacks run synchronously on the worker thread.

    on_status receives snapshots of feed health; on_quote receives accepted
    quotes. Caller owns persistence, risk decisions, and any position. The
    caller MUST invalidate historical quote windows when state changes to
    reconnecting and MUST never use missing/stale quotes for position fills.
    Callback exceptions terminate the worker (they are not network failures).
    """

    def __init__(
        self,
        symbols: frozenset[str],
        stop: Event,
        on_quote: Callable[[Quote], None],
        on_status: Callable[[dict], None] | None = None,
        *,
        source=connect,
        clock=time.monotonic,
        wall=time.time,
    ):
        self.symbols = frozenset(symbols)
        if not self.symbols or len(self.symbols) > MAX_SYMBOLS:
            raise ValueError("Invalid eligible universe")
        if not all(_valid_symbol(s) for s in self.symbols):
            raise ValueError("Invalid eligible symbol")
        self.stop = stop
        self.on_quote = on_quote
        self.on_status = on_status or (lambda state: None)
        self.source = source
        self.clock = clock
        self.wall = wall
        self._state = "connecting"
        self._error: str | None = None
        self.messages = self.accepted = self.rejected = self.reconnects = 0
        self._seen: set[str] = set()
        self._last_quote_ms: int | None = None
        self._last_status = -float("inf")
        self._last_symbol_time: dict[str, tuple[int, int]] = {}
        self._reasons: dict[str, int] = {}

    def status(self) -> dict:
        return {
            "state": self._state,
            "messages": self.messages,
            "accepted": self.accepted,
            "rejected": self.rejected,
            "rejection_reasons": dict(self._reasons),
            "reconnects": self.reconnects,
            "seen_symbols": len(self._seen),
            "eligible_symbols": len(self.symbols),
            "last_quote_ms": self._last_quote_ms,
            "error": self._error,
            "interval_seconds": STREAM_INTERVAL_SECONDS,
        }

    def _publish(self, state: str | None = None, error: str | None = None) -> None:
        if state is not None:
            self._state, self._error = state, error
        now = self.clock()
        if state is not None or now - self._last_status >= 1:
            self._last_status = now
            self.on_status(self.status())

    def _reject(self, reason: str) -> None:
        self.rejected += 1
        self._reasons[reason] = self._reasons.get(reason, 0) + 1

    def _process(self, raw: str | bytes, parser: QuoteParser) -> bool:
        self.messages += 1
        try:
            records = _records(raw)
        except QuoteRejected as exc:
            self._reject(str(exc))
            return False
        accepted = False
        for record in records:
            if self.stop.is_set():
                break
            now_ms = int(self.wall() * 1000)
            try:
                # Preserve connection-local ordering state if a candidate is
                # subsequently rejected as a reconnect replay.
                record_symbol = record.get("s") if isinstance(record, dict) else None
                old_local = (parser.last.get(record_symbol)
                             if isinstance(record_symbol, str) else None)
                quote = parser.parse(record, now_ms)
                # A reconnect may restart sequence numbers. Do not replay
                # already-accounted transaction timestamps from older sockets.
                previous = self._last_symbol_time.get(quote.symbol)
                current = (quote.event_ms, parser.last[quote.symbol][0])
                if previous is not None and current <= previous:
                    if old_local is None:
                        parser.last.pop(quote.symbol, None)
                    else:
                        parser.last[quote.symbol] = old_local
                    raise QuoteRejected("out_of_order")
            except QuoteRejected as exc:
                self._reject(str(exc))
                continue
            self._last_symbol_time[quote.symbol] = current
            self._last_quote_ms = max(self._last_quote_ms or 0, quote.event_ms)
            self.accepted += 1
            self._seen.add(quote.symbol)
            accepted = True
            self.on_quote(quote)
        return accepted

    def _connection(self) -> str | None:
        """Only connection/receive operations are caught as network errors.

        Avoid catching callback exceptions as if they were a transport issue.
        """
        parser = QuoteParser(self.symbols)
        try:
            ws = self.source(STREAM_URL, open_timeout=8, close_timeout=2,
                             max_size=MAX_MESSAGE_BYTES, max_queue=64)
        except (OSError, TimeoutError, WebSocketException) as exc:
            return type(exc).__name__
        try:
            self._publish("connected")
            last_valid = self.clock()
            while not self.stop.is_set():
                try:
                    raw = ws.recv(timeout=2)
                except TimeoutError:
                    if self.clock() - last_valid >= SILENCE_SECONDS:
                        return "NoFreshQuotes"
                    self._publish()
                    continue
                except (OSError, WebSocketException) as exc:
                    return type(exc).__name__
                if self.stop.is_set():
                    break
                valid = self._process(raw, parser)
                if valid:
                    last_valid = self.clock()
                    if self._state != "streaming":
                        self._publish("streaming")
                    else:
                        self._publish()
                else:
                    if self.clock() - last_valid >= SILENCE_SECONDS:
                        return "NoFreshQuotes"
                    self._publish()
        finally:
            try:
                ws.close()
            except (OSError, TimeoutError, WebSocketException):
                pass
        return None

    def run(self) -> None:
        delay = 2.0
        try:
            while not self.stop.is_set():
                self._publish("connecting")
                connected_since = self.clock()
                accepted_before = self.accepted
                problem = self._connection()
                if self.stop.is_set():
                    break
                self.reconnects += 1
                self._publish("reconnecting", problem or "ConnectionClosed")
                # Back off repeated failing or empty sessions; reset only
                # after at least 30 s with valid data.
                if (self.accepted > accepted_before
                        and self.clock() - connected_since >= 30):
                    delay = 2.0
                if self.stop.wait(delay):
                    break
                delay = min(delay * 2, 60.0)
        finally:
            self._publish("stopped")
