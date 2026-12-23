"""Descriptive diagnostics based only on observed closed-trade net excursions."""
import math


def _number(value):
    try:
        return float(value) if type(value) in (int, float) and math.isfinite(value) else None
    except (OverflowError, ValueError):
        return None


def diagnose_exits(events):
    """No counterfactual fills: positive observed peak is not realizable profit."""
    total = covered = became_positive = surrendered = quick_stops = timed = 0
    loss_after_peak = 0.0
    recovered_gross = 0.0
    for event in events:
        if not isinstance(event, dict) or event.get("event") != "exit":
            continue
        total += 1
        net, peak = _number(event.get("net")), _number(event.get("best_net"))
        seconds = _number(event.get("seconds"))
        if event.get("reason") == "stop" and seconds is not None and 0 <= seconds <= 30:
            quick_stops += 1
        if event.get("reason") == "hold_timeout":
            timed += 1
        if net is None or peak is None or peak + 1e-9 < net:
            continue
        covered += 1
        if peak > 0:
            became_positive += 1
            if net < 0:
                surrendered += 1
                loss_after_peak += net
                recovered_gross += peak - net
    return dict(closed_exits=total, excursion_covered=covered, observed_positive_peak=became_positive,
                positive_peak_negative_exit=surrendered,
                loss_after_positive_peak=loss_after_peak,
                observed_peak_to_exit_difference=recovered_gross,
                quick_stops_30s=quick_stops, hold_timeouts=timed,
                notes="Observed net peaks only; no assumed achievable exits or avoided losses.")


def diagnose_hours(events, started):
    """Attribute observed closed trades to elapsed hours, not continuous market coverage.

    A missing bin means no valid recorded exits in that hour, not proven uptime.
    Late recovery exits remain in their actual elapsed-hour bin.
    """
    start = _number(started)
    buckets = {}
    total = invalid = 0
    for event in events:
        if not isinstance(event, dict) or event.get("event") != "exit":
            continue
        total += 1
        t = _number(event.get("observed_at", event.get("time")))
        net = _number(event.get("net"))
        fee = _number(event.get("fee"))
        if start is None or t is None or t < start or net is None or fee is None or fee < 0:
            invalid += 1
            continue
        elapsed = t - start
        if not math.isfinite(elapsed):
            invalid += 1
            continue
        hour = int(elapsed // 3600)
        row = buckets.setdefault(hour, dict(hour=hour+1, trades=0, wins=0, losses=0, net=0.0, fees=0.0))
        row["trades"] += 1
        row["wins"] += int(net > 0)
        row["losses"] += int(net < 0)
        row["net"] += net
        row["fees"] += fee
    return dict(hours=[buckets[k] for k in sorted(buckets)], covered_exits=total-invalid,
                invalid_exits=invalid, closed_exits=total)
