"""Reject duplicate days rather than silently overwriting portfolio equity."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"research"))
from inference import portfolio_returns
def sample(*rows):
    return {"daily":[(clock, equity, 0, 0) for clock,equity in rows]}
class DayAlignment(unittest.TestCase):
    def test_duplicate_day_fails(self):
        with self.assertRaisesRegex(ValueError,"duplicate"):
            portfolio_returns([sample((1,100),(86400,120)),sample((86400,100))],100)
    def test_positive_initial_required(self):
        for initial in (0,-1,float("inf"),float("nan")):
            with self.subTest(initial=initial),self.assertRaises(ValueError):
                portfolio_returns([sample((86400,100))],initial)
    def test_two_asset_equity(self):
        days,returns=portfolio_returns([sample((86400,110),(172800,121)),sample((86400,90),(172800,99))],100)
        self.assertEqual(days,[0,1])
        self.assertAlmostEqual(returns[0],0)
        self.assertAlmostEqual(returns[1],.1)
