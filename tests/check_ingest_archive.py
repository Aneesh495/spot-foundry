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
    def archive(self, directory, trades, truncated):
        month = date(2024, 1, 1)
        start = calendar.timegm(month.timetuple()) * 1000
        end = start + HOUR * 1000 - (2 if truncated else 1)
        filename = "BTCUSDT-1h-2024-01"
        path = directory / (filename + ".zip")
        with ZipFile(path, "w") as z:
            z.writestr(filename + ".csv",
                       f"{start},1,1,1,1,0,{end},0,{trades},0,0,0\n")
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
