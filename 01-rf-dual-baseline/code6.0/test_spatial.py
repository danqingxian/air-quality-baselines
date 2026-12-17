"""在 code6.0 下运行 python -m unittest -v test_spatial。全部输入均为合成数据。"""
import json
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import spatialBaseline as spatial
from dataConvert import rows, save


def day(i):
    return (date(2024, 1, 1) + timedelta(days=i)).isoformat()


class FileTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)


class GeographyTests(FileTest):
    def setUp(self):
        super().setUp()
        self.stations = self.root / "stations.csv"
        self.aliases = self.root / "aliases.csv"
        self.groups = self.root / "groups.csv"
        save(self.stations, ["省份", "城市", "监测点编码"],
             [("甲", "旧名", "A"), ("甲", "新名", "B"), ("乙", "旧名", "C")])
        save(self.aliases, ["省份", "城市", "地级单元"], [("甲", "旧名", "新名")])
        save(self.groups, ["城市群", "省份", "城市"],
             [("东", "甲", "旧名"), ("东", "甲", "新名"), ("东", "乙", "旧名"), ("西", "甲", "旧名")])

    def test_alias_is_province_specific_and_groups_can_overlap(self):
        sites, groups = spatial.load_geography(self.stations, self.aliases, self.groups)
        self.assertEqual(sites, {"甲": {"A": "新名", "B": "新名"}, "乙": {"C": "旧名"}})
        self.assertEqual(groups, {"东": {("甲", "新名"), ("乙", "旧名")}, "西": {("甲", "新名")}})
        self.assertEqual(len(list(spatial.regions("city", sites, groups))), 2)

    def test_city_split_for_a_single_policy(self):
        header = ["城市群", "省份", "城市", "组内单元", "限定站号"]
        parts = [("局部", "甲", "新名", "北", "A"), ("局部", "甲", "新名", "南", "B")]
        save(self.groups, header, parts + [("全部", "甲", "新名", "", "")])
        sites, groups = spatial.load_geography(self.stations, self.aliases, self.groups)
        self.assertEqual(sites["甲"], {"A": "新名", "B": "新名"})
        self.assertEqual(groups.subset(["局部"]).parts[("甲", "南")], {"B"})
        self.assertEqual(groups.subset(["全部"]).parts, {})
        for bad in [("局部", "甲", "新名", "西", "A"), ("局部", "甲", "新名", "", ""),
                    ("局部", "甲", "新名", "西", "C")]:
            save(self.groups, header, parts + [bad])
            with self.assertRaises(ValueError):
                spatial.load_geography(self.stations, self.aliases, self.groups)

    def test_original_labels_and_cross_file_collision(self):
        sites, _ = spatial.load_geography(self.stations, None)
        self.assertEqual(set(sites["甲"].values()), {"旧名", "新名"})
        with self.assertRaisesRegex(ValueError, "同名分组"):
            spatial.load_geography(self.stations, self.aliases, [self.groups, self.groups])

    def test_duplicate_code_unknown_city_and_ambiguous_alias_are_rejected(self):
        for path, line in [(self.stations, "乙,其他,A"), (self.groups, "东,乙,新名"),
                           (self.aliases, "甲,旧名,其他")]:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(original + (line + "\n").encode())
                with self.assertRaises(ValueError):
                    spatial.load_geography(self.stations, self.aliases, self.groups)
                path.write_bytes(original)


