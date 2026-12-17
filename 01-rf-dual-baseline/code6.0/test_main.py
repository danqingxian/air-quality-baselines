"""Command-line tests do not require research inputs, R or a trained model."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dataConvert import POLLUTANTS
from main import choose, ensure_predictions, main


class CommandLineTest(unittest.TestCase):
    def test_pollutants(self):
        self.assertEqual(choose(["pm2.5，O₃", "PM25", "SO₂"], POLLUTANTS, "污染物"),
                         ["O3", "PM25", "SO2"])
        self.assertEqual(choose("全部", POLLUTANTS, "污染物"), list(POLLUTANTS))
        with self.assertRaises(ValueError):
            choose(["PM1"], POLLUTANTS, "污染物")

    def test_province_cannot_cut_cluster(self):
        with patch.object(sys, "argv", ["main.py", "--level", "cluster", "--province", "湖北"]):
            with self.assertRaisesRegex(ValueError, "单省"):
                main()

    def test_missing_and_incomplete(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = {}, [(2025, "湖北", "PM25")], root / "matched", root, False, 1, None
            with self.assertRaisesRegex(ValueError, "--refit"):
                ensure_predictions(*args)
            panel = root / "2025/PM25/湖北"
            panel.mkdir(parents=True)
            (panel / "analysis_results.csv").touch()
            with self.assertRaisesRegex(ValueError, "不完整"):
                ensure_predictions(*args)
            (panel / "model_statistics.csv").touch()
            (panel / "training.pending").touch()
            with self.assertRaisesRegex(ValueError, "完成标记"):
                ensure_predictions(*args)

    def test_legacy_training_never_overwrites_unmarked_results(self):
        from weatherRemove import fit
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input.csv"
            source.touch()
            previous = root / "analysis_results.csv"
            previous.write_bytes(b"archived")
            with self.assertRaisesRegex(ValueError, "已有归档"):
                fit(source, root, "O3")
            self.assertEqual(previous.read_bytes(), b"archived")

    def test_default_and_filtered_scope(self):
        with patch("spatialBaseline.load_geography", return_value=(
                {"甲": {"1": "甲市"}, "乙": {"2": "乙市"}}, {"甲乙": {("甲", "甲市"), ("乙", "乙市")}})), \
                patch("main.ensure_predictions") as ensure, patch("spatialBaseline.report") as report:
            with patch.object(sys, "argv", ["main.py", "--province", "甲", "--year", "2024", "2025",
                                            "--pollutant", "PM2.5", "--weight", "city"]):
                main()
            self.assertEqual(ensure.call_args.args[1], [(2024, "甲", "PM25"), (2025, "甲", "PM25")])
            self.assertEqual(report.call_args.args[2:4], (["city", "province"], ["city"]))
            self.assertEqual(report.call_args.args[-2].parent.name, "runs")
            with patch.object(sys, "argv", ["main.py"]):
                main()
            self.assertEqual(report.call_args.args[-2].name, "dual_baselines")
            self.assertEqual(len(ensure.call_args.args[1]), 6 * 6 * 2)


if __name__ == "__main__":
    unittest.main()
