"""Independent trade audit rejects malformed identities and timestamps."""
import calendar
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research"))
from trade_audit import aggregate


class TradeIdentityTests(unittest.TestCase):
    def load(self, root, rows):
        path = Path(root)/"BTCUSDT-trades-2024-01-01.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr(path.stem+".csv", "".join(rows))
        return aggregate(path, "2024-01-01")

    def test_strict_nonnegative_decimal_identity_and_timestamp(self):
        stamp = calendar.timegm(date(2024,1,1).timetuple())*1000
        with tempfile.TemporaryDirectory() as root:
            for tid, clock in (("-1", str(stamp)), ("+1", str(stamp)), (" 1", str(stamp)),
                               ("1", "+"+str(stamp)), ("1", " "+str(stamp))):
                with self.subTest(tid=tid, clock=clock), self.assertRaisesRegex(ValueError, "trade ID or timestamp"):
                    self.load(root, [f"{tid},1,1,1,{clock},True,False\n"])
            buckets, stats = self.load(root, [f"0,1,1,1,{stamp},True,False\n",
                                               f"1,2,1,1,{stamp+1},False,True\n"])
            self.assertEqual(stats["trade_count"], 2)
            self.assertEqual(stats["missing_trade_ids"], 0)
            self.assertEqual(next(iter(buckets.values())).trades, 2)
