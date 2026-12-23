"""Offline provider archive validation with exact fixture checksums."""
import calendar
from datetime import date
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
from ingest import HOUR, load_archive


class ArchiveValidation(unittest.TestCase):
    def archive(self, directory, trades, truncated, prices="1,1,1,1", volume="0"):
        month = date(2024, 1, 1)
        start = calendar.timegm(month.timetuple()) * 1000
        end = start + HOUR * 1000 - (2 if truncated else 1)
        filename = "BTCUSDT-1h-2024-01"
        path = directory / (filename + ".zip")
        with ZipFile(path, "w") as z:
            z.writestr(filename + ".csv",
                       f"{start},{prices},{volume},{end},0,{trades},0,0,0\n")
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        return load_archive(directory, "BTCUSDT", month, pinned=pin, offline=True)

    def test_negative_trade_count_is_rejected_in_truncated_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            for truncated in (False, True):
                with self.subTest(truncated=truncated), self.assertRaisesRegex(ValueError, "activity"):
                    self.archive(Path(tmp), -1, truncated)

    def test_valid_truncated_interval_remains_explicit_missing_bar(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, receipt = self.archive(Path(tmp), 1, True)
            self.assertEqual(rows, [])
            self.assertEqual(receipt["truncated_source_intervals"][0]["trades"], 1)
            self.assertEqual(len(receipt["missing_close_utc_seconds"]), 744)

    def test_truncated_interval_still_validates_price_and_volume_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            for prices, volume in (("1,1,2,1", "0"), ("nan,1,1,1", "0"), ("1,1,1,1", "-1")):
                with self.subTest(prices=prices, volume=volume), self.assertRaises(ValueError):
                    self.archive(Path(tmp), 1, True, prices, volume)
