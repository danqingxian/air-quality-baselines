"""重点管控区识别的单元测试。在 code/ 目录下运行：python -m unittest discover -v"""
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from init import DATA, HERE
from zoning import classify, observed, policy
from zoning.__main__ import load_config

PM25 = {"old": 35, "transition": 30, "final": 25, "daily_transition": 60, "daily_final": 50, "percentile": 95}
NO2 = {"old": 40, "transition": 40, "final": 30, "daily_transition": 80, "daily_final": 50, "percentile": 98}
PKG = Path(__file__).resolve().parent


class TestTiers(unittest.TestCase):
    def test_emission_tier_boundaries(self):
        tier = classify.emission_tier
        self.assertEqual(tier(35.01, 0, 0, PM25), "一级")
        self.assertEqual(tier(35, 0, 0, PM25), "二级")      # 等于界线时归入下一档
        self.assertEqual(tier(30, 0, 0, PM25), "三级")
        self.assertEqual(tier(25, 25, 50, PM25), "达标")
        self.assertEqual(tier(25, 25.1, 50, PM25), "关注")
        self.assertEqual(tier(25, 25, 50.1, PM25), "关注")
        self.assertEqual(tier(20, math.nan, 40, PM25), "无法分类")
        self.assertEqual(tier(math.nan, 20, 40, PM25), "无法分类")

    def test_no_second_tier_when_old_equals_transition(self):
        self.assertEqual(classify.emission_tier(41, 0, 0, NO2), "一级")
        self.assertEqual(classify.emission_tier(35, 0, 0, NO2), "三级")

    def test_floor_tier(self):
        self.assertEqual(classify.floor_tier(30.1, PM25), "超过渡值")
        self.assertEqual(classify.floor_tier(30, PM25), "超最终值")
        self.assertEqual(classify.floor_tier(25, PM25), "达标")
        self.assertEqual(classify.floor_tier(math.nan, PM25), "")

    def test_classify_annual(self):
        t = pd.DataFrame({"原始基线": [31, 20, 10], "去气象基线": [40, 28, 20],
                          "观测年均": [42, 29, 21], "百分位值": [90, 60, 40]})
        r = classify.classify_annual(t, PM25)
        self.assertEqual(r["管控类型"].tolist(), ["一级·难达标", "三级·时段型", "达标"])
        self.assertAlmostEqual(r["需降比例_过渡值"][0], 0.25)
        self.assertAlmostEqual(r["需降比例_最终值"][0], 0.375)
        self.assertEqual(r["需降比例_过渡值"][2], 0)
        self.assertEqual(r["观测达过渡值"].tolist(), ["否", "是", "是"])
        self.assertEqual(r["观测达最终值"].tolist(), ["否", "否", "是"])


class TestThreeYear(unittest.TestCase):
    def frames(self):
        keys = {"空间尺度": "城市", "省份": "甲", "权重": "监测站等权"}
        base = pd.DataFrame([
            {**keys, "区域名称": "A", "年份": 2023, "原始基线": "20", "去气象基线": "30", "核查提示": ""},
            {**keys, "区域名称": "A", "年份": 2024, "原始基线": "22", "去气象基线": "32", "核查提示": "基线日数不足10天"},
            {**keys, "区域名称": "A", "年份": 2025, "原始基线": "24", "去气象基线": "34", "核查提示": ""},
            {**keys, "区域名称": "B", "年份": 2023, "原始基线": "20", "去气象基线": "30", "核查提示": ""},
            {**keys, "区域名称": "B", "年份": 2024, "原始基线": "", "去气象基线": "", "核查提示": "无入选站"},
            {**keys, "区域名称": "B", "年份": 2022, "原始基线": "20", "去气象基线": "30", "核查提示": ""},
        ])
        obs = pd.DataFrame([
            {**keys, "区域名称": "A", "年份": y, "年均": v, "百分位值": p, "年度有效性": ok}
            for y, v, p, ok in [(2023, 30, 60, "满足"), (2024, 40, 90, "不足"), (2025, 34, 70, "满足")]])
        return base, obs

    def test_average_and_notes(self):
        t = classify.three_year(*self.frames(), [2023, 2024, 2025], 2).set_index("区域名称")
        self.assertAlmostEqual(t.loc["A", "去气象基线"], 32)
        self.assertEqual(t.loc["A", "观测年数"], 2)          # 年度有效性不足的 2024 年不用
        self.assertAlmostEqual(t.loc["A", "观测年均"], 32)
        self.assertEqual(t.loc["A", "单年最高百分位值"], 70)
        self.assertIn("基线日数不足10天：2024", t.loc["A", "提示"])
        self.assertIn("观测年度有效性不足：2024", t.loc["A", "提示"])
        self.assertTrue(math.isnan(t.loc["B", "去气象基线"]))  # 主时段内只有 1 年
        self.assertIn("基线仅1年", t.loc["B", "提示"])


