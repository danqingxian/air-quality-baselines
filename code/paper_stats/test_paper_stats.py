"""paper_stats 的单元测试，随 python -m unittest discover 一起运行，不需要研究数据。"""
import unittest

import numpy as np
import pandas as pd

from paper_stats import stats


class JudgeTest(unittest.TestCase):
    def test_three_classes(self):
        self.assertEqual(stats.judge(24, 18, 25), "已达标")
        self.assertEqual(stats.judge(30, 20, 25), "有下降潜力")
        self.assertEqual(stats.judge(30, 26, 25), "有压力")
        self.assertEqual(stats.judge(25, 20, 25), "已达标")      # 等于限值算达标
        self.assertEqual(stats.judge(np.nan, 20, 25), "无法判断")

    def test_attained_wins_over_high_baseline(self):
        # 观测已达标时，即使基线高于限值也算已达标，另行计数
        self.assertEqual(stats.judge(24, 26, 25), "已达标")

    def test_standard_classes_counts(self):
        city = pd.DataFrame({"污染物": "PM25", "原始基线": [10, 20, 30, 20],
                             "去气象基线": [12, 28, 35, 22], "年均值": [20, 30, 40, np.nan]})
        standards = pd.DataFrame([{"污染物": "PM25", "标准": "GB", "级别": "最终值", "指标": "年均值", "限值": 25}])
        out = stats.standard_classes(city, standards).set_index("基线")
        self.assertEqual(out.loc["原始基线", "可判断城市数"], 3)
        self.assertEqual(out.loc["原始基线", "已达标_城市数"], 1)
        self.assertEqual(out.loc["原始基线", "有下降潜力_城市数"], 1)
        self.assertEqual(out.loc["原始基线", "有压力_城市数"], 1)
        self.assertEqual(out.loc["去气象基线", "有压力_城市数"], 2)


class O3MetricTest(unittest.TestCase):
    def test_peak_season_picks_highest_six_months(self):
        values = [60, 70, 80, 90, 120, 130, 125, 110, 100, 80, 70, 60]
        monthly = pd.DataFrame({"年份": 2024, "省份": "甲", "城市": "乙", "月": range(1, 13),
                                "月均": values, "有效天数": 30})
        row = stats.o3_peak_season(monthly).iloc[0]
        self.assertEqual(row["峰值季起始月"], 4)                  # 4—9 月
        self.assertAlmostEqual(row["峰值季均值"], np.mean(values[3:9]))

    def test_peak_season_needs_all_months(self):
        monthly = pd.DataFrame({"年份": 2024, "省份": "甲", "城市": "乙", "月": range(1, 12),
                                "月均": 80.0, "有效天数": 30})
        self.assertTrue(np.isnan(stats.o3_peak_season(monthly).iloc[0]["峰值季均值"]))

    def test_daily_metrics(self):
        values = np.arange(1, 366, dtype=float)
        daily = pd.DataFrame({"年份": 2023, "省份": "甲", "城市": "乙", "观测浓度": values})
        row = stats.o3_daily_metrics(daily).iloc[0]
        self.assertEqual(row["第4高值"], 362)
        self.assertEqual(row["第19高值"], 347)
        self.assertEqual(row["超过120天数"], 245)
        self.assertAlmostEqual(row["第99百分位数"], np.percentile(values, 99))


class BaselineTest(unittest.TestCase):
    def test_theil_sen(self):
        self.assertAlmostEqual(stats.theil_sen(range(2020, 2026), [10, 9, 8, 7, 6, 5]), -1.0)
        self.assertAlmostEqual(stats.theil_sen(range(2020, 2026), [10, 9, 30, 7, 6, 5]), -1.0)  # 抗离群值
        self.assertTrue(np.isnan(stats.theil_sen(range(2020, 2023), [1, 2, 3])))

    def test_relative_difference(self):
        t = stats.add_relative(pd.DataFrame({"原始基线": [20.0], "去气象基线": [28.0]}))
        self.assertAlmostEqual(t["基线差"].iloc[0], 8.0)
        self.assertAlmostEqual(t["相对差_pct"].iloc[0], 40.0)

    def test_deweather_city_year(self):
        daily = pd.DataFrame({"污染物": "PM25", "年份": 2024, "省份": "甲", "城市": "乙",
                              "日期": pd.date_range("2024-01-01", periods=4).astype(str),
                              "观测浓度": [10.0, 30.0, 10.0, 30.0], "去气象浓度": [20.0, 20.0, 20.0, 20.0]})
        row = stats.deweather_city_year(daily).iloc[0]
        self.assertAlmostEqual(row["均值相对差_pct"], 0.0)
        self.assertAlmostEqual(row["标准差降幅_pct"], 100.0)
        self.assertAlmostEqual(row["气象分量方差占比_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
