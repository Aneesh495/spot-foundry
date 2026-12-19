"""Research commands report operator input errors on one line instead of a traceback."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(script, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "research" / script), *map(str, args)],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
    )


class CliErrorTests(unittest.TestCase):
    def assert_plain_failure(self, result, prefix):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(result.stderr.startswith(prefix), result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)

    def test_demo_existing_output_is_reported_and_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            existing = Path(temp) / "demo"
            existing.mkdir()
            marker = existing / "keep.txt"
            marker.write_text("previous run", encoding="utf-8")
            result = run("demo.py", "--output", existing)
            self.assert_plain_failure(result, "demo: output path already exists")
            self.assertIn("new --output", result.stderr)
            self.assertEqual(marker.read_text(encoding="utf-8"), "previous run")

    def test_negative_controls_missing_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("negative.py", Path(temp) / "missing", "--output", Path(temp) / "out.json")
            self.assert_plain_failure(result, "negative controls failed: bundle directory not found")
            bundle_file = Path(temp) / "file"
            bundle_file.write_text("", encoding="utf-8")
            result = run("negative.py", bundle_file, "--output", Path(temp) / "out.json")
            self.assert_plain_failure(result, "negative controls failed: bundle directory not found")

    def test_package_rejects_unsupported_tag(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("package.py", "v0", Path(temp) / "demo", Path(temp) / "release")
            self.assert_plain_failure(result, "packaging failed: supported release tag")

    def test_observed_missing_parquet(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("observed.py", "--parquet", Path(temp) / "missing.parquet", "--output", Path(temp) / "out")
            self.assert_plain_failure(result, "observed replay failed:")


if __name__ == "__main__":
    unittest.main()


class RemainingResearchCliErrorTests(unittest.TestCase):
    def assert_plain_failure(self, result, prefix):
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(result.stderr.startswith(prefix), result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)

    def test_campaign_missing_market_and_frozen_model(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "missing"
            result = run("campaign.py", "train", "--market", missing, "--output", Path(temp) / "train")
            self.assert_plain_failure(result, "campaign: required file not found:")
            result = run("campaign.py", "holdout", "--frozen", missing / "frozen.json",
                         "--output", Path(temp) / "holdout")
            self.assert_plain_failure(result, "campaign: required file not found:")

    def test_campaign_existing_output_is_reported_and_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            existing = Path(temp) / "train"
            existing.mkdir()
            marker = existing / "keep.txt"
            marker.write_text("previous run", encoding="utf-8")
            result = run("campaign.py", "train", "--output", existing)
            self.assert_plain_failure(result, "campaign: output path already exists:")
            self.assertEqual(marker.read_text(encoding="utf-8"), "previous run")

    def test_review_missing_holdout_and_invalid_comparison(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("review.py", "--holdout", Path(temp) / "missing", "--output", Path(temp) / "review.json")
            self.assert_plain_failure(result, "review: required file not found:")
            result = run("review.py", "--comparison", "bogus", "--output", Path(temp) / "review.json")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)
            self.assertTrue(result.stderr.startswith("review: "), result.stderr)

    def test_trade_audit_missing_market(self):
        with tempfile.TemporaryDirectory() as temp:
            result = run("trade_audit.py", "--market", Path(temp) / "missing", "--output", Path(temp) / "audit.json")
            self.assert_plain_failure(result, "trade audit: required file not found:")

    def test_delisting_existing_output_and_missing_binary(self):
        with tempfile.TemporaryDirectory() as temp:
            existing = Path(temp) / "delisting"
            existing.mkdir()
            result = run("delisting.py", "--output", existing)
            self.assert_plain_failure(result, "delisting replay: output path already exists:")
            result = run("delisting.py", "--output", Path(temp) / "fresh", "--binary", Path(temp) / "missing-binary")
            self.assert_plain_failure(result, "delisting replay: required file not found:")