class TestPercentileAndSynergy(unittest.TestCase):
    def test_percentile_status(self):
        s = classify.percentile_status
        self.assertEqual(s(161, 170, 160), "超标")
        self.assertEqual(s(150, 165, 160), "波动超标")
        self.assertEqual(s(160, 160, 160), "达标")
        self.assertEqual(s(math.nan, 170, 160), "无法分类")

    def test_synergy_zone(self):
        z = classify.synergy_zone
        self.assertEqual(z("二级", "波动超标"), "协同管控区")
        self.assertEqual(z("一级", "达标"), "PM2.5主导区")
        self.assertEqual(z("三级", "超标"), "O3主导区")
        self.assertEqual(z("关注", "达标"), "巩固区")
        self.assertEqual(z("", "达标"), "无法分类")


class TestPolicy(unittest.TestCase):
    def test_conclusion(self):
        c = policy.conclusion
        self.assertEqual(c("重点区域", "二级", "达标")[0], "维持重点")
        self.assertEqual(c("重点区域", "三级", "波动超标")[0], "转向臭氧")
        self.assertEqual(c("重点区域", "关注", "达标")[0], "降为一般管控")
        self.assertEqual(c("指导区域", "一级", "超标"), ("建议纳入重点", "PM2.5一级；O3超标"))
        self.assertEqual(c("未列入", "二级", "波动超标")[0], "维持现状")
        self.assertEqual(c("未列入", "无法分类", "达标")[0], "无法分类")
        # 一侧证据已足够时不等另一侧
        self.assertEqual(c("未列入", "一级", "无法分类")[0], "建议纳入重点")
        self.assertEqual(c("重点区域", "一级", "无法分类")[0], "维持重点")
        self.assertEqual(c("重点区域", "三级", "无法分类")[0], "无法分类")
        self.assertEqual(c("未列入", "二级", "无法分类")[0], "无法分类")

    def test_regions_match_city_groups(self):
        regions = pd.read_csv(PKG / "policy_regions.csv", dtype=str, encoding="utf-8-sig")
        groups = pd.read_csv(HERE / "city_groups.csv", dtype=str, encoding="utf-8-sig")
        shared = regions[regions["区域"].isin(groups["区域"])]
        self.assertEqual(set(map(tuple, shared[["区域", "省份", "城市"]].values)),
                         set(map(tuple, groups[["区域", "省份", "城市"]].values)))
        key = regions.loc[regions["类型"] == "重点区域", "区域"].unique()
        self.assertEqual(set(key), {"京津冀及周边地区", "长三角地区", "汾渭平原"})

    @unittest.skipUnless((DATA / "stations/air_stations.csv").is_file(), "需要 data/stations")
    def test_regions_known_cities(self):
        from spatialBaseline import load_geography
        stations, _ = load_geography(DATA / "stations/air_stations.csv",
                                     HERE / "city_aliases.csv", HERE / "city_groups.csv")
        known = {(p, c) for p, sites in stations.items() for c in sites.values()}
        self.assertEqual(len(policy.load_regions(PKG / "policy_regions.csv", known)), 169)

    def test_regions_match_city_groups(self):
        """政策区域名单与双基线的城市群名单必须一致，8 个区域都要有区域级基线。"""
        cols = ["区域", "省份", "城市"]
        listed = pd.read_csv(PKG / "policy_regions.csv", dtype=str, encoding="utf-8-sig")[cols]
        groups = pd.read_csv(HERE / "city_groups.csv", dtype=str, encoding="utf-8-sig")[cols]
        self.assertEqual(sorted(map(tuple, listed.to_numpy())), sorted(map(tuple, groups.to_numpy())))
        self.assertEqual(listed["区域"].nunique(), 8)


