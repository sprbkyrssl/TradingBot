from decimal import Decimal
from threading import Event
import json
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

try:
    from app.market50 import (
        MarketDataError, MarketFeed, QuoteParser, QuoteRejected, STREAM_URL,
        parse_exchange_info, discover_symbols, EXCHANGE_INFO_URL,
        MAX_METADATA_BYTES,
    )
except ModuleNotFoundError:
    from market50 import (
        MarketDataError, MarketFeed, QuoteParser, QuoteRejected, STREAM_URL,
        parse_exchange_info, discover_symbols, EXCHANGE_INFO_URL,
        MAX_METADATA_BYTES,
    )


NOW = 1_800_000_000_000
SYMBOLS = frozenset({"BTCUSDT", "ETHUSDT"})


def contract(symbol, **overrides):
    return dict(symbol=symbol, contractType="PERPETUAL", status="TRADING",
                quoteAsset="USDT", marginAsset="USDT") | overrides


def frame(symbol="BTCUSDT", **overrides):
    return dict(e="bookTicker", s=symbol, u=100, T=NOW - 20, E=NOW - 10,
                b="100.00", a="100.01", B="25", A="10", st=1) | overrides


class FakeSocket:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.closed = False

    def recv(self, timeout):
        try:
            item = next(self.frames)
        except StopIteration:
            raise OSError("disconnected")
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed = True


class QuickEvent(Event):
    def __init__(self):
        super().__init__()
        self.delays = []

    def wait(self, t=None):
        self.delays.append(t)
        if len(self.delays) > 5:
            self.set()
        return self.is_set()


