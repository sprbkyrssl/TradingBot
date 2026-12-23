"""Bounded local recording and causal replay of paper-only quote callbacks.

Recording includes the exact feed callback order and receipt timestamps. It
does not contain the full order book, rejected network messages, or exchange
fills. Replay uses receipt time as its processing clock, so it is reproducible
on a fixed file/policy but does not reproduce original CPU/network scheduling.
Incomplete captures are labelled and never get a fabricated terminal fill.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import threading
import time
import zlib
from decimal import Decimal, InvalidOperation

from .analytics50 import analyze_trades
from .market50 import Quote
from .execution85 import scenario, replay_portfolio

FORMAT = 1
MIB = 1024 * 1024
MAX_FILE_BYTES = 64 * MIB
MAX_TOTAL_BYTES = 256 * MIB
MAX_RAW_BYTES = 256 * MIB
MAX_ROWS = 1_000_000
MAX_LINE = 64 * 1024
MAX_REPLAY_SECONDS = 90
MAX_BENCHMARK_SECONDS = 360
MAX_BENCHMARK_RECORDS = 3
RESERVE = 2 * MAX_LINE
NAME = re.compile(r"record-([1-9][0-9]{0,18})\.jsonl\.gz(?:\.part)?\Z")
FINAL_NAME = "record-{}.jsonl.gz"


class RecordingError(ValueError):
    """Recording is unavailable or structurally invalid."""


def _root(root=None):
    path = Path(root) if root is not None else Path(os.getenv("BQA_DB", "data/forecasts.sqlite")).parent / "market_records"
    if path.is_symlink():
        raise RecordingError("recording_directory_symlink")
    return path


def _run_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise RecordingError("invalid_record_id")
    return value


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise RecordingError("invalid_observed_time")
    return float(value)


def _encode(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii") + b"\n"


def _reject_constant(_):
    raise ValueError("nonfinite JSON")


def _decode(value):
    return json.loads(value, parse_constant=_reject_constant)


def _file_size(path):
    try:
        info = path.lstat()
        return info.st_size if stat.S_ISREG(info.st_mode) else 0
    except OSError:
        return 0


def _safe_reader(path):
    if path.is_symlink() or not path.is_file():
        raise RecordingError("recording_unavailable")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise RecordingError("recording_not_regular")
    return os.fdopen(fd, "rb")


class Recorder:
    """Single-worker gzip writer. Disk errors and exhausted quotas disable only recording."""

    def __init__(self, state, root=None):
        self.run_id = state.get("id")
        self.status = "recording"
        self.reason = None
        self.rows = self.quotes = self.feed_events = self.stop_events = 0
        self.raw_bytes = self.bytes_pending = 0
        self.gaps = 0
        self._old_feed = None
        self._raw = self._gzip = None
        self._part = self._final = None
        self._closed = False
        self._finished_at = None
        self._run_status = None
        self._start = state.get("started")
        self._deadline = state.get("deadline")
        self._mode = state.get("mode", "experiment")
        self._universe = state.get("universe", 0)
        self._engine = state.get("engine_version", "unknown")
        self._limit = 0
        self._lock = threading.RLock()
        try:
            _run_id(self.run_id)
            start, deadline = _number(self._start), _number(self._deadline)
            if not start < deadline <= start + 86400:
                raise RecordingError("invalid_duration")
            base = _root(root)
            base.mkdir(mode=0o700, parents=True, exist_ok=True)
            used = sum(_file_size(p) for p in base.iterdir())
            self._limit = min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - used)
            if self._limit <= RESERVE:
                raise RecordingError("disk_quota")
            self._final = base / FINAL_NAME.format(self.run_id)
            self._part = self._final.with_name(self._final.name + ".part")
            if self._final.exists() or self._final.is_symlink():
                raise RecordingError("recording_exists")
            fd = os.open(self._part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            self._raw = os.fdopen(fd, "wb")
            self._gzip = gzip.GzipFile(filename="", mode="wb", fileobj=self._raw, mtime=0)
            header = {"format": FORMAT, "id": self.run_id, "started": start,
                      "deadline": deadline, "minutes": state.get("minutes"),
                      "universe": self._universe, "mode": self._mode,
                      "engine_version": self._engine,
                      "adaptive_enabled": bool(state.get("adaptive_enabled", False))}
            line = _encode(["header", header])
            if len(line) >= MAX_LINE:
                raise RecordingError("header_too_large")
            self._gzip.write(line)
            self.raw_bytes = self.bytes_pending = len(line)
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            self.status = "disabled"
            self.reason = str(exc) if isinstance(exc, RecordingError) else type(exc).__name__
            self._close_handles()
            self._closed = True

    def _close_handles(self):
        ok = True
        for stream in (self._gzip, self._raw):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    ok = False
        self._gzip = self._raw = None
        return ok

    def _append(self, row):
        if self.status != "recording":
            return False
        try:
            line = _encode(row)
            if len(line) > MAX_LINE:
                self.status, self.reason = "truncated", "row_too_large"
                return False
            if self.rows >= MAX_ROWS or self.raw_bytes + len(line) + RESERVE > MAX_RAW_BYTES:
                self.status, self.reason = "truncated", "record_limit"
                return False
            # Worst case: pending uncompressed bytes plus gzip/zlib overhead.
            # Double the estimate to leave margin; reserve space for the footer.
            if self._raw.tell() + 2*(self.bytes_pending + len(line)) + RESERVE > self._limit:
                self.status, self.reason = "truncated", "disk_quota"
                return False
            self._gzip.write(line)
            self.raw_bytes += len(line)
            self.bytes_pending += len(line)
            self.rows += 1
            if self.rows % 512 == 0:
                self._gzip.flush()
                self._raw.flush()
                self.bytes_pending = 0
            return True
        except (OSError, ValueError, TypeError, OverflowError):
            self.status, self.reason = "error", "write_error"
            self._close_handles()
            return False

    def quote(self, q, now):
        with self._lock:
            if self.status != "recording":
                return
            if self._append(["q", now, q.symbol, q.event_ms, str(q.bid), str(q.ask), str(q.bid_qty), str(q.ask_qty)]):
                self.quotes += 1

    def feed(self, info, now):
        with self._lock:
            if self._append(["f", now, dict(info)]):
                self.feed_events += 1
                state = info.get("state")
                if state in {"connecting", "reconnecting", "error", "disconnected"} and self._old_feed in {"streaming", "connected", "running"}:
                    self.gaps += 1
                self._old_feed = state

    def stop(self, now):
        with self._lock:
            if self.stop_events == 0 and self._append(["s", now]):
                self.stop_events += 1

    def summary(self):
        with self._lock:
            size = _file_size(self._final) if self._final is not None else 0
            if not size and self._part is not None:
                size = _file_size(self._part)
            return dict(id=self.run_id, status=self.status, reason=self.reason,
                        started=self._start, deadline=self._deadline, finished_at=self._finished_at,
                        run_status=self._run_status, complete=self.status == "complete",
                        mode=self._mode, engine_version=self._engine, universe=self._universe,
                        rows=self.rows, quotes=self.quotes, feed_events=self.feed_events,
                        stop_events=self.stop_events, disconnects=self.gaps,
                        bytes=size, paper_only=True)

    def finish(self, status, now):
        with self._lock:
            if self._closed:
                return self.summary()
            self._finished_at = now
            self._run_status = status
            if status != "done" and self.status == "recording":
                self.status, self.reason = "incomplete", "session_not_done"
            if self.status == "recording":
                self.status = "complete"
            if self._gzip is not None:
                try:
                    footer = self.summary()
                    # Byte count describes this file before its footer; list/reader
                    # gets the final byte count from stat, not from the footer.
                    self._gzip.write(_encode(["end", footer]))
                    if not self._close_handles():
                        raise OSError("cannot close recording")
                    if self._final.exists() or self._final.is_symlink():
                        raise OSError("recording collision")
                    # No overwrite: even an externally created final name cannot
                    # be silently changed between the collision check and publish.
                    os.link(self._part, self._final)
                    self._part.unlink()
                    self._write_meta()
                except (OSError, ValueError):
                    self.status, self.reason = "error", "finalize_error"
                    self._close_handles()
            self._closed = True
            return self.summary()

    def _write_meta(self):
        # Index is administrative only. Replay verifies the actual stream;
        # a crash before the index is written leaves an unindexed capture.
        meta = self._final.with_name(self._final.name + ".meta")
        fd = os.open(meta, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(_encode(self.summary()))


def list_recordings(root=None):
    """List finalized recordings, plus clearly labelled incomplete crash files."""
    base = _root(root)
    if not base.exists():
        return []
    rows = []
    for path in base.iterdir():
        match = NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        rid = int(match[1])
        if rid >= 2**63:
            continue
        size = _file_size(path)
        if path.name.endswith(".part"):
            # If linked but not removed at a crash, do not report duplicates.
            if (base / FINAL_NAME.format(rid)).exists():
                continue
            rows.append(dict(id=rid, status="partial", complete=False,
                             replayable=False, bytes=size, paper_only=True))
            continue
        meta = path.with_name(path.name + ".meta")
        try:
            with _safe_reader(meta) as stream:
                raw = stream.read(MAX_LINE+1)
            if len(raw) > MAX_LINE:
                raise ValueError("oversized metadata")
            data = _decode(raw)
            if not isinstance(data, dict) or type(data.get("id")) is not int or data.get("id") != rid:
                raise ValueError("invalid metadata")
            # Ignore unrelated arbitrary keys from a modified local sidecar.
            allowed = ("id", "status", "reason", "started", "deadline", "finished_at",
                       "run_status", "complete", "mode", "engine_version", "universe",
                       "rows", "quotes", "feed_events", "stop_events", "disconnects")
            row = {k: data[k] for k in allowed if k in data and type(data[k]) in (str, int, float, bool, type(None))}
            if any(type(v) is float and not math.isfinite(v) for v in row.values()):
                raise ValueError("invalid metadata")
        except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
            row = dict(id=rid, status="unindexed", complete=False)
        row.update(bytes=size, paper_only=True, replayable=0 < size <= MAX_FILE_BYTES)
        rows.append(row)
    return sorted(rows, key=lambda row: row["id"], reverse=True)


def _lines(path, digest=None):
    if not 0 < _file_size(path) <= MAX_FILE_BYTES:
        raise RecordingError("recording_size")
    with _safe_reader(path) as raw, gzip.GzipFile(fileobj=raw, mode="rb") as src:
        total = 0
        for index in range(MAX_ROWS + 3):
            line = src.readline(MAX_LINE+1)
            if not line:
                return
            total += len(line)
            if len(line) > MAX_LINE or total > MAX_RAW_BYTES or not line.endswith(b"\n"):
                raise RecordingError("recording_row_limit")
            if digest is not None:
                digest.update(line)
            try:
                value = _decode(line)
            except (ValueError, UnicodeError, RecursionError) as exc:
                raise RecordingError("invalid_recording_json") from exc
            if not isinstance(value, list) or not value:
                raise RecordingError("invalid_recording_row")
            yield value
        raise RecordingError("recording_row_count")


def _quote(row):
    if len(row) != 8:
        raise RecordingError("invalid_quote_row")
    _, observed, symbol, stamp, *values = row
    if not isinstance(symbol, str) or not 4 < len(symbol) <= 64 or not symbol.endswith("USDT") or not all(c.isalnum() or c == "_" for c in symbol):
        raise RecordingError("invalid_quote_symbol")
    if type(stamp) is not int or not 0 < stamp < 2**63:
        raise RecordingError("invalid_quote_time")
    if any(not isinstance(x, str) or len(x) > 128 for x in values):
        raise RecordingError("invalid_quote_value")
    try:
        numbers = [Decimal(x) for x in values]
        if any(not x.is_finite() or x <= 0 or not math.isfinite(float(x)) or float(x) == 0 for x in numbers) or numbers[0] > numbers[1]:
            raise RecordingError("invalid_quote_values")
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise RecordingError("invalid_quote_values") from exc
    return _number(observed), Quote(symbol, stamp, *numbers)


def _time_budget(value, maximum):
    if value is None:
        return float(maximum)
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise RecordingError("invalid_replay_budget")
    return min(float(value), maximum)


def replay(record_id, *, adaptive=False, research=False, root=None,
           evidence=None, max_seconds=None, execution_scenario="standard"):
    """Run the same Session logic with a local deterministic clock.

    No database, live feed, user career, or global STOP modification. No fills
    after the last captured quote. Time budget is reported as incomplete, not
    a profitable or complete strategy assessment. An ordinary 30m recording
    normally fits the bounds; long captures may intentionally be truncated.
    """
    from .autonomous50 import Session, new_state

    if type(adaptive) is not bool or type(research) is not bool:
        raise RecordingError("invalid_replay_policy")
    try:
        model = scenario(execution_scenario)
    except ValueError as exc:
        raise RecordingError(str(exc)) from exc
    if research:
        adaptive = True
    budget = _time_budget(max_seconds, MAX_REPLAY_SECONDS)
    rid = _run_id(record_id)
    path = _root(root) / FINAL_NAME.format(rid)
    now = 0.0
    state = None
    session = None
    stop_event = threading.Event()
    events = []
    footer = None
    finish = None
    digest = hashlib.sha256()
    counters = {"rows": 0, "quotes": 0, "feed_events": 0, "stop_events": 0}
    disconnects = clock_regressions = 0
    old_feed = None
    timeout = False
    first_receipt = last_receipt = None
    seen_symbols = set()
    budget_start = time.monotonic()

    def clock():
        return now

    def persist(_state, event=None):
        if event is not None:
            events.append(dict(event))

    try:
        rows = _lines(path, digest)
        with _closing_generator(rows):
            first = next(rows, None)
            if not first or len(first) != 2 or first[0] != "header" or not isinstance(first[1], dict):
                raise RecordingError("invalid_recording_header")
            meta = first[1]
            if type(meta.get("format")) is not int or meta.get("format") != FORMAT or type(meta.get("id")) is not int or meta.get("id") != rid:
                raise RecordingError("recording_header_mismatch")
            now = _number(meta.get("started"))
            deadline = _number(meta.get("deadline"))
            minutes = meta.get("minutes")
            if type(minutes) is not int or not 0 < minutes <= 1440 or not math.isclose(deadline-now, minutes*60, abs_tol=.001, rel_tol=0):
                raise RecordingError("invalid_recording_deadline")
            universe = meta.get("universe", 0)
            if type(universe) is not int or not 0 <= universe <= 3000:
                raise RecordingError("invalid_recording_universe")
            options = {"mode": "replay", "adaptive_enabled": adaptive, "evidence": evidence}
            if research:
                options["research_enabled"] = True
            state = new_state(minutes, now, **options)
            state.update(status="running", id=rid, universe=universe, deadline=deadline,
                         execution_scenario=model.name)
            if model.name != "standard":
                state["portfolio"] = replay_portfolio(model.name).snapshot()
            session = Session(state, clock=clock, persist=persist, stop_event=stop_event, replay=True)
            for row in rows:
                # Bound a potentially expensive replay; no silent timeout success.
                if time.monotonic() - budget_start > budget:
                    timeout = True
                    break
                if footer is not None:
                    raise RecordingError("data_after_footer")
                kind = row[0]
                if kind == "end":
                    if len(row) != 2 or not isinstance(row[1], dict):
                        raise RecordingError("invalid_recording_footer")
                    footer = row[1]
                    continue
                if len(row) < 2:
                    raise RecordingError("invalid_recording_row")
                receipt = _number(row[1])
                if receipt < now:
                    clock_regressions += 1
                now = receipt
                if first_receipt is None:
                    first_receipt = now
                last_receipt = now
                counters["rows"] += 1
                if kind == "q":
                    stamp_now, quote = _quote(row)
                    now = stamp_now
                    counters["quotes"] += 1
                    seen_symbols.add(quote.symbol)
                    if len(seen_symbols) > 3000:
                        raise RecordingError("recording_symbol_limit")
                    session.quote(quote, observed_at=now)
                elif kind == "f":
                    if len(row) != 3 or not isinstance(row[2], dict):
                        raise RecordingError("invalid_feed_row")
                    info = row[2]
                    feed_state = info.get("state")
                    if not isinstance(feed_state, str):
                        raise RecordingError("invalid_feed_state")
                    counters["feed_events"] += 1
                    if feed_state in {"connecting", "reconnecting", "error", "disconnected"} and old_feed in {"streaming", "connected", "running"}:
                        disconnects += 1
                    old_feed = feed_state
                    session.feed_status(info, observed_at=now)
                elif kind == "s" and len(row) == 2:
                    counters["stop_events"] += 1
                    state["close_requested"] = True
                    stop_event.set()
                    session.clear_pending("pending_cancelled")
                else:
                    raise RecordingError("unknown_recording_row")
    except (OSError, EOFError, OverflowError, RecursionError, zlib.error) as exc:
        raise RecordingError("unreadable_recording") from exc
    if state is None or session is None:
        raise RecordingError("empty_recording")
    if footer is None and not timeout:
        raise RecordingError("missing_recording_footer")
    if footer is not None:
        if type(footer.get("id")) is not int or footer.get("id") != rid or any(type(footer.get(k)) is not int or footer.get(k) != v for k, v in counters.items()):
            raise RecordingError("recording_footer_mismatch")
        if footer.get("disconnects") != disconnects:
            raise RecordingError("recording_disconnect_mismatch")
        finish = _number(footer.get("finished_at"))
        if finish < now:
            clock_regressions += 1
        # No quote fabrication. At an ordinary completed end, a flat account
        # may be marked done without inventing an exit. A position stays open.
        if not session.portfolio.position and footer.get("run_status") == "done" and (finish >= state["deadline"] or state["close_requested"]):
            state["status"] = "done"
            state["close_requested"] = True
            session.clear_pending("pending_cancelled")
    original_complete = bool(footer and footer.get("complete") is True and footer.get("run_status") == "done")
    unresolved = session.portfolio.position is not None
    coverage_complete = bool(original_complete and not timeout and not clock_regressions
                             and not unresolved and state["status"] == "done" and counters["quotes"] > 0)
    if not coverage_complete:
        state["status"] = "incomplete"
    session.checkpoint()
    params = state["portfolio"]["params"]
    stats = analyze_trades(events, fee_rate=params["fee_rate"], slippage=params["slippage"])
    exits = [e for e in events if e.get("event") == "exit"]
    # Replay produces its own ledger; sum the valid closed net components rather
    # than approximating a portfolio-wide profit factor from per-run ratios.
    net_components = None if stats["invalid_exits"] or stats["invalid_events"] else {
        "wins_net": math.fsum(e["net"] for e in exits if e["net"] > 0),
        "losses_net_abs": math.fsum(-e["net"] for e in exits if e["net"] < 0),
    }
    result = dict(record_id=rid, adaptive_enabled=adaptive, research_enabled=research, paper_only=True,
                  status=state["status"], complete=coverage_complete,
                  execution_scenario=model.name, execution_settings=dict(fee_rate=model.fee_rate, slippage=model.slippage, entry_delay=model.entry_delay, liquidity_multiple=model.liquidity_multiple),
                  coverage=dict(**counters, disconnects=disconnects,
                                clock_regressions=clock_regressions,
                                recording_complete=original_complete,
                                timeout=timeout, unresolved_position=unresolved,
                                receipt_clock=True, continuous_market=False,
                                callback_sequence_complete=original_complete and not timeout,
                                feed_gaps_reported=disconnects > 0, seen_symbols=len(seen_symbols),
                                expected_symbols=universe, first_receipt=first_receipt, last_receipt=last_receipt,
                                stream_sha256=digest.hexdigest() if footer is not None and not timeout else None),
                  reason=("replay_time_limit" if timeout else
                          None if coverage_complete else "incomplete_capture_or_execution"),
                  started=state["started"], deadline=state["deadline"], source_finished_at=finish,
                  source_mode=meta.get("mode", "unknown"), source_engine=meta.get("engine_version", "unknown"),
                  portfolio=state["portfolio"], reasons=state.get("reasons", {}),
                  statistics=stats, net_components=net_components,
                  event_count=len(events), events=events[-200:],
                  notes=["Receipt-clock simulation; the live code may finish computing after callback receipt and make different decisions.",
                         "Every policy starts with independent virtual 50 USDT, even for a career recording.",
                         "Recorded top-of-book only; no queue, funding, or full depth.",
                         "Complete means callback capture and resolved replay, not continuous exchange-market coverage.",
                         "Disconnections and silence are preserved; no synthetic closing price.",
                         "Repeated evaluation of the same recording is not independent evidence."])
    return result


class _closing_generator:
    def __init__(self, gen):
        self.gen = gen

    def __enter__(self):
        return self.gen

    def __exit__(self, *_):
        self.gen.close()


def _skipped_policy(rid, policy, reason):
    return dict(record_id=rid, paper_only=True, status="incomplete", complete=False,
                adaptive_enabled=policy != "baseline", research_enabled=policy == "research",
                coverage={"timeout": reason.endswith("time_limit")}, reason=reason)


def _comparable(results):
    """Require complete resolution and the same verified stream for each policy."""
    streams = set()
    for result in results:
        if not result.get("complete"):
            return False
        stats = result.get("statistics", {})
        if stats.get("invalid_events") != 0 or stats.get("invalid_exits") != 0:
            return False
        coverage = result["coverage"]
        fingerprint = coverage.get("stream_sha256")
        if not fingerprint or not coverage.get("callback_sequence_complete"):
            return False
        streams.add((fingerprint, result["started"], result["deadline"],
                     result["source_finished_at"], coverage["first_receipt"],
                     coverage["last_receipt"], coverage["rows"]))
    return len(streams) == 1


def compare(record_id, *, root=None, evidence=None, include_research=False, max_seconds=None):
    """Compare policies on identical recorded callbacks, without learning or promotion.

    Legacy callers receive baseline and adaptive; research is explicit. A shared
    deadline limits total execution time in addition to each replay's own cap.
    An unrun variant is labelled incomplete instead of manufacturing a result.
    """
    rid = _run_id(record_id)
    if type(include_research) is not bool:
        raise RecordingError("invalid_replay_policy")
    policies = ("baseline", "adaptive", "research") if include_research else ("baseline", "adaptive")
    budget = _time_budget(max_seconds, MAX_REPLAY_SECONDS * len(policies))
    deadline = time.monotonic() + budget
    variants = {}
    for policy in policies:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            variants[policy] = _skipped_policy(rid, policy, "comparison_time_limit")
            continue
        variants[policy] = replay(
            rid, adaptive=policy != "baseline", research=policy == "research",
            root=root, evidence=evidence if policy != "baseline" else None,
            max_seconds=remaining,
        )
    comparable = _comparable(variants.values())
    return dict(record_id=rid, **variants,
                complete=comparable, comparable=comparable, paper_only=True,
                note="Comparison only; does not select, promote or learn a policy.")


def _compact_result(result):
    """No raw quote data or replay event arrays in cohort reports."""
    fields = ("record_id", "status", "reason", "complete", "paper_only", "adaptive_enabled",
              "research_enabled", "started", "deadline", "source_finished_at", "source_mode",
              "source_engine", "coverage", "net_components", "execution_scenario", "execution_settings")
    compact = {k: result[k] for k in fields if k in result}
    if "statistics" in result:
        compact["statistics"] = {"overall": result["statistics"]["overall"],
                                 "invalid_exits": result["statistics"]["invalid_exits"],
                                 "invalid_events": result["statistics"]["invalid_events"]}
    return compact


def _aggregate(results):
    overalls = [result["statistics"]["overall"] for result in results]
    count = sum(x["trades"] for x in overalls)
    wins = sum(x["wins"] for x in overalls)
    losses = sum(x["losses"] for x in overalls)
    net = math.fsum(x["net"] for x in overalls)
    wins_net = math.fsum(result["net_components"]["wins_net"] for result in results)
    losses_net = math.fsum(result["net_components"]["losses_net_abs"] for result in results)
    covered = sum(x["expense_sensitivity"]["covered_trades"] for x in overalls)
    stress = (math.fsum(x["expense_sensitivity"]["stress_net"] for x in overalls
                        if x["trades"] > 0)
              if count > 0 and covered == count else None)
    return dict(sessions=len(results), trades=count, wins=wins, losses=losses,
                breakeven=count - wins - losses, win_rate=wins / count if count else None,
                net=net, mean_session_net=net / len(results), expectancy=net / count if count else None,
                gross=math.fsum(x["gross"] for x in overalls), fees=math.fsum(x["fees"] for x in overalls),
                profit_factor=wins_net / losses_net if losses_net else None,
                profitable_sessions=sum(x["net"] > 0 for x in overalls),
                stress_net=stress, stress_covered_trades=covered)


def benchmark(record_ids, *, root=None, max_seconds=MAX_BENCHMARK_SECONDS):
    """Offline, explicit cohort of 1–3 distinct, non-overlapping recordings.

    Every recording is replayed from independent 50 USDT under the same three
    fixed policies. Aggregate only if every requested recording is fully
    comparable; never silently drop a bad or overlapping recording. Separate
    recordings are not compounded and do not become self-evaluation evidence.
    """
    if not isinstance(record_ids, (list, tuple)) or not 1 <= len(record_ids) <= MAX_BENCHMARK_RECORDS:
        raise RecordingError("benchmark_record_limit")
    ids = [_run_id(rid) for rid in record_ids]
    if len(ids) != len(set(ids)):
        raise RecordingError("benchmark_duplicate_ids")
    budget = _time_budget(max_seconds, MAX_BENCHMARK_SECONDS)
    deadline = time.monotonic() + budget
    policies = ("baseline", "adaptive", "research")
    records, intervals = [], []
    indexed = {row["id"]: row for row in list_recordings(root)}
    for rid in ids:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            records.append(dict(record_id=rid, complete=False, comparable=False, reason="benchmark_time_limit"))
            continue
        # Index preflight is just a fast refusal; only replayed stream footers
        # and fingerprints can establish a comparable complete result.
        meta = indexed.get(rid)
        if not meta or not meta.get("replayable") or meta.get("complete") is not True:
            records.append(dict(record_id=rid, complete=False, comparable=False, reason="recording_not_complete"))
            continue
        try:
            comparison = compare(rid, root=root, include_research=True, max_seconds=remaining)
        except RecordingError as exc:
            records.append(dict(record_id=rid, complete=False, comparable=False, reason=str(exc)))
            continue
        row = dict(record_id=rid, complete=comparison["complete"], comparable=comparison["comparable"],
                   **{name: _compact_result(comparison[name]) for name in policies})
        records.append(row)
        if row["comparable"]:
            source = row["baseline"]
            start = min(source["started"], source["coverage"]["first_receipt"])
            finish = max(source["source_finished_at"], source["coverage"]["last_receipt"])
            intervals.append((start, finish, rid))
    # Use verified callback/source intervals, not mutable sidecar timestamps.
    # A completed early-stop recording ends at its actual receipt/finish.
    intervals.sort()
    overlaps = []
    for i, (start, end, rid) in enumerate(intervals):
        for next_start, next_end, next_rid in intervals[i+1:]:
            if next_start <= end and start <= next_end:
                overlaps.append([rid, next_rid])
    complete = len(intervals) == len(ids) and not overlaps
    aggregates = ({name: _aggregate([row[name] for row in records]) for name in policies}
                  if complete else None)
    return dict(paper_only=True, record_ids=ids, records=records, complete=complete,
                comparable=complete, aggregates=aggregates, overlaps=overlaps,
                reason=None if complete else ("overlapping_recordings" if overlaps else "incomplete_comparison"),
                note="Independent 50 USDT sessions; sums are not compound account returns. "
                     "Repeated replays are not independent market evidence. No policy promotion or learning.")