def hourly_csv(day, columns, records):
    """records: {(小时, 产品): [各列取值]}，缺省为空。"""
    lines = ["date,hour,type," + ",".join(columns)]
    for (hour, kind), values in sorted(records.items()):
        cells = ["" if v is None else str(v) for v in values]
        lines.append(f"{day:%Y%m%d},{hour},{kind}," + ",".join(cells))
    return ("\n".join(lines) + "\n").encode("utf-8")


class TestValidity(unittest.TestCase):
    def test_hour_and_window_rules(self):
        day = pd.Timestamp("2025-01-01")
        codes = ["A", "B", "C", "D"]
        columns = ["A", "B", "C", "D", "B"]        # 重复的 B 列取第一列
        records = {}
        for h in range(24):
            records[(h, "PM2.5")] = [
                10 if h < 20 else None,            # A：20 小时，有效
                10 if h < 19 else None,            # B：19 小时，无效
                150_000 if h == 0 else (10 if h < 20 else None),  # C：剔除 1 个爆表小时后仅 19 小时
                None, 99]
        for h in range(8, 24):
            records[(h, "O3_8h")] = [
                100 if h < 22 else None,           # A：14 个窗口，有效
                170 if h == 8 else (100 if h < 21 else None),     # B：13 个窗口但最大值超 160，有效
                100 if h < 21 else None,           # C：13 个窗口且未超 160，无效
                None, None]
        blob = hourly_csv(day, columns, records)
        valid = observed.day_validity(blob, day, codes, ["PM25", "O3"], 160)
        self.assertEqual(valid["PM25"].tolist(), [True, False, False, False])
        self.assertEqual(valid["O3"].tolist(), [True, True, False, False])

    def test_annual_stats(self):
        days = pd.date_range("2025-01-01", "2025-12-31")
        series = np.arange(len(days), dtype=float)
        sites = np.ones(len(days), int)
        months = days.month.to_numpy()
        mean, pct, value, count, low, ok, _, _ = observed.annual_stats(series, sites, months, 95)
        self.assertEqual((count, ok), (365, "满足"))
        k = 1 + (365 - 1) * 0.95                      # HJ 663 百分位公式
        s = int(k)
        self.assertAlmostEqual(value, series[s - 1] + (series[s] - series[s - 1]) * (k - s))
        thin = series.copy()
        thin[(months == 2) & (days.day <= 4)] = np.nan  # 二月只剩 24 天
        self.assertEqual(observed.annual_stats(thin, sites, months, 95)[5], "不足")

    def test_unit_rows_weights(self):
        values = np.array([[10.0], [20.0], [40.0], [np.nan]])
        codes = ["s1", "s2", "s3", "s4"]
        stations = {"甲": {"s1": "A", "s2": "A", "s3": "B", "s4": "B"}}
        groups = {"群": [("甲", "A"), ("甲", "B")]}
        rows_of, cities = observed.city_daily(values, codes, stations)
        rows = observed.unit_rows(2025, "PM25", values, rows_of, cities, groups, np.array([1]), 95)
        got = {(r[3], r[5], r[6]): r[7] for r in rows}
        self.assertEqual(got[("城市", "A", "监测站等权")], 15)
        self.assertEqual(got[("城市", "B", "监测站等权")], 40)
        self.assertAlmostEqual(got[("省级", "甲", "监测站等权")], 70 / 3)
        self.assertEqual(got[("省级", "甲", "城市等权")], 27.5)
        self.assertEqual(got[("区域", "群", "城市等权")], 27.5)

    def test_monthly_and_compound_rows(self):
        nan = np.nan
        months = np.array([1, 1, 1, 2])
        pm = {("甲", "A"): (np.array([70.0, 55.0, nan, 80.0]), None)}
        o3 = {("甲", "A"): (np.array([170.0, 170.0, 200.0, 100.0]), None)}
        rows = observed.monthly_rows(2025, "PM25", pm, months, (60, 50))
        jan = rows[0]
        self.assertEqual(jan[:5], [2025, 1, "甲", "A", "PM25"])
        self.assertEqual(jan[5:], [2, 62.5, 1, 2])                # 2 个有效日，1 天超 60，2 天超 50
        self.assertEqual(rows[1][5:], [1, 80.0, 1, 1])
        self.assertEqual(rows[2][5], 0)                         # 3 月没有数据
        both = observed.compound_rows(2025, pm, o3, months, (60, 50), 160)
        self.assertEqual(both[0][4:6], ["PM25+O3", 2])            # 1 月 PM2.5 与 O3 都有效的 2 天
        self.assertTrue(np.isnan(both[0][6]))
        self.assertEqual(both[0][7:], [1, 2])                   # 同日超标：过渡值 1 天，最终值 2 天
        self.assertEqual(both[1][7:], [0, 0])                   # 2 月 O3 未超标


