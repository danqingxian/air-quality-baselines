"""运行 python -m unittest discover -v。无需下载逐站数据。"""
import json
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import baselineCaculator as raw
import weatherRemovalBaselineCaculator as normalized
from dataConvert import city_days, rows, save
from init import selections
from main import GROUPS, summarize_year
from spatialBaseline import ANNUAL, aggregate, load_geography, regions, summarize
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
            "东北地区": 36, "天山北坡城市群": 5,
        })
        self.assertEqual(len({(r["省份"], r["城市"]) for r in data}), 169)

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

    def test_selections(self):
        path = self.root / "config.yaml"
        path.write_text("pollutants: [PM2.5]\nlevels: [cluster]\nweights: [station]\n")
        self.assertEqual(selections(path), (("PM25",), ("cluster",), ("station",)))
        path.write_text("pollutants: [O3]\nlevels: [province]\nweights: []\n")
        with self.assertRaises(ValueError):
            selections(path)

    def test_all_valid_and_weights(self):
        sites, src = self.prepare()
        cities, audit = city_days(2024, "甲", "O3", sites, src, self.root)
        self.assertEqual(audit[3:7], [4, 3, 302, 2])
        self.assertEqual(len(cities["小城"]), 100)
        self.assertNotIn("缺测站", cities)
        series = aggregate(cities.values(), "city")
        self.assertEqual(series[0], (day(0), 3, 2, 37.5, 18.75))
        self.assertEqual(series[-1], (day(100), 2, 1, 115, 107.5))
        stations = aggregate(cities.values(), "station")
        self.assertEqual(stations[0], (day(0), 3, 2, 30, 15))
        self.assertEqual(stations[-1], series[-1])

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

    def test_one_row_per_unit_and_weight(self):
        sites, src = self.prepare()
        cities, _ = city_days(2024, "甲", "O3", sites, src, self.root)
        members = [("甲", "大城"), ("甲", "小城")]
        areas = regions({"甲": sites}, {"东": members})
        annual = {k: [] for k in areas}
        weights = {"city": ("station",), "province": ("station", "city"), "cluster": ("station", "city")}
        with ThreadPoolExecutor(max_workers=1) as pool:
            summarize_year(self.root, areas, annual, 2024, "O3",
                           {("甲", k): v for k, v in cities.items()}, weights, pool)
        self.assertEqual([len(annual[k]) for k in ("city", "province", "cluster")], [3, 2, 2])
        for level in ("province", "cluster"):
            daily = list(rows(self.root / level / "daily" / "2024_O3.csv"))
            self.assertEqual({r["权重"]: float(r["观测浓度"]) for r in daily if r["日期"] == day(0)},
                             {"监测站等权": 30, "城市等权": 37.5})
        row = dict(zip(ANNUAL, annual["province"][0]))
        self.assertIn("甲/缺测站", row["全年未入选城市"])
        self.assertAlmostEqual(row["去气象基线占比_pct"] + row["归一化相对变化_pct"], 100)

    def test_january_first(self):
        # 仅有 10 天，漏掉第一天会导致原始基线无法计算。
        with patch.object(raw, "cumulative_r2", wraps=raw.cumulative_r2) as fitted:
            raw.baseline([6, 1, 2, 3, 4, 5, 7, 8, 9, 10])
            self.assertEqual(fitted.call_args_list[0].args[0], list(range(1, 11)))
        # 首日同样受 3σ 筛查，异常时不能误删第二天。
        with patch.object(raw, "cumulative_r2", wraps=raw.cumulative_r2) as fitted:
            raw.baseline([1000, *range(1, 31)])
            self.assertEqual(fitted.call_args_list[0].args[0], list(range(1, 31)))

    def test_two_regression_ranges_and_trim_rules(self):
        self.assertEqual(len(raw.cumulative_r2(list(range(31)))), 30)
        self.assertEqual(len(normalized.cumulative_r2(list(range(31)))), 29)
        data = [1, 2, 3, 4, 5, 6, 1000, 1001]
        self.assertEqual(len(raw.cumulative_r2(data)), 7)
        self.assertEqual(len(normalized.cumulative_r2(data)), 5)
        self.assertEqual(len(raw.cumulative_r2([*range(11), 1000, 1001])), 10)
        self.assertEqual(raw.peak([1, 0, 0, 1, 0, 0]), 0)

    def test_second_breakpoint_offsets(self):
        scores = [0.97] * 90
        scores[20] = 1
        latter = [0.97] * 60
        latter[16] = 1
        for module, n in [(raw, 39), (normalized, 38)]:
            with patch.object(module, "cumulative_r2", side_effect=[scores, latter]):
                mean, count, label = module.baseline(range(1, 101))
                self.assertEqual((mean, count, label), ((n + 1) / 2, n, "第二（平局）"))

    def test_each_series_uses_its_own_baseline(self):
        # 二次序列能区分两套拟合范围。直线序列可能让两种算法给出相同结果。
        obs = [i * i for i in range(1, 101)]
        norm = [x + 20 for x in obs]
        self.assertNotEqual(raw.baseline(norm), normalized.baseline(norm))
        daily = [(day(i), 1, 1, x, y) for i, (x, y) in enumerate(zip(obs, norm))]
        result = summarize(2024, "O3", "city", "甲", "大城", "station", daily,
                           [("甲", "大城")], [])
        row = dict(zip(ANNUAL, result))
        for label, expected in [("原始", raw.baseline(obs)), ("去气象", normalized.baseline(norm))]:
            self.assertEqual((row[label + "基线"], row[label + "基线日数"], row[label + "拐点"]),
                             expected)

    def test_no_station_is_not_zero(self):
        row = dict(zip(ANNUAL, summarize(2024, "CO", "city", "甲", "小城", "station", [],
                                         [("甲", "小城")], ["甲/小城"])))
        self.assertEqual((row["单位"], row["原始基线"], row["去气象基线"]), ("mg/m³", "", ""))


if __name__ == "__main__":
    unittest.main()
