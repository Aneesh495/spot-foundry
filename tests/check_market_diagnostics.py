"""Regression tests for event closure, published depth and trade reconciliation."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))

from audit import audit_trace
from observed import Book, Message
from replay import OBSERVED_FIELDS, RATE, DEFAULT_BINARY, Bar, call_engine, decode_trace
from replay import input_csv, read_plan, run_rules, synthetic_events
from trade_audit import Bucket, compare


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.plan = read_plan()

    def test_terminal_delisting_cancels_pending_order_and_impairs_residual_inventory(self):
        rules = run_rules(self.plan, "BTCUSDT", "depth", "normal")
        data = list(synthetic_events(2417, "strategy", self.plan, "normal", "depth"))
        sample = data[:5]
        sample[-1] = (*sample[-1][:-1], 0)
        cutoff, sequence = data[5][:2]
        sample.append((cutoff, sequence, 0, 0, RATE, 0, 0, 0, 0, 2, 0))
        payload = input_csv(sample)
        replay = call_engine(DEFAULT_BINARY, rules, payload)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        audit_trace(payload, replay.stdout, rules)
        rows = list(decode_trace(replay.stdout))
        terminal = [row for row in rows if row[0] == cutoff]
        self.assertEqual([row[2] for row in terminal], ["cancel", "mark"])
        self.assertEqual(terminal[-1][-1], "delisted")
        self.assertGreater(terminal[-1][10], 0)
        self.assertEqual(terminal[-1][18], terminal[-1][8])
        reopened = call_engine(DEFAULT_BINARY, rules, input_csv(sample + [data[6]]))
        self.assertIn(b"event after terminal delisting", reopened.stderr)

    def test_side_specific_observed_prices_and_capacity_are_used_at_later_second(self):
        rules = run_rules(self.plan, "BTCUSDT", "observed", "normal")
        rules["participation"] = 50
        start = 1_790_000_000
        quote = (42_000_000_000, 0, RATE, 41_999_990_000, 42_000_010_000,
                 10_000, 500_000)
        deeper = (41_999_920_000, 42_000_080_000, 50_000, 350_000)
        data = [(start + i, start + i - 1, *quote, 1, 2500 if i == 0 else -1, *deeper)
                for i in range(3)]
        encoded = input_csv(data, OBSERVED_FIELDS)
        response = call_engine(DEFAULT_BINARY, rules, encoded)
        self.assertEqual(response.returncode, 0, response.stderr)
        audit_trace(encoded, response.stdout, rules)
        fills = [row for row in decode_trace(response.stdout) if row[2] == "fill"]
        self.assertEqual([(row[0], row[5], row[6]) for row in fills],
                         [(start+1, 2500, quote[4]), (start+1, 1700, deeper[1])])
        self.assertEqual(sum(row[2] == "submit" for row in decode_trace(response.stdout)), 1)

    def test_native_sequence_gap_invalidates_depth_until_fresh_snapshot(self):
        book = Book()
        start = 1735689600
        nanos = start * 1_000_000_000
        levels = (("bid", 100, 10), ("bid", 50, 5), ("ask", 200, 20), ("ask", 300, 30))
        book.apply(Message(nanos, 0, "snapshot", None, 100, levels))
        book.apply(Message(nanos, 0, "update", 99, 100, (("bid", 100, 0),)))
        self.assertEqual(book.sample(start), ((100, 10, 50, 5), (200, 20, 300, 30)))
        book.apply(Message(nanos, 0, "update", 102, 103, levels))
        self.assertIsNone(book.sample(start))
        book.apply(Message(nanos, 0, "update", 104, 108, levels))
        self.assertIsNone(book.sample(start))
        book.apply(Message(nanos, 0, "snapshot", None, 120, levels))
        self.assertEqual(book.counters["sequence_gaps"], 1)
        self.assertEqual(book.counters["updates_without_snapshot"], 1)
        self.assertIsNotNone(book.sample(start))
        self.assertIsNone(book.sample(start + 1))

    def test_trade_prints_do_not_repair_missing_bar_or_hide_mismatch(self):
        day = "2025-01-01"
        end = 1735689600 + 3600
        predicted = Bucket(2000, 2500, 2000, 2400, 500, 4)
        candle = Bar(end, end//3600-1, 20, 25, 20, 24, 500, 4)
        ok = compare(day, [candle], {end: predicted, end+3600: predicted})
        self.assertEqual(ok["matched"], 1)
        self.assertEqual(ok["hours_without_full_bar"][0]["trade_prints"], 4)
        bad = compare(day, [candle._replace(trades=5)], {end: predicted})
        self.assertEqual(bad["matched"], 0)
        self.assertEqual(bad["mismatches"][0]["clock"], end)


if __name__ == "__main__":
    unittest.main()