class TestRegional(unittest.TestCase):
    def test_peak_window(self):
        from zoning import regional
        winter = [30, 20, 5, 1, 0, 0, 0, 0, 0, 4, 10, 30]       # 12—2 月占 80/100
        self.assertEqual(regional.peak_window(winter)[:2], (12, 2))
        self.assertEqual(regional.window_label(regional.peak_window(winter)), "12—2月")
        summer = [0, 0, 0, 5, 20, 30, 30, 10, 5, 0, 0, 0]
        self.assertEqual(regional.peak_window(summer)[:2], (5, 7))
        self.assertIsNone(regional.peak_window([0] * 12))
        self.assertEqual(regional.window_label(None), "无超标")

    def test_region_monthly_pools_city_days(self):
        from zoning import regional
        monthly = pd.DataFrame({"年份": [2024, 2024, 2025, 2020], "月": [1, 1, 1, 1],
                                "省份": ["甲", "甲", "甲", "甲"], "城市": ["A", "B", "A", "A"],
                                "污染物": ["PM25"] * 4, "有效天数": [30, 10, 30, 31],
                                "月均": [80.0, 40.0, 60.0, 99.0],
                                "超标天数_过渡值": [15, 0, 5, 31], "超标天数_最终值": [20, 1, 10, 31]})
        groups = pd.DataFrame({"分组": ["区", "区"], "省份": ["甲", "甲"], "城市": ["A", "B"]})
        t = regional.region_monthly(monthly, groups, [2024, 2025]).iloc[0]
        self.assertEqual((t["有效城市日"], t["超标城市日"]), (70, 20))   # 2020 年不在主时段
        self.assertAlmostEqual(t["超标率_pct"], 100 * 20 / 70)
        self.assertAlmostEqual(t["月均"], (70 + 40) / 2)                # 先按城市平均各年，再城市等权

    def test_groups_and_2026_list(self):
        from zoning import regional
        cities = pd.DataFrame({"省份": ["甲", "甲", "乙", "丙"], "城市": ["A", "B", "C", "D"]})
        r23 = pd.DataFrame({"区域": ["东", "北"], "类型": ["重点区域", "指导区域"],
                            "省份": ["甲", "乙"], "城市": ["A", "C"]})
        r26 = pd.DataFrame({"区域": ["东", "南"], "类型": ["重点区域", "先行区"],
                            "省份": ["甲", "丙"], "城市": ["A", "D"]})
        groups, info = regional.build_groups(cities, r23, r26)
        self.assertEqual(info["分组"].tolist(), ["东", "南", "北", "其他城市", "全国"])
        self.assertEqual(info.set_index("分组").loc["北", "十五五类型"], "未单列")
        other = groups[groups["分组"] == "其他城市"]
        self.assertEqual(sorted(other["城市"]), ["B", "D"])
        self.assertEqual(len(groups[groups["分组"] == "全国"]), 4)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.csv"
            r26.assign(城市=["B", "D"]).to_csv(path, index=False, encoding="utf-8-sig")
            known = set(zip(cities["省份"], cities["城市"]))
            with self.assertRaises(ValueError):                    # 同名区域名单不一致
                regional.load_2026(path, r23, known)

    def test_regions_2026_file(self):
        from zoning import regional
        r23 = pd.read_csv(PKG / "policy_regions.csv", dtype=str, encoding="utf-8-sig")
        known = set(zip(r23["省份"], r23["城市"])) | {
            ("福建", c) for c in ("福州", "厦门", "莆田", "三明", "泉州", "漳州", "南平", "龙岩", "宁德")} | {
            ("浙江", "温州"), ("浙江", "衢州"), ("浙江", "丽水"), ("广东", "汕头"), ("广东", "梅州"),
            ("广东", "潮州"), ("广东", "揭阳"), ("江西", "上饶"), ("江西", "鹰潭"), ("江西", "抚州"),
            ("江西", "赣州"), ("海南", "海口"), ("海南", "三亚")}
        t = regional.load_2026(PKG / "regions_2026.csv", r23, known)
        self.assertEqual(t.groupby("区域").size().to_dict()["海峡西岸"], 20)
        self.assertEqual(set(t["类型"]), {"重点区域", "对标重点区域", "先行区"})


