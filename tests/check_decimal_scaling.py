"""Archive scaling must not inherit the process's decimal rounding precision."""
from decimal import localcontext
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"research"))
from ingest import scaled

class ExactArchiveScaling(unittest.TestCase):
    def test_exact_and_truncated_scaling_ignore_context_precision(self):
        with localcontext() as c:
            c.prec=3
            self.assertEqual(scaled("123.456789",1_000_000),123456789)
            self.assertEqual(scaled("123.4567899",1_000_000,False),123456789)
            with self.assertRaisesRegex(ValueError,"precision"):
                scaled("123.4567899",1_000_000)

    def test_reject_nonfinite_invalid_precision_and_zero_scale(self):
        for v in ("NaN","sNaN","Infinity","-1","invalid"):
            with self.subTest(v=v),self.assertRaises(ValueError):
                scaled(v,100)
        with self.assertRaises(ValueError):
            scaled("1",0)
