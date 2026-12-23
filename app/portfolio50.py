"""Experimental, isolated, no-leverage paper portfolio.

No exchange order execution. All P&L uses hypothetical top-of-book fills with
fixed adverse slippage; gaps, queueing, liquidity, funding and actual exchange
execution can differ. Risk limits are sizing and halt rules, not loss guarantees.
Timestamps are Unix seconds.
"""
from __future__ import annotations

import copy
import math
from typing import Any


class Portfolio50:
    VERSION = 1
    # Arm only after realistic liquidation would clear every modeled cost and
    # earn a further three basis points of entry notional. This is a fixed,
    # experimental buffer, not an estimate of future profitability.
    TRAIL_ARM_BUFFER_PCT = 0.0003
    # Predeclared paper-only research hypotheses, not fitted to any recent
    # trades.  The original portfolio remains the default policy.
    RESEARCH_MAX_HOLD_SECONDS = 300.0
    RESEARCH_MAX_STOP_PCT = 0.0015
    RESEARCH_MAX_TARGET_PCT = 0.01
    RESEARCH_MAX_TRAIL_PCT = 0.001
    RESEARCH_MAX_NOTIONAL = 25.0

    def __init__(
        self,
        capital: float = 50.0,
        fee_rate: float = 0.0005,
        slippage: float = 0.0002,
        max_notional: float = 25.0,
        risk_pct: float = 0.005,
        max_session_loss: float = 0.03,
        max_drawdown: float = 0.10,
        max_quote_age: float = 12.0,
        career: bool = False,
    ) -> None:
        params = {
            "capital": capital,
            "fee_rate": fee_rate,
            "slippage": slippage,
            "max_notional": max_notional,
            "risk_pct": risk_pct,
            "max_session_loss": max_session_loss,
            "max_drawdown": max_drawdown,
            "max_quote_age": max_quote_age,
        }
        if not all(self._finite_number(v) for v in params.values()):
            raise ValueError("Non-finite portfolio parameters")
        if type(career) is not bool:
            raise ValueError("Invalid career flag")
        if not (
            0 < capital <= (1e9 if career else 50)
            and (not career or max_notional <= 25)
            and 0 < max_notional <= capital
            and 0 <= fee_rate < 0.05
            and 0 <= slippage < 0.05
            and 0 < risk_pct <= 0.005
            and 0 < max_session_loss <= 0.03
            and 0 < max_drawdown <= 0.10
            and 0 < max_quote_age <= 12
        ):
            raise ValueError("Portfolio parameters outside conservative paper limits")
        if career:
            params["career"] = True
        self.params = params
        self.initial = float(capital)
        self.balance = float(capital)
        self.equity = float(capital)
        self.peak_equity = float(capital)
        self.drawdown = 0.0  # maximum observed drawdown in USDT
        self.fees = 0.0
        self.realized_net = 0.0
        self.trades = 0
        self.position: dict[str, Any] | None = None
        self.halted = False
        self.lifetime_halted = False
        self.last_reason = "ready"

    @staticmethod
    def _finite_number(value: Any) -> bool:
        return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)

    def _quote_valid(self, bid: float, ask: float, ts: float, now: float) -> bool:
        if not all(self._finite_number(x) for x in (bid, ask, ts, now)):
            self.last_reason = "invalid_quote"
            return False
        if not 0 < bid <= ask:
            self.last_reason = "invalid_quote"
            return False
        if ts < 0 or now < 0 or ts > now + 1.5 or now - ts > self.params["max_quote_age"]:
            self.last_reason = "stale_quote"
            return False
        return True

    @staticmethod
    def _mid(bid: float, ask: float) -> float:
        return bid + (ask - bid) / 2

    def _fill(self, direction: int, bid: float, ask: float) -> float:
        slip = self.params["slippage"]
        return ask * (1 + slip) if direction == 1 else bid * (1 - slip)

    def _update_equity(self, equity: float) -> None:
        self.equity = equity
        self.peak_equity = max(self.peak_equity, equity)
        self.drawdown = max(self.drawdown, self.peak_equity - equity)
        if self.params.get("career") and self.peak_equity - equity >= self.peak_equity * self.params["max_drawdown"]:
            self.lifetime_halted = True
        if (
            self.lifetime_halted or
            self.initial - equity >= min(50, self.initial) * self.params["max_session_loss"]
            or self.peak_equity - equity >= self.peak_equity * self.params["max_drawdown"]
        ):
            self.halted = True

    def open(
        self,
        symbol: str,
        side: str | int,
        bid: float,
        ask: float,
        ts: float,
        now: float,
        strategy: str = "",
        stop_pct: float = 0.0015,
        target_pct: float = 0.003,
        trail_pct: float = 0.001,
        exit_policy: str = "legacy",
    ) -> dict[str, Any] | None:
        """Take one hypothetical position if funds, quote and risk checks pass.

        Quantity is capped by cash including entry fee, notional, and estimated
        stop loss including both fees, spread and slippage. A gap may cost more.
        """
        if exit_policy not in ("legacy", "research") or (
            exit_policy == "research" and self.params.get("career")
        ):
            self.last_reason = "invalid_exit_policy"
            return None
        research = exit_policy == "research"
        if self.halted:
            self.last_reason = "risk_halt"
            return None
        if self.position is not None:
            self.last_reason = "position_limit"
            return None
        if not self._quote_valid(bid, ask, ts, now):
            return None
        if side == "LONG" or (type(side) is int and side == 1):
            direction = 1
        elif side == "SHORT" or (type(side) is int and side == -1):
            direction = -1
        else:
            self.last_reason = "invalid_side"
            return None
        if not isinstance(symbol, str) or not symbol or len(symbol) > 64:
            self.last_reason = "invalid_symbol"
            return None
        if not (
            all(self._finite_number(x) for x in (stop_pct, target_pct, trail_pct))
            and 0 < stop_pct <= 0.1
            and 0 < target_pct <= 0.5
            and 0 < trail_pct <= 0.1
            and (not research or (
                stop_pct <= self.RESEARCH_MAX_STOP_PCT
                and target_pct <= self.RESEARCH_MAX_TARGET_PCT
                and trail_pct <= self.RESEARCH_MAX_TRAIL_PCT
            ))
        ):
            self.last_reason = "invalid_levels"
            return None
        mid = self._mid(bid, ask)
        entry = self._fill(direction, bid, ask)
        # At estimated stop use the same proportional spread and adverse slip.
        estimated_exit = self._fill(-direction, bid, ask) * (1 - direction * stop_pct)
        fee_rate = self.params["fee_rate"]
        estimated_unit_loss = direction * (entry - estimated_exit) + fee_rate * (
            entry + estimated_exit
        )
        risk_budget = min(50, self.initial, self.balance) * self.params["risk_pct"]
        if not (
            self.balance > 0
            and math.isfinite(entry)
            and entry > 0
            and math.isfinite(estimated_unit_loss)
            and estimated_unit_loss > 0
            and risk_budget > 0
        ):
            self.last_reason = "invalid_risk"
            return None
        notional_cap = min(self.params["max_notional"], self.RESEARCH_MAX_NOTIONAL) if research else self.params["max_notional"]
        qty = min(
            notional_cap / entry,
            self.balance / (entry * (1 + fee_rate)),
            risk_budget / estimated_unit_loss,
        )
        entry_fee = entry * qty * fee_rate
        if not math.isfinite(qty) or qty <= 0:
            self.last_reason = "invalid_quantity"
            return None
        # Check risk limits before mutating any account state.
        mark_price = self._fill(-direction, bid, ask)
        mark_equity = self.balance - entry_fee + direction * (mark_price - entry) * qty - mark_price * qty * fee_rate
        if not math.isfinite(mark_equity) or (
            self.initial - mark_equity >= min(50, self.initial) * self.params["max_session_loss"]
            or self.peak_equity - mark_equity >= self.peak_equity * self.params["max_drawdown"]
        ):
            self.last_reason = "insufficient_risk_budget"
            return None
        self.balance -= entry_fee
        self.fees += entry_fee
        self.position = {
            "symbol": symbol,
            "side": "LONG" if direction == 1 else "SHORT",
            "direction": direction,
            "entry": entry,
            "qty": qty,
            "notional": entry * qty,
            "entry_fee": entry_fee,
            "origin": mid,
            "opened": ts,
            "last_ts": ts,
            "last_bid": bid,
            "last_ask": ask,
            "best_move": 0.0,
            "trail_armed": False,
            "trail_peak_net": None,
            "trail_arm_buffer": entry * qty * self.TRAIL_ARM_BUFFER_PCT,
            "strategy": str(strategy),
            "stop_pct": stop_pct,
            "target_pct": target_pct,
            "trail_pct": trail_pct,
            "estimated_stop_loss": qty * estimated_unit_loss,
            "mark_price": mark_price,
            "open_net": mark_equity - (self.balance + entry_fee),
            "best_net": mark_equity - (self.balance + entry_fee),
            "worst_net": mark_equity - (self.balance + entry_fee),
        }
        research_metadata = {}
        if research:
            self.position.update(
                exit_policy="research",
                net_floor=None,
                max_hold_seconds=self.RESEARCH_MAX_HOLD_SECONDS,
            )
            research_metadata = {
                "exit_policy": "research",
                "net_floor": None,
                "max_hold_seconds": self.RESEARCH_MAX_HOLD_SECONDS,
                "stop_pct": stop_pct,
                "target_pct": target_pct,
                "trail_pct": trail_pct,
            }
        self._update_equity(mark_equity)
        self.last_reason = "entry"
        return {
            "event": "entry",
            "time": ts,
            "symbol": symbol,
            "side": self.position["side"],
            "entry": entry,
            "qty": qty,
            "fee": entry_fee,
            "notional": self.position["notional"],
            "estimated_stop_loss": self.position["estimated_stop_loss"],
            "strategy": self.position["strategy"],
            "trail_armed": False,
            "trail_peak_net": None,
            "trail_arm_buffer": self.position["trail_arm_buffer"],
            "balance": self.balance,
            "equity": self.equity,
            "reason": self.last_reason,
            **research_metadata,
        }

    def mark(
        self,
        symbol: str,
        bid: float,
        ask: float,
        ts: float,
        now: float,
        force: bool = False,
    ) -> dict[str, Any] | None:
        """Mark open position; exit only with a fresh, ordered market quote."""
        p = self.position
        if p is None or p["symbol"] != symbol:
            return None
        if not self._quote_valid(bid, ask, ts, now):
            return None
        if ts < p["last_ts"] or (ts == p["last_ts"] and not force):
            self.last_reason = "out_of_order_quote"
            return None
        # A force close at the same timestamp may use only the previously accepted quote.
        if ts == p["last_ts"] and (bid != p["last_bid"] or ask != p["last_ask"]):
            self.last_reason = "out_of_order_quote"
            return None
        direction, qty, entry = p["direction"], p["qty"], p["entry"]
        exit_price = self._fill(-direction, bid, ask)
        gross = direction * (exit_price - entry) * qty
        exit_fee = abs(exit_price * qty) * self.params["fee_rate"]
        exit_equity = self.balance + gross - exit_fee
        move = direction * (self._mid(bid, ask) / p["origin"] - 1)
        if not all(math.isfinite(x) for x in (exit_price, gross, exit_fee, exit_equity, move)):
            self.last_reason = "invalid_mark"
            return None
        net = gross - exit_fee - p["entry_fee"]
        if not math.isfinite(net):
            self.last_reason = "invalid_mark"
            return None
        p.update(
            last_ts=ts,
            last_bid=bid,
            last_ask=ask,
            mark_price=exit_price,
            open_net=net,
            best_move=max(p["best_move"], move),
            best_net=max(p.get("best_net", p["open_net"]), net),
            worst_net=min(p.get("worst_net", p["open_net"]), net),
        )
        # Unlike tracking the raw mid-price move, executable liquidation P&L
        # incorporates the entry fill, bid/ask spread at exit, adverse
        # slippage, and both fees. Do not arm on a favorable price move that
        # would actually leave the trade in the red. After arming, a gap can
        # still result in a negative exit: the hard stop remains active and
        # no hypothetical limit fill is substituted for the observed quote.
        if p["trail_armed"]:
            p["trail_peak_net"] = max(p["trail_peak_net"], net)
        elif net > p["trail_arm_buffer"]:
            p["trail_armed"] = True
            p["trail_peak_net"] = net
        research = p.get("exit_policy") == "research"
        if research and p["trail_armed"]:
            # Protection engages only after an executable net peak.  Since
            # observed quotes can jump below the floor, it is a trigger, never
            # a guaranteed minimum fill or a claim of positive final P&L.
            p["net_floor"] = max(0.0, p["trail_peak_net"] - p["trail_pct"] * p["notional"])
        self._update_equity(exit_equity)
        if self.halted:
            reason = "risk_halt"
        elif force:
            reason = "session_end"
        elif move <= -p["stop_pct"]:
            reason = "stop"
        elif move >= p["target_pct"]:
            reason = "target"
        elif research and p["trail_armed"] and net <= p["net_floor"]:
            reason = "profit_protection"
        elif research and ts - p["opened"] >= p["max_hold_seconds"]:
            reason = "hold_timeout"
        elif (not research and p["trail_armed"]
              and p["trail_peak_net"] - net >= p["trail_pct"] * p["notional"]):
            reason = "trailing"
        else:
            self.last_reason = "holding"
            return None
        net = p["open_net"]
        self.balance = exit_equity
        self.equity = exit_equity
        self.fees += exit_fee
        self.realized_net += net
        self.trades += 1
        self.position = None
        self.last_reason = reason
        return {
            "event": "exit",
            "time": ts,
            "symbol": symbol,
            "side": p["side"],
            "entry": entry,
            "exit": exit_price,
            "qty": qty,
            "gross": gross,
            "fee": p["entry_fee"] + exit_fee,
            "exit_fee": exit_fee,
            "net": net,
            "seconds": ts - p["opened"],
            "strategy": p["strategy"],
            "trail_armed": p["trail_armed"],
            "trail_peak_net": p["trail_peak_net"],
            "trail_arm_buffer": p["trail_arm_buffer"],
            "trail_pullback": p["trail_pct"] * p["notional"],
            "best_net": p.get("best_net"),
            "worst_net": p.get("worst_net"),
            "entry_regime": p.get("entry_regime"),
            "balance": self.balance,
            "equity": self.equity,
            "reason": reason,
            **({
                "exit_policy": "research",
                "net_floor": p["net_floor"],
                "max_hold_seconds": p["max_hold_seconds"],
                "stop_pct": p["stop_pct"],
                "target_pct": p["target_pct"],
                "trail_pct": p["trail_pct"],
            } if research else {}),
        }

    def snapshot(self) -> dict[str, Any]:
        """Detached JSON-compatible state; open positions are never discarded."""
        reserved = self.position["notional"] if self.position else 0.0
        return {
            "version": self.VERSION,
            "params": dict(self.params),
            "initial": self.initial,
            "balance": self.balance,
            "equity": self.equity,
            "available": max(0.0, self.balance - reserved),
            "peak_equity": self.peak_equity,
            "drawdown": self.drawdown,
            "fees": self.fees,
            "realized_net": self.realized_net,
            "trades": self.trades,
            "position": copy.deepcopy(self.position),
            "halted": self.halted,
            **({"lifetime_halted": self.lifetime_halted} if self.params.get("career") else {}),
            "last_reason": self.last_reason,
        }

    @classmethod
    def restore(cls, snapshot: dict[str, Any]) -> Portfolio50:
        """Restore local journal state. Invalid state fails closed."""
        if snapshot.get("version") != cls.VERSION:
            raise ValueError("Unsupported portfolio snapshot")
        engine = cls(**snapshot["params"])
        if snapshot.get("initial") != engine.initial:
            raise ValueError("Inconsistent initial capital")
        for key in ("balance", "equity", "peak_equity", "drawdown", "fees", "realized_net"):
            value = snapshot[key]
            if not cls._finite_number(value):
                raise ValueError(f"Invalid snapshot field: {key}")
            setattr(engine, key, value)
        if (
            engine.peak_equity < max(engine.equity, engine.initial)
            or engine.drawdown < 0
            or engine.fees < 0
            or type(snapshot["trades"]) is not int
            or snapshot["trades"] < 0
            or type(snapshot["halted"]) is not bool
            or not isinstance(snapshot["last_reason"], str)
        ):
            raise ValueError("Inconsistent portfolio snapshot")
        engine.trades = snapshot["trades"]
        engine.halted = snapshot["halted"]
        if type(snapshot.get("lifetime_halted", False)) is not bool or (snapshot.get("lifetime_halted") and not engine.params.get("career")):
            raise ValueError("Invalid lifetime halt")
        engine.lifetime_halted = snapshot.get("lifetime_halted", False)
        engine.last_reason = snapshot["last_reason"]
        p = copy.deepcopy(snapshot["position"])
        if p is not None:
            numeric = {
                "entry", "qty", "notional", "entry_fee", "origin", "opened",
                "last_ts", "last_bid", "last_ask", "best_move", "stop_pct",
                "target_pct", "trail_pct", "estimated_stop_loss", "mark_price", "open_net"
            }
            if not isinstance(p, dict) or not numeric <= p.keys() or not all(
                cls._finite_number(p[k]) for k in numeric
            ):
                raise ValueError("Invalid position snapshot")
            if (
                type(p.get("direction")) is not int
                or p["direction"] not in (-1, 1)
                or p.get("side") != ("LONG" if p["direction"] == 1 else "SHORT")
                or not isinstance(p.get("symbol"), str)
                or not p["symbol"]
                or not isinstance(p.get("strategy"), str)
                or min(p[k] for k in ("entry", "qty", "origin", "notional", "mark_price")) <= 0
                or p["opened"] < 0
                or p["last_ts"] < p["opened"]
                or not 0 < p["last_bid"] <= p["last_ask"]
                or p["entry_fee"] < 0
                or p["best_move"] < 0
                or p["estimated_stop_loss"] <= 0
                or p["notional"] > engine.params["max_notional"] + 1e-9
                or not math.isclose(p["notional"], p["entry"] * p["qty"], rel_tol=1e-9)
                or not 0 < p["stop_pct"] <= 0.1
                or not 0 < p["target_pct"] <= 0.5
                or not 0 < p["trail_pct"] <= 0.1
            ):
                raise ValueError("Inconsistent position snapshot")
            # v0.50.0 snapshots lacked trailing state and only stored a
            # mid-price peak; it cannot prove a profitable liquidation was
            # witnessed. Keep the position intact and start disarmed. A new
            # valid executable quote may then arm trailing normally.
            trail_fields = {"trail_armed", "trail_peak_net", "trail_arm_buffer"}
            if not trail_fields.intersection(p):
                p.update(
                    trail_armed=False,
                    trail_peak_net=None,
                    trail_arm_buffer=p["notional"] * cls.TRAIL_ARM_BUFFER_PCT,
                )
            elif not trail_fields <= p.keys():
                raise ValueError("Invalid trailing snapshot")
            if (
                type(p["trail_armed"]) is not bool
                or not cls._finite_number(p["trail_arm_buffer"])
                or not math.isclose(
                    p["trail_arm_buffer"],
                    p["notional"] * cls.TRAIL_ARM_BUFFER_PCT,
                    rel_tol=1e-9,
                    abs_tol=1e-12,
                )
                or (
                    p["trail_armed"]
                    and (
                        not cls._finite_number(p["trail_peak_net"])
                        or p["trail_peak_net"] <= p["trail_arm_buffer"]
                        or p["trail_peak_net"] < p["open_net"]
                    )
                )
                or (not p["trail_armed"] and p["trail_peak_net"] is not None)
            ):
                raise ValueError("Inconsistent trailing snapshot")
            # No optional research keys existed before v0.60; absence is
            # deliberately the unchanged legacy policy.  Once marked as a
            # research position, require every piece of exit-policy state
            # so restoring a damaged journal cannot silently switch policy.
            research_fields = {"exit_policy", "net_floor", "max_hold_seconds"}
            if research_fields.intersection(p):
                if not research_fields <= p.keys() or p.get("exit_policy") != "research":
                    raise ValueError("Invalid research exit policy")
                if (
                    engine.params.get("career")
                    or p["notional"] > cls.RESEARCH_MAX_NOTIONAL + 1e-9
                    or not 0 < p["stop_pct"] <= cls.RESEARCH_MAX_STOP_PCT
                    or not 0 < p["target_pct"] <= cls.RESEARCH_MAX_TARGET_PCT
                    or not 0 < p["trail_pct"] <= cls.RESEARCH_MAX_TRAIL_PCT
                    or not cls._finite_number(p["max_hold_seconds"])
                    or p["max_hold_seconds"] != cls.RESEARCH_MAX_HOLD_SECONDS
                    or not {"best_net", "worst_net"} <= p.keys()
                    or not all(cls._finite_number(p[k]) for k in ("best_net", "worst_net"))
                    or p["last_ts"] - p["opened"] >= p["max_hold_seconds"]
                ):
                    raise ValueError("Invalid research position snapshot")
                if p["trail_armed"]:
                    expected_floor = max(0.0, p["trail_peak_net"] - p["trail_pct"] * p["notional"])
                    if (
                        not cls._finite_number(p["net_floor"])
                        or not math.isclose(p["net_floor"], expected_floor, rel_tol=1e-9, abs_tol=1e-12)
                        or p["open_net"] <= p["net_floor"]
                        or not math.isclose(p["best_net"], p["trail_peak_net"], rel_tol=1e-9, abs_tol=1e-12)
                    ):
                        raise ValueError("Invalid research profit floor")
                elif p["net_floor"] is not None or p["best_net"] > p["trail_arm_buffer"]:
                    raise ValueError("Invalid disarmed research profit floor")
        if p is not None:
            for key in ("best_net", "worst_net"):
                if key not in p:
                    p[key] = p["open_net"]
                elif not cls._finite_number(p[key]):
                    raise ValueError("Invalid net excursion")
            if p["worst_net"] > p["open_net"] or p["best_net"] < p["open_net"]:
                raise ValueError("Inconsistent net excursion")
        engine.position = p
        if p is None and not math.isclose(engine.balance, engine.equity, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("Unbalanced closed account")
        # A restored snapshot cannot bypass account risk halt.
        previous_reason = engine.last_reason
        engine._update_equity(engine.equity)
        engine.last_reason = previous_reason
        return engine