class TestRobustness(unittest.TestCase):
    def test_shifted_only_moves_pm25_annual_lines(self):
        from zoning import robustness
        cfg = load_config()
        up = robustness.shifted(cfg, 1)
        self.assertEqual([up["annual"]["PM25"][k] for k in ("old", "transition", "final")], [36, 31, 26])
        self.assertEqual(up["annual"]["PM25"]["daily_final"], 50)
        self.assertEqual(cfg["annual"]["PM25"]["final"], 25)      # 原配置不被改动

    def test_agreement(self):
        from zoning import robustness
        idx = pd.MultiIndex.from_tuples([("甲", c) for c in "ABCD"], names=["省份", "城市"])
        main = pd.DataFrame({"PM25排放档": ["一级", "二级", "关注", "无法分类"]}, index=idx)
        other = pd.DataFrame({"PM25排放档": ["一级", "三级", "达标", "一级"]}, index=idx)
        same, near = robustness.agreement(main, other, "PM25排放档", ordinal=True)
        self.assertAlmostEqual(same, 1 / 3)
        self.assertAlmostEqual(near, 1.0)

    def test_normalized_mean_keeps_missing_years(self):
        from zoning import robustness
        base = pd.DataFrame([
            {"年份": 2024, "污染物": "PM25", "空间尺度": "城市", "省份": "甲", "区域名称": "A", "权重": "监测站等权", "去气象基线": "30"},
            {"年份": 2025, "污染物": "PM25", "空间尺度": "城市", "省份": "甲", "区域名称": "A", "权重": "监测站等权", "去气象基线": ""}])
        daily = pd.DataFrame([
            {"年份": y, "污染物": "PM25", "省份": "甲", "区域名称": "A", "权重": "监测站等权", "去气象浓度": v}
            for y, v in [(2024, 32), (2024, 34), (2025, 40)]])
        out = robustness.with_normalized_mean(base, daily)
        self.assertEqual(out["去气象基线"].tolist(), [33, ""])


