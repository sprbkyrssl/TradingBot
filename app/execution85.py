"""Fixed, replay-only execution scenarios; never exchange orders.

Stress is an alternative full decision simulation, not an estimate of actual
exchange delay. Orders are still hypothetical top-of-book fills.
"""
from dataclasses import dataclass
from .portfolio50 import Portfolio50


@dataclass(frozen=True)
class Scenario:
    name: str
    fee_rate: float
    slippage: float
    entry_delay: float
    liquidity_multiple: float


SCENARIOS = {
    "standard": Scenario("standard", .0005, .0002, 0., 1.),
    "stress": Scenario("stress", .001, .0004, 7., 2.),
}


def scenario(name):
    if not isinstance(name, str) or name not in SCENARIOS:
        raise ValueError("invalid_execution_scenario")
    return SCENARIOS[name]


def replay_portfolio(name):
    s = scenario(name)
    return Portfolio50(fee_rate=s.fee_rate, slippage=s.slippage)
