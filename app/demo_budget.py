"""Pure Demo-only budget calculations; not an order sender."""
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_FLOOR

@dataclass(frozen=True)
class Budget:
    capital: D = D("1000")
    leverage: int = 25
    loss_limit: D = D("500")
    margin_fraction: D = D("0.8")
    entry_fraction: D = D("0.1")
    risk_fraction: D = D("0.01")

    def __post_init__(self):
        if not all(isinstance(x,D) and x.is_finite() for x in (self.capital,self.loss_limit,self.margin_fraction,self.entry_fraction,self.risk_fraction)):
            raise ValueError("Invalid budget")
        if not (0 < self.capital <= 1000 and self.leverage == 25 and 0 < self.loss_limit <= min(self.capital, D(500)) and 0 < self.entry_fraction <= self.margin_fraction <= 1 and 0 < self.risk_fraction <= D(".01")):
            raise ValueError("Unsafe budget")

    def quantity(self, *, pnl, available, used_margin, reserved_margin, reserved_risk, price, stop, step):
        values=(pnl,available,used_margin,reserved_margin,reserved_risk,price,stop,step)
        if not all(isinstance(x,D) and x.is_finite() for x in values):
            raise ValueError("Invalid snapshot")
        if min(available,used_margin,reserved_margin,reserved_risk)<0 or min(price,stop,step)<=0 or price==stop:
            raise ValueError("Invalid snapshot")
        if pnl <= -self.loss_limit:
            return D(0)
        equity=min(self.capital,self.capital+pnl)
        margin=max(D(0),min(available-reserved_margin,equity*self.margin_fraction-used_margin-reserved_margin,equity*self.entry_fraction))
        risk=max(D(0),min(equity*self.risk_fraction,self.loss_limit+min(pnl,D(0))-reserved_risk))
        # Conservative entry/exit fee and slippage allowance; not a loss guarantee.
        unit_risk=abs(price-stop)+(price+stop)*D(".002")
        qty=min(margin*self.leverage/price,risk/unit_risk)
        return (qty/step).to_integral_value(rounding=ROUND_FLOOR)*step