class TestFigures(unittest.TestCase):
    def test_station_table(self):
        import tempfile
        from zoning import figures
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.csv"
            path.write_text("监测点编码,经度,纬度\n0002A,102,32\n0001A,100,30\n0003A,110,40\n", encoding="utf-8-sig")
            t = figures.station_table({"甲": {"0002A": "A", "0001A": "A"}, "乙": {"0003A": "B"}}, path)
            self.assertEqual(t.columns.tolist(), ["监测点编码", "省份", "城市", "经度", "纬度"])
            self.assertEqual(t["监测点编码"].tolist(), ["0001A", "0002A", "0003A"])
            self.assertEqual(t.loc[2, ["省份", "城市", "经度", "纬度"]].tolist(), ["乙", "B", 110, 40])
            path.write_text("监测点编码,经度,纬度\n0001A,,30\n", encoding="utf-8-sig")
            with self.assertRaises(ValueError):
                figures.station_table({"甲": {"0001A": "A"}}, path)

    def test_met_station_count(self):
        import tempfile
        from zoning import figures
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            path.write_text("区站号,起始年,结束年\n50136,2020,2022\n50136,2023,2025\n50137,2020,2025\n",
                            encoding="utf-8-sig")
            self.assertEqual(figures.met_station_count(path), 2)

    def test_missing_basemap(self):
        import tempfile
        from zoning import figures
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                figures.basemap_path(tmp)

    def test_draw_with_published_tables(self):
        """用已发布的结果表实际画一遍（约 20 秒）。没有 R、底图或结果时跳过。"""
        import shutil
        import tempfile
        from init import RESULT
        from spatialBaseline import load_geography
        from zoning import figures
        from zoning.__main__ import PKG
        tables = sorted(RESULT.glob("final/*/control_zones/policy_cities.csv"))
        if not (shutil.which("Rscript") and (DATA / figures.BASEMAP).is_file() and len(tables) == 1):
            self.skipTest("缺 R、底图或已发布的结果")
        cfg = load_config()
        stations, _ = load_geography(DATA / "stations/air_stations.csv",
                                     HERE / "city_aliases.csv", HERE / "city_groups.csv")
        with tempfile.TemporaryDirectory() as tmp:
            counts = {"air_stations": 1587, "met_stations": 316, "models": 47220, "cities": 337, "years": "2020—2025"}
            out = figures.draw(tables[0].parent, stations, DATA / "stations/air_stations.csv", DATA,
                               PKG / "policy_regions.csv", cfg["annual"]["PM25"], cfg["years"], counts,
                               Path(tmp) / "figs", Path(tmp) / "work")
            self.assertEqual(sorted(out), sorted(figures.FILES))
            self.assertTrue(all(p.stat().st_size > 10000 for p in out.values()))


class TestPerformance(unittest.TestCase):
    def make_run(self, tmp, expected):
        import json
        run = Path(tmp)
        rows = {(2023, "PM25", "甲"): [("1A", 300, 0.6, 10, 0.5), ("2A", 200, -0.1, 12, 0.2)],
                (2024, "PM25", "甲"): [("1A", 320, 0.8, 8, 0.7)],
                (2023, "O3", "乙"): [("3A", 360, 0.7, 20, 0.7)]}
        for (year, pol, prov), models in rows.items():
            folder = run / "WeatherRemove_Data" / str(year) / pol / prov
            folder.mkdir(parents=True)
            frame = pd.DataFrame(models, columns=["Station_Code", "n_obs", "test_r_squared", "test_rmse",
                                                  "oob_r_squared"])
            frame["n_train"] = 1      # 多余的列不读
            frame.to_csv(folder / "model_statistics.csv", index=False)
        (run / "dual_baselines").mkdir()
        (run / "dual_baselines/run.json").write_text(json.dumps({"拟合站年污染物数": expected}), encoding="utf-8")
        return run

    def test_summary(self):
        import tempfile
        from zoning import performance
        with tempfile.TemporaryDirectory() as tmp:
            out, n = performance.rf_performance(self.make_run(tmp, 4), ["PM25", "PM10", "O3"])
        self.assertEqual(n, 4)
        self.assertEqual(out["污染物"].tolist(), ["PM25", "PM25", "PM25", "O3", "O3", "全部"])
        pm = out.iloc[0]
        self.assertEqual((pm["年份"], pm["模型数"]), ("2023—2024", 3))
        self.assertAlmostEqual(pm["测试集R2_中位数"], 0.6)
        self.assertAlmostEqual(pm["测试集R2为负_pct"], 100 / 3)
        self.assertEqual(out.iloc[1][["年份", "模型数"]].tolist(), ["2023", 2])
        self.assertEqual(out.iloc[-1]["模型数"], 4)
        self.assertTrue(pd.isna(out.iloc[-1]["测试集RMSE_中位数"]))

    def test_count_must_match_run(self):
        import tempfile
        from zoning import performance
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                performance.rf_performance(self.make_run(tmp, 5), ["PM25", "O3"])


class TestConfig(unittest.TestCase):
    def test_config_loads(self):
        cfg = load_config()
        self.assertEqual(cfg["annual"]["PM25"]["final"], 25)
        self.assertEqual(cfg["percentile"]["O3"]["limit"], 160)


if __name__ == "__main__":
    unittest.main()
