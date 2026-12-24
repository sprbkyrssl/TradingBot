import unittest
from decimal import Decimal as D
from app.demo_budget import Budget

class DemoBudgetTests(unittest.TestCase):
    def size(self, **changes):
        args=dict(pnl=D(0),available=D(1000),used_margin=D(0),reserved_margin=D(0),reserved_risk=D(0),price=D(100),stop=D(99),step=D(".01"))
        return Budget().quantity(**(args | changes))

    def test_positive_size(self):
        self.assertGreater(self.size(),0)

    def test_loss_stop(self):
        self.assertEqual(self.size(pnl=D(-500)),0)

    def test_margin_exhausted(self):
        self.assertEqual(self.size(used_margin=D(800)),0)

    def test_pending_margin(self):
        self.assertEqual(self.size(used_margin=D(790),reserved_margin=D(10)),0)

    def test_risk_exhausted(self):
        self.assertEqual(self.size(pnl=D(-490),reserved_risk=D(10)),0)

    def test_available_exhausted(self):
        self.assertEqual(self.size(available=D(0)),0)

    def test_rounding(self):
        self.assertEqual(self.size()%D(".01"),0)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.size(price=D("NaN"))
        with self.assertRaises(ValueError):
            Budget(leverage=50)