class DailyTests(FileTest):
    def setUp(self):
        super().setUp()
        self.key = (2024, "甲", "O3")
        self.sites = {"A": "大城", "B": "大城", "C": "小城", "D": "短站", "E": "缺测站"}
        self.paths = self.root / "matched", self.root / "weather", self.root / "cache"
        rel = Path("2024/O3/甲")
        self.source = self.paths[0] / rel / "matched_data_with_O3.csv"
        self.folder = self.paths[1] / rel
        self.source.parent.mkdir(parents=True)
        self.folder.mkdir(parents=True)
        self.result = self.folder / "analysis_results.csv"
        self.cache = self.paths[2] / rel.with_suffix(".json.gz")
        paired, fitted, stats = [], [], []
        # A/B/C 各有 101 日，C 比其他站晚一天开始。D 有 100 日，E 缺风速只剩 99 日。
        for code, base in zip(self.sites, (10, 20, 60, 100, 200)):
            n = 100 if code in ("D", "E") else 101
            for i in range(n):
                row = [code, day(i + (code == "C")), "甲", "O3", base + i]
                paired.append(row + ["NA" if code == "E" and i == 0 else 1])
                if code != "E":
                    fitted.append(row + [base / 2 + i])
            if code != "E":
                stats.append([code, n, 300, 0.75])
        columns = ["Station_Code", "Date", "Province", "v1", "O3"]
        save(self.source, columns + ["Mean_Wind_Speed"], paired)
        save(self.result, columns + ["human_effect"], fitted)
        save(self.folder / "model_statistics.csv",
             ["Station_Code", "n_obs", "oob_n_trees", "test_r_squared"], stats)

    def load(self):
        return spatial.city_days(self.key, self.sites, *self.paths)

    def test_all_valid_reinstates_100_days_but_excludes_99(self):
        strict, audit = self.load()
        broad, other = spatial.city_days(self.key, self.sites, *self.paths, station_rule="all_valid")
        self.assertEqual((audit[5], other[5]), (3, 4))
        self.assertNotIn("短站", strict)
        self.assertEqual(len(broad["短站"]), 100)
        self.assertNotIn("缺测站", broad)
        self.assertEqual(self.load(), (strict, audit))
        self.assertEqual(spatial.aggregate(broad.values(), "station")[1][1:3], (4, 3))
        self.assertEqual(spatial.aggregate(broad.values(), "station")[-1][1:3], (1, 1))

    def test_four_variants_and_no_reference_required(self):
        out = self.root / "report"
        with redirect_stdout(StringIO()):
            run = spatial.report([2024], ["O3"], ["province"], spatial.WEIGHTS,
                                 {"甲": self.sites}, {}, *self.paths, out, {},
                                 station_rules=("max_days", "all_valid"), trim_points=(5, 10))
        self.assertEqual(run["RF省年污染物组数"], 1)
        self.assertEqual(run["拟合站年污染物数"], 4)
        self.assertEqual(len(list(rows(out / "province/annual.csv"))), 8)
        self.assertEqual(list(rows(out / "reference_check.csv")), [])
        for sub in ("daily", "daily_all_valid"):
            self.assertEqual(len(list(rows(out / "province" / sub / "2024_O3.csv"))), 204)

    def test_station_filter_and_daily_weights_use_only_available_pairs(self):
        cities, audit = self.load()
        self.assertEqual(audit[3:9], [5, 4, 3, 2, 102, 0.75])
        self.assertEqual(set(cities), {"大城", "小城"})
        self.assertEqual(cities["大城"][day(1)], [2, 32, 17])
        station = spatial.aggregate(cities.values(), "station")
        city = spatial.aggregate(cities.values(), "city")
        self.assertEqual(station[1], (day(1), 3, 2, 92 / 3, 47 / 3))
        self.assertEqual(city[1], (day(1), 3, 2, 38, 19.25))
        for series in (station, city):
            self.assertEqual(series[0], (day(0), 2, 1, 15, 7.5))
            self.assertEqual(series[-1], (day(101), 1, 1, 160, 130))
        with self.assertRaises(ValueError):
            spatial.aggregate(cities.values(), "unknown")

    def test_cache_hit_recovery_and_invalidation(self):
        expected = self.load()
        with patch.object(spatial, "read_stations", side_effect=AssertionError("重复读取")):
            self.assertEqual(self.load(), expected)
        self.cache.write_bytes(b"broken")
        self.assertEqual(self.load(), expected)
        self.sites["C"] = "大城"
        self.assertEqual(self.load()[0]["大城"][day(1)], [3, 92, 47])
        self.result.write_bytes(self.result.read_bytes().replace(b",10,5.0", b",10,9.0", 1))
        self.assertEqual(self.load()[0]["大城"][day(0)], [2, 30, 19])

    def test_cache_cannot_hide_bad_signature_or_mismatched_observation(self):
        self.load()
        mark = self.folder / "completed.json"
        mark.write_text(json.dumps(["stale"]), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.load()
        mark.unlink()
        self.result.write_bytes(self.result.read_bytes().replace(b",10,5.0", b",11,5.0", 1))
        with self.assertRaisesRegex(ValueError, "观测值"):
            self.load()

    def test_report_does_not_duplicate_city_and_keeps_missing_cities_visible(self):
        out = self.root / "report"
        groups = {"东": {("甲", "大城"), ("甲", "小城")}}
        with redirect_stdout(StringIO()):
            spatial.report([2024], ["O3"], spatial.LEVELS, spatial.WEIGHTS,
                           {"甲": self.sites}, groups, *self.paths, out, {})
        self.assertEqual(len(list(rows(out / "city/annual.csv"))), 4)
        province = list(rows(out / "province/annual.csv"))
        self.assertEqual(len(province), 2)
        self.assertEqual(set(province[0]["全年未入选城市"].split("、")), {"甲/短站", "甲/缺测站"})
        cluster = list(rows(out / "cluster/annual.csv"))
        self.assertEqual({r["权重"] for r in cluster}, {"监测站等权", "城市等权"})
        self.assertTrue(all(r["原始基线"] and r["去气象基线"] for r in cluster))


class AnnualTests(unittest.TestCase):
    def test_r2_threshold_count_applies_to_both_curves(self):
        from weatherRemovalBaselineCaculator import cumulative_r2
        values = list(range(1, 7)) + [100 + i ** 3 for i in range(31)]
        self.assertEqual(len(cumulative_r2(values, 5)), 5)
        self.assertEqual(len(cumulative_r2(values, 10)), 35)
        daily = [(day(i), 1, 1, v, 2 * v) for i, v in enumerate(values)]
        args = 2024, "O3", "province", "甲", "甲", "station", daily, [("甲", "城")], []
        a, b = (spatial.summarize(*args, trim_points=m) for m in (5, 10))
        self.assertNotEqual(a[7], b[7])
        self.assertNotEqual(a[8], b[8])
        check = list(spatial.check_reference([a, b], {(2024, "甲", "O3"): 2.0}))
        self.assertEqual(check[0][3:5], ["max_days", 5])
        self.assertEqual(check[0][-4:], [-1.0, 1.0, -50.0, "否"])
        self.assertEqual(check[1][4], 10)

    def summary(self, daily, pol="CO"):
        record = spatial.summarize(2024, pol, "province", "甲", "甲", "city", daily,
                                   [("甲", "大城"), ("甲", "小城")], [])
        self.assertEqual(len(record), len(spatial.ANNUAL))
        return dict(zip(spatial.ANNUAL, record))

    def test_independent_turning_points_with_signed_change(self):
        raw = [(i * i + 20 * i + 3) / 1024 for i in range(90)]
        norm = [(i * i + 1) / 1024 for i in range(90)]
        row = self.summary([(day(i), 3, 2, x, y) for i, (x, y) in enumerate(zip(raw, reversed(norm)))])
        self.assertEqual(row["单位"], "mg/m³")
        self.assertEqual((row["原始基线日数"], row["去气象基线日数"]), (15, 88))
        self.assertAlmostEqual(row["原始基线"], sum(raw[:15]) / 15)
        self.assertAlmostEqual(row["去气象基线"], sum(norm[:88]) / 88)
        ratio = 100 * row["去气象基线"] / row["原始基线"]
        self.assertAlmostEqual(row["去气象基线占比_pct"], ratio)
        self.assertAlmostEqual(row["归一化相对变化_pct"], 100 - ratio)
        self.assertLess(row["归一化相对变化_pct"], 0)

    def test_empty_short_and_constant_series_are_flagged(self):
        for n, reason in [(0, "无入选站"), (29, "不足 30 天"), (40, "浓度恒定")]:
            with self.subTest(days=n):
                row = self.summary([(day(i), 1, 1, i + 1, 10) for i in range(n)], "PM10")
                self.assertEqual(row["单位"], "µg/m³")
                self.assertIn(reason, row["核查提示"])
                self.assertEqual((row["原始基线"], row["去气象基线"]), ("", ""))
                if n:
                    self.assertIn("城市覆盖不全", row["核查提示"])
                    self.assertIn("有缺日", row["核查提示"])


if __name__ == "__main__":
    unittest.main()
