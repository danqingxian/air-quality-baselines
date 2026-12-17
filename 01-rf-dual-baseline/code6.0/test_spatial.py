"""运行 python -m unittest discover -v。无需下载逐站数据。"""
import json
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from dataConvert import city_days, rows, save
from main import GROUPS, summarize_year
from spatialBaseline import ANNUAL, aggregate, load_geography, regions, summarize
from weatherRemovalBaselineCaculator import cumulative_r2, peak
from weatherRemove import fit


def day(i):
    return (date(2024, 1, 1) + timedelta(days=i)).isoformat()


class SpatialTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_official_members(self):
        data = list(rows(GROUPS))
        self.assertEqual(Counter(r["区域"] for r in data), {
            "京津冀及周边地区": 38, "长三角地区": 31, "汾渭平原": 13,
            "成渝地区": 16, "长江中游城市群": 21, "珠三角地区": 9,
        })
        self.assertEqual(len({(r["省份"], r["城市"]) for r in data}), 128)

    def test_geography(self):
        s, a, g = (self.root / f"{name}.csv" for name in ("sites", "aliases", "groups"))
        save(s, ["省份", "城市", "监测点编码"], [("甲", "原名", "A"), ("乙", "原名", "B")])
        save(a, ["省份", "城市", "地级单元"], [("甲", "原名", "新名")])
        for city in ("新名", "未收录城市"):
            save(g, ["区域", "省份", "城市"], [("东", "甲", city)])
            if city == "新名":
                sites, groups = load_geography(s, a, g)
                self.assertEqual(sites, {"甲": {"A": "新名"}, "乙": {"B": "原名"}})
                self.assertEqual(groups["东"], [("甲", "新名")])
            else:
                with self.assertRaises(ValueError):
                    load_geography(s, a, g)

    def prepare(self):
        src = self.root / "matched.csv"
        sites = {"A": "大城", "B": "大城", "C": "小城", "D": "缺测站"}
        paired, fitted, stats = [], [], []
        for s, n, base in [("A", 101, 10), ("B", 101, 20), ("C", 100, 60), ("D", 99, 100)]:
            for i in range(n):
                row = [s, day(i), "甲", "O3", base+i]
                paired.append(row + [1])
                if n >= 100:
                    fitted.append(row + [base / 2 + i])
            if n >= 100:
                stats.append([s, n, 300])
        columns = ["Station_Code", "Date", "Province", "v1", "O3"]
        save(src, columns + ["Mean_Wind_Speed"], paired)
        save(self.root / "analysis_results.csv", columns + ["human_effect"], fitted)
        save(self.root / "model_statistics.csv", ["Station_Code", "n_obs", "oob_n_trees"], stats)
        return sites, src

    def test_all_valid_and_equal_city_weight(self):
        sites, src = self.prepare()
        cities, audit = city_days(2024, "甲", "O3", sites, src, self.root)
        self.assertEqual(audit[3:7], [4, 3, 302, 2])
        self.assertEqual(len(cities["小城"]), 100)
        self.assertNotIn("缺测站", cities)
        series = aggregate(cities.values())
        self.assertEqual(series[0], (day(0), 3, 2, 37.5, 18.75))
        self.assertEqual(series[-1], (day(100), 2, 1, 115, 107.5))

    def test_unfinished_or_altered_outputs(self):
        sites, src = self.prepare()
        pending = self.root / "training.pending"
        pending.touch()
        with self.assertRaises(ValueError):
            fit(src, self.root, "O3")
        pending.unlink()
        (self.root / "completed.json").write_text(json.dumps(["bad"]))
        with self.assertRaisesRegex(ValueError, "校验失败"):
            city_days(2024, "甲", "O3", sites, src, self.root)

    def test_inconsistent_pair(self):
        sites, src = self.prepare()
        src.write_bytes(src.read_bytes().replace(b",O3,10,1", b",O3,11,1", 1))
        with self.assertRaisesRegex(ValueError, "观测值"):
            city_days(2024, "甲", "O3", sites, src, self.root)

    def test_one_row_per_unit(self):
        sites, src = self.prepare()
        cities, _ = city_days(2024, "甲", "O3", sites, src, self.root)
        members = [("甲", "大城"), ("甲", "小城")]
        areas = regions({"甲": sites}, {"东": members})
        annual = {k: [] for k in areas}
        summarize_year(self.root, areas, annual, 2024, "O3", {("甲", k): v for k, v in cities.items()})
        self.assertEqual([len(annual[k]) for k in ("city", "province", "cluster")], [3, 1, 1])
        row = dict(zip(ANNUAL, annual["province"][0]))
        self.assertIn("甲/缺测站", row["全年未入选城市"])
        self.assertAlmostEqual(row["去气象基线占比_pct"] + row["归一化相对变化_pct"], 100)

    def test_trim_and_peak(self):
        # 只有 5 个达标点时保留末尾，达到 10 个后才执行修尾。
        tail = [100 + i**3 for i in range(31)]
        self.assertEqual(len(cumulative_r2(list(range(1, 7)) + tail)), 35)
        self.assertEqual(len(cumulative_r2(list(range(1, 12)) + tail)), 10)
        self.assertEqual(peak([1, 0, 0, 1, 0, 0]), 3)

    def test_no_station_is_not_zero(self):
        row = dict(zip(ANNUAL, summarize(2024, "CO", "city", "甲", "小城", [],
                                         [("甲", "小城")], ["甲/小城"])))
        self.assertEqual((row["单位"], row["原始基线"], row["去气象基线"]), ("mg/m³", "", ""))


if __name__ == "__main__":
    unittest.main()
