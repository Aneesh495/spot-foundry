"""Tests for input ordering, clock gaps and causal feature boundaries."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))

from model import prepare
from replay import Bar, DEFAULT_BINARY, call_engine, decode_trace, input_csv
from replay import read_plan, run_rules, synthetic_events


class Replay(unittest.TestCase):
    def setUp(self):
        plan = read_plan()
        self.rules = run_rules(plan, "BTCUSDT", "depth", "normal")
        self.events = list(synthetic_events(2417, "strategy", plan, "normal", "depth"))

    def replay(self, events):
        return call_engine(DEFAULT_BINARY, self.rules, input_csv(events))

    def test_duplicate_has_no_execution_or_valuation_effect(self):
        reference = self.replay(self.events)
        duplicate = self.replay(self.events[:2] + [self.events[1]] + self.events[2:])
        self.assertEqual(duplicate.returncode, 0)
        trace = list(decode_trace(duplicate.stdout))
        self.assertEqual(sum(row[2] == "duplicate" for row in trace), 1)
        self.assertEqual(list(decode_trace(reference.stdout)), [row for row in trace if row[2] != "duplicate"])

    def test_reordered_and_conflicting_inputs_fail(self):
        conflicting = (*self.events[1][:-1], 9999)
        for events in ([self.events[1], self.events[0]], [self.events[1], conflicting]):
            with self.subTest(events=events):
                result = self.replay(events)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"out-of-order", result.stderr)

    def test_fills_touch_only_executable_active_and_contiguous_events(self):
        actions = list(decode_trace(self.replay(self.events).stdout))
        fills = {row[0] for row in actions if row[2] == "fill"}
        self.assertGreater(len(fills), 5)
        disturbed = {row[0] for row in actions if row[2] == "mark" and row[-1] != "observed"}
        self.assertGreater(len(disturbed), 5)
        self.assertTrue(fills.isdisjoint(disturbed))
        self.assertTrue(any(row[-1] == "partial_ioc" for row in actions))

    def test_prefix_features_are_unchanged_by_suffix(self):
        rows = [Bar(e[0], e[1], e[2], e[2], e[2], e[2], e[3], e[-2]) for e in self.events]
        before = prepare(rows[:190])
        after = prepare(rows)
        self.assertGreater(len(before), 10)
        self.assertEqual(before, {clock: after[clock] for clock in before})


if __name__ == "__main__":
    unittest.main()
