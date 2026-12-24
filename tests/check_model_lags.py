"""Price features must use the declared hourly lags, not the current close."""
import math
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
from model import prepare, HOUR, WARMUP

class ModelLags(unittest.TestCase):
    def test_exact_hourly_lags(self):
        rows = [SimpleNamespace(clock=(i+1)*HOUR, close=math.exp(i*.0002),
                                volume=1.0) for i in range(WARMUP+2)]
        windows = prepare(rows)
        tail = WARMUP
        _, daily, weekly, spike, _, _, volatility = windows[rows[tail].clock]
        self.assertAlmostEqual(daily, .0002*24*30, places=12)
        self.assertAlmostEqual(weekly, .0002*168*10, places=12)
        self.assertAlmostEqual(spike, 1., places=10)
        self.assertAlmostEqual(volatility, .02, places=10)

    def test_missing_hours_restart_warmup_and_future_prices_do_not_leak(self):
        before = [SimpleNamespace(clock=(i+1)*HOUR, close=math.exp(i*.0002),
                                  volume=1.0) for i in range(WARMUP+1)]
        after = [SimpleNamespace(clock=(WARMUP+3+i)*HOUR, close=math.exp(i*.0003),
                                 volume=1.0) for i in range(WARMUP+1)]
        prior = prepare(before)
        extended = prepare(before + after)
        self.assertEqual(extended[before[-1].clock], prior[before[-1].clock])
        self.assertTrue(all(row.clock not in extended for row in after[:-1]))
        self.assertIn(after[-1].clock, extended)
        self.assertAlmostEqual(extended[after[-1].clock][1], .0003*24*30)