class Market50Tests(unittest.TestCase):
    def test_discovery_filters(self):
        rows = [contract("BTCUSDT"), contract("ETHUSDT"),
                contract("AUSDT", status="PENDING_TRADING"),
                contract("BUSDT", contractType="CURRENT_QUARTER"),
                contract("CUSDT", marginAsset="USDC"),
                contract("DUSDC", quoteAsset="USDC"),
                contract("币安USDT")]
        self.assertEqual(parse_exchange_info({"symbols": rows}), SYMBOLS | {"币安USDT"})

    def test_invalid_or_empty_discovery(self):
        for rows in (None, [], "x", [{}],
                     [contract("BTCUSDT"), contract("BTCUSDT")],
                     [contract("BTCUSDT", status="CLOSE")]):
            with self.subTest(rows=rows), self.assertRaises(MarketDataError):
                parse_exchange_info({"symbols": rows})

    def test_discover_public_get_only(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"symbols": [contract("BTCUSDT")]}).encode()
        with patch(discover_symbols.__module__ + ".build_opener", return_value=opener):
            self.assertEqual(discover_symbols(), frozenset({"BTCUSDT"}))
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, EXCHANGE_INFO_URL)
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertEqual(request.header_items(), [("Accept", "application/json")])
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 10)
        opener.open.return_value.__enter__.return_value.read.assert_called_once_with(
            MAX_METADATA_BYTES + 1)

    def test_discover_http_error_does_not_retry(self):
        opener = MagicMock()
        opener.open.side_effect = HTTPError(EXCHANGE_INFO_URL, 429, "rate limited", {}, None)
        with patch(discover_symbols.__module__ + ".build_opener", return_value=opener):
            with self.assertRaisesRegex(MarketDataError, "HTTP 429"):
                discover_symbols()
        self.assertEqual(opener.open.call_count, 1)

    def test_quote(self):
        p = QuoteParser(SYMBOLS)
        q = p.parse(frame(), NOW)
        self.assertEqual((q.symbol, q.event_ms, q.bid, q.ask, q.bid_qty, q.ask_qty), (
            "BTCUSDT", NOW - 20, Decimal("100"), Decimal("100.01"), Decimal(25),
            Decimal(10)))
        self.assertEqual(p.parse(frame("ETHUSDT"), NOW).symbol, "ETHUSDT")
        raw = frame(u=101)
        del raw["st"]
        self.assertEqual(p.parse(raw, NOW).symbol, "BTCUSDT")

    def test_bad_quotes_do_not_advance_sequence(self):
        cases = [
            ({"s": "BNBUSDT"}, "ineligible"),
            ({"e": "other"}, "invalid_event"),
            ({"st": 2}, "non_usdm"),
            ({"st": True}, "non_usdm"),
            ({"st": "1"}, "non_usdm"),
            ({"T": NOW - 8001}, "stale_or_future"),
            ({"E": NOW + 1501}, "stale_or_future"),
            ({"u": True}, "invalid_integer"),
            ({"u": -1}, "invalid_integer"),
            ({"b": "NaN"}, "invalid_number"),
            ({"b": "1e9999"}, "invalid_number"),
            ({"B": "0"}, "invalid_number"),
            ({"a": "0.01"}, "crossed_book"),
            ({"a": 100.01}, "invalid_number"),
        ]
        for changes, reason in cases:
            with self.subTest(changes=changes):
                p = QuoteParser(SYMBOLS)
                with self.assertRaisesRegex(QuoteRejected, reason):
                    p.parse(frame(**changes), NOW)
                self.assertEqual(p.parse(frame(), NOW).symbol, "BTCUSDT")

    def test_ordering_per_symbol(self):
        p = QuoteParser(SYMBOLS)
        p.parse(frame(), NOW)
        with self.assertRaisesRegex(QuoteRejected, "out_of_order"):
            p.parse(frame(), NOW)
        with self.assertRaisesRegex(QuoteRejected, "out_of_order"):
            p.parse(frame(u=101, T=NOW-21), NOW)
        p.parse(frame(u=101, T=NOW-20), NOW)
        p.parse(frame("ETHUSDT", u=2), NOW)

    def test_reconnect_without_replaying_and_stop(self):
        stop = QuickEvent()
        sockets = [
            FakeSocket([json.dumps(frame()), OSError("network outage")]),
            FakeSocket([json.dumps(frame()), json.dumps(frame(u=1, T=NOW-1))]),
        ]
        created = []
        quotes = []
        statuses = []

        def source(url, **kwargs):
            self.assertEqual(url, STREAM_URL)
            self.assertEqual(kwargs["open_timeout"], 8)
            sock = sockets[len(created)]
            created.append(sock)
            return sock

        def on_quote(q):
            quotes.append(q)
            if len(quotes) == 2:
                stop.set()

        feed = MarketFeed(SYMBOLS, stop, on_quote, statuses.append, source=source,
                          wall=lambda: NOW/1000)
        feed.run()
        self.assertEqual(len(quotes), 2)
        self.assertEqual(feed.rejected, 1)
        self.assertEqual(stop.delays, [2])
        self.assertEqual([s["state"] for s in statuses], [
            "connecting", "connected", "streaming", "reconnecting",
            "connecting", "connected", "streaming", "stopped"])
        self.assertTrue(all(s.closed for s in created))

    def test_failed_connect_backoff_and_stop(self):
        stop = QuickEvent()
        statuses = []

        def source(*a, **k):
            raise OSError("connection failed")

        feed = MarketFeed(SYMBOLS, stop, lambda q: self.fail("unexpected quote"),
                          statuses.append, source=source)
        feed.run()
        self.assertEqual(stop.delays, [2, 4, 8, 16, 32, 60])
        self.assertEqual(feed.reconnects, 6)
        self.assertEqual(statuses[-1]["state"], "stopped")

    def test_callback_errors_not_network_retries(self):
        socket = FakeSocket([json.dumps(frame())])
        def fault(q):
            raise OSError("database operation failed")

        stop = QuickEvent()
        feed = MarketFeed(SYMBOLS, stop, fault,
                          source=lambda *a, **k: socket, wall=lambda: NOW/1000)
        with self.assertRaisesRegex(OSError, "database operation failed"):
            feed.run()
        self.assertTrue(socket.closed)
        self.assertFalse(stop.delays)

    def test_invalid_payloads_rejected_without_advancing_quote(self):
        socket = FakeSocket(["invalid json", json.dumps([frame(st=2)]),
                             json.dumps(frame())])
        stop = Event()
        quotes = []
        def got(q):
            quotes.append(q)
            stop.set()
        feed = MarketFeed(SYMBOLS, stop, got, source=lambda *a, **k: socket,
                          wall=lambda: NOW/1000)
        feed.run()
        self.assertEqual(len(quotes), 1)
        self.assertEqual(feed.status()["rejection_reasons"],
                         {"invalid_json": 1, "non_usdm": 1})


if __name__ == "__main__":
    unittest.main()
