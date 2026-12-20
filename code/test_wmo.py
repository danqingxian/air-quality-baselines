"""合成数据测试。无需逐小时档案、R 或网络。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from dataMatching import prepare_wmo_year
from init import year_sources
from quality import check_pm_day
from wmoMatching import (FIELDS, assign_stations, distances, paired_observations,
                         unique_days, weather_year)


class WeatherMatchingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.codes = list("ABCDEF")
        self.air = pd.DataFrame({
            "监测点编码": self.codes, "监测点名称": self.codes, "城市": "长沙",
            "省份": "湖南", "经度": 113.0, "纬度": 28.0})
        self.dates = pd.date_range("2024-01-01", periods=110)
        self.files = {n: self.root / f"{n}.csv" for n in [*FIELDS, "stations", "locations", "O3"]}
        self.files["hourly"] = self.root / "unused.zip"
        self.air.to_csv(self.files["stations"], index=False)
        self.ref = pd.DataFrame({
            "区站号": ["51001", "51002", "51003", "51004"],
            "气象纬度": [28., 30., 28., 30.], "气象经度": [113.] * 4,
            "起始年": 2024, "结束年": 2025})
        self.ref["WIGOS"] = "0-20000-0-" + self.ref.区站号
        self.ref.to_csv(self.files["locations"], index=False)
        for name, fields in FIELDS.items():
            tab = pd.DataFrame({
                "区站号": "51002", "省份": "湖南", "站名": "乙",
                "年": 2024, "月": self.dates.month, "日": self.dates.day})
            for field in fields:
                tab[field] = np.arange(len(tab)) + 10 if name == "TEM" else 10
            tab.to_csv(self.files[name], index=False)
        self.daily = pd.DataFrame(np.nan, index=self.codes, columns=self.dates.strftime("%Y-%m-%d"))
        for s, n in zip(self.codes, [0, 1, 99, 100, 101, 110]):
            self.daily.loc[s, self.daily.columns[:n]] = 20.0
        self.daily.to_csv(self.files["O3"])

    def test_matching_filters_before_distance_and_keeps_over_100km(self):
        sites = pd.DataFrame({"区站号": ["51004", "51003", "51002", "51001"],
                              "省份": ["湖南", "湖北", "湖南", "湖南"],
                              "气象齐全日数": [365, 365, 100, 99]})
        links = assign_stations(self.air, sites, self.ref)
        self.assertEqual(set(links.区站号), {"51002"})
        self.assertTrue((links.距离_km > 100).all())
        self.assertTrue(links.距离复核.ne("").all())
        self.assertAlmostEqual(distances(60, 120, 60, 121), 55.597, places=2)
        with self.assertRaisesRegex(ValueError, "同省"):
            assign_stations(self.air, sites.iloc[[1, 3]], self.ref)
        with self.assertRaisesRegex(ValueError, "WMO"):
            assign_stations(self.air, sites, self.ref.iloc[:1])

    def test_daily_duplicates(self):
        frame = pd.DataFrame({"区站号": ["51002"] * 2, "Date": ["2024-01-01"] * 2, "v": [9, 9]})
        self.assertEqual(len(unique_days(frame, ["v"])), 1)
        frame.loc[1, "v"] = 12
        with self.assertRaisesRegex(ValueError, "冲突"):
            unique_days(frame, ["v"])

    def test_meteorology_isolated_day_only_and_before_gate(self):
        path = self.files["TEM"]
        tab = pd.read_csv(path)
        field = next(iter(FIELDS["TEM"]))
        tab.loc[[0, 2, 5, 6, 109], field] = 32766
        tab.to_csv(path, index=False)
        path = self.files["WIN"]
        tab = pd.read_csv(path)
        tab.loc[8, "最大风速的风向（16方位）"] = 32766
        tab.to_csv(path, index=False)
        sites, days = weather_year(2024, self.files)
        self.assertEqual(sites.气象齐全日数.iloc[0], 104)
        self.assertEqual(sites.气象短缺补回日数.iloc[0], 1)
        self.assertAlmostEqual(days.loc[days.WeatherFilled, "Mean_Temperature"].item(), 1.2)
        for index in [0, 5, 6, 8, 109]:
            self.assertNotIn(self.dates[index], set(days.Date))

    def test_real_days_and_no_pollutant_fill(self):
        # E 站只有内部缺日；B、C 不合格，即使两侧站和气象数据都有值。
        self.daily.loc["E", self.daily.columns[10]] = np.nan
        self.daily.to_csv(self.files["O3"])
        prepare_wmo_year(2024, self.files["stations"], self.files, ["O3"], self.root)
        summary = pd.read_csv(self.root / "station_audit/2024/O3.csv").set_index("监测点编码")
        self.assertEqual(summary.质控后实测日数.to_dict(), dict(zip(self.codes, [0, 1, 99, 100, 100, 110])))
        self.assertEqual(summary.loc["A", "筛选结果"], "全年无有效数据")
        path = self.root / "Matched_Data/2024/O3/湖南/matched_data_with_O3.csv"
        pairs = pd.read_csv(path)
        self.assertEqual(pairs.groupby("Station_Code").size().to_dict(), {"D": 100, "E": 100, "F": 110})
        self.assertTrue(pairs.Observed.all())
        self.assertNotIn("2024-01-11", set(pairs.loc[pairs.Station_Code.eq("E"), "Date"]))
        self.assertEqual(pairs.loc[pairs.Station_Code.eq("D"), "Date"].max(), self.daily.columns[99])
        self.assertFalse(pairs.duplicated(["Station_Code", "Date"]).any())

    def test_second_gate_requires_100_actual_pairs(self):
        # 气象站整体合格，但 D 与气象共同有效日仅有 99 天。
        path = self.files["WIN"]
        wind = pd.read_csv(path)
        wind.loc[8, "最大风速的风向（16方位）"] = 32766
        wind.to_csv(path, index=False)
        prepare_wmo_year(2024, self.files["stations"], self.files, ["O3"], self.root, True)
        self.assertFalse((self.root / "Matched_Data").exists())
        d = pd.read_csv(self.root / "station_audit/2024/O3.csv").set_index("监测点编码").loc["D"]
        self.assertEqual((d.质控后实测日数, d.配对日数, d.筛选结果), (100, 99, "气象配对不足100天"))

    def test_hourly_qc_precedes_screen(self):
        raw = (b"date,hour,type,D,E,F\n20240101,0,PM2.5,200000,200000,12000\n"
               b"20240101,1,PM2.5,,200,150\n20240101,2,PM2.5,,220,180\n"
               b"20240101,3,PM10,100000,8,7\n20240101,4,PM10,50,10,11")
        changes, events = check_pm_day(raw, self.dates[0], set(self.codes), ["PM25", "PM10"])
        self.assertEqual(len(events), 4)
        self.assertEqual(changes["PM10"]["D", self.dates[0]], 50)
        self.assertEqual(changes["PM25"]["E", self.dates[0]], 210)
        self.assertNotIn(("F", self.dates[0]), changes["PM25"])
        sites, weather = weather_year(2024, self.files)
        links = assign_stations(self.air, sites, self.ref)
        paired, audit = paired_observations(links, weather, self.files["O3"], "PM25", 2024,
                                            changes["PM25"])
        self.assertEqual(audit.set_index("监测点编码").at["D", "质控后实测日数"], 99)
        self.assertNotIn("D", set(paired.Station_Code))
        self.assertEqual(paired.loc[paired.Station_Code.eq("E"), "PM25"].iloc[0], 210)

    def test_station_and_daily_paths(self):
        loc = self.root / "stations/met_stations.csv"
        loc.parent.mkdir()
        loc.touch()
        path = self.root / "stations/air_stations.csv"
        path.touch()
        for year in (2020, 2025):
            hourly = self.root / f"hourly/china_sites_{year}.zip"
            hourly.parent.mkdir(exist_ok=True)
            hourly.touch()
            daily = {"O3": self.root / f"pollutants/{year}/O3_MDA8.csv",
                     "PM25": self.root / f"pollutants/{year}/PM25.csv",
                     "TEM": self.root / f"meteorology/{year}/TEM.csv"}
            for p in daily.values():
                p.parent.mkdir(parents=True, exist_ok=True)
                p.touch()
            found = year_sources(self.root, year, list(daily))
            self.assertEqual(found["stations"], path)
            self.assertEqual(found["locations"], loc)
            self.assertEqual({k: found[k] for k in daily}, daily)


if __name__ == "__main__":
    unittest.main()
