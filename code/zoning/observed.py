"""观测评价值：按 GB 3095-2026 表 4 判定站日有效，汇总到城市、省、城市群，再按 HJ 663 计算年度统计。

站日有效
  PM2.5、PM10、SO2、NO2、CO：当天至少 20 个有效小时值。颗粒物 ≥100,000 µg/m³ 的小时按主流程质控剔除，不计入。
  O3 日最大 8 小时：08—23 时结束的 16 个 8 小时值中至少 14 个有效；
      不足 14 个但最大值超过 O3 限值时仍有效（HJ 663）。
  日值本身沿用主流程的日表和颗粒物质控，只把不满足上述规则的站日剔除。
年度有效
  全年至少 324 个有效日，每月至少 27 个（二月至少 25 个）。不满足时仍给出统计值，标为"不足"，分类时不用。
汇总
  城市日均为当日城内全部有效站的算术平均（不限于参与 RF 的站）；省和城市群给出监测站等权、城市等权两种。
  百分位按 HJ 663 的公式，等同于对有效日值做线性插值。
逐月（只到城市一级，供区域分析汇总）
  有效天数、月均，以及日值超过日均过渡限值、最终限值的天数。O3 和 CO 只有一个限值，两列相同。
  "PM25+O3" 为复合污染：同一城市同一天 PM2.5 日均和 O3 日最大 8 小时都超标，有效天数为两者都有效的天数。
"""
import io
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
import pandas as pd

from init import DAILY_FILES, HERE
from quality import PM_TYPES, REJECT_PM, check_pm_day, clean_daily
from spatialBaseline import LABELS, WEIGHT_LABELS, load_geography

HOURLY = {"PM25": "PM2.5", "PM10": "PM10", "SO2": "SO2", "NO2": "NO2", "CO": "CO"}
MIN_HOURS = 20
O3_WINDOWS = slice(8, 24)
MIN_WINDOWS = 14
MIN_YEAR_DAYS = 324
MIN_MONTH_DAYS = np.array([27, 25, 27, 27, 27, 27, 27, 27, 27, 27, 27, 27])
COLUMNS = ["年份", "污染物", "单位", "空间尺度", "省份", "区域名称", "权重", "年均", "百分位",
           "百分位值", "有效天数", "月最少有效天数", "年度有效性", "最少日站数", "最多日站数"]
MONTHLY_COLUMNS = ["年份", "月", "省份", "城市", "污染物", "有效天数", "月均", "超标天数_过渡值", "超标天数_最终值"]
COMPOUND = "PM25+O3"


def hourly_block(frame, kind, cols):
    """取出一种小时产品，返回 24 × 站 的数组；该站当天无此列时全为缺失。"""
    part = frame.loc[frame["type"] == kind]
    if part["hour"].duplicated().any() or not part["hour"].between(0, 23).all():
        raise ValueError(f"{kind} 小时键异常或重复")
    part = part.set_index("hour").reindex(range(24))
    out = np.full((24, len(cols)), np.nan)
    present = [k for k, col in enumerate(cols) if col is not None]
    if present:
        out[:, present] = part[[cols[k] for k in present]].to_numpy(dtype=float)
    out[~np.isfinite(out)] = np.nan
    return out


def day_validity(blob, day, codes, pollutants, o3_limit):
    """一天的小时宽表 → {污染物: 各站当天是否有效}。"""
    frame = pd.read_csv(io.BytesIO(blob), encoding="utf-8-sig")
    if list(frame.columns[:3]) != ["date", "hour", "type"]:
        raise ValueError(f"{day.date()} 小时表表头不符")
    if not (frame["date"].astype(str) == day.strftime("%Y%m%d")).all():
        raise ValueError(f"{day.date()} 小时表日期不符")
    first = {}
    for col in frame.columns[3:]:
        first.setdefault(col.split(".")[0], col)  # 重复站号列取第一列，与日表一致
    cols = [first.get(code) for code in codes]
    valid = {}
    for pol in pollutants:
        if pol == "O3":
            windows = hourly_block(frame, "O3_8h", cols)[O3_WINDOWS]
            count = np.sum(~np.isnan(windows), axis=0)
            peak = np.max(np.where(np.isnan(windows), -np.inf, windows), axis=0)
            valid[pol] = (count >= MIN_WINDOWS) | ((count >= 1) & (peak > o3_limit))
        else:
            hours = hourly_block(frame, HOURLY[pol], cols)
            usable = ~np.isnan(hours)
            if pol in PM_TYPES.values():
                usable &= np.nan_to_num(hours, nan=np.inf) < REJECT_PM
            valid[pol] = usable.sum(axis=0) >= MIN_HOURS
    return valid


def hourly_members(archive, year):
    members = {}
    for entry in archive.infolist():
        match = re.fullmatch(r"china_sites_(\d{8})\.csv", PurePosixPath(entry.filename).name)
        if not match:
            continue
        day = pd.Timestamp(match[1])
        if day in members or day.year != year:
            raise ValueError(f"{year} 小时包日期重复或年份不符 {day.date()}")
        members[day] = entry
    return members


def annual_stats(series, sites, months, pct):
    ok = ~np.isnan(series)
    count = int(ok.sum())
    monthly = np.bincount(months[ok], minlength=13)[1:]
    enough = count >= MIN_YEAR_DAYS and bool((monthly >= MIN_MONTH_DAYS).all())
    if not count:
        return [np.nan, pct, np.nan, 0, 0, "不足", 0, 0]
    used = sites[ok]
    return [float(series[ok].mean()), pct, float(np.percentile(series[ok], pct)), count,
            int(monthly.min()), "满足" if enough else "不足", int(used.min()), int(used.max())]


def station_mean(values, rows):
    """多站当日算术平均及有效站数；全部缺失的日子为缺失。"""
    block = values[rows]
    count = np.sum(~np.isnan(block), axis=0)
    total = np.nansum(block, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan), count


def city_mean(series_list):
    """多个城市日均再取算术平均（城市等权）。"""
    block = np.vstack(series_list)
    count = np.sum(~np.isnan(block), axis=0)
    total = np.nansum(block, axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan)


def city_daily(values, codes, stations):
    """各城市的站行号和城市日均（及当日有效站数）。"""
    index = {code: i for i, code in enumerate(codes)}
    rows_of = defaultdict(list)
    for p, sites in stations.items():
        for code, city in sites.items():
            rows_of[(p, city)].append(index[code])
    return rows_of, {key: station_mean(values, rows_of[key]) for key in sorted(rows_of)}


def monthly_rows(year, pol, cities, months, limits):
    """城市逐月：有效天数、月均、超过渡限值天数、超最终限值天数。"""
    transition, final = limits
    out = []
    for (p, c), (series, _) in cities.items():
        ok = ~np.isnan(series)
        for m in range(1, 13):
            x = series[ok & (months == m)]
            out.append([year, m, p, c, pol, int(x.size), float(x.mean()) if x.size else np.nan,
                        int((x > transition).sum()), int((x > final).sum())])
    return out


def compound_rows(year, pm, o3, months, pm_limits, o3_limit):
    """PM2.5 与 O3 同日超标的城市逐月天数。"""
    out = []
    for key in pm:
        a, b = pm[key][0], o3[key][0]
        both = ~np.isnan(a) & ~np.isnan(b)
        hot = both & (np.nan_to_num(b) > o3_limit)
        for m in range(1, 13):
            sel = months == m
            out.append([year, m, *key, COMPOUND, int((both & sel).sum()), np.nan,
                        int((hot & sel & (np.nan_to_num(a) > pm_limits[0])).sum()),
                        int((hot & sel & (np.nan_to_num(a) > pm_limits[1])).sum())])
    return out


def unit_rows(year, pol, values, rows_of, cities, groups, months, pct):
    unit = "mg/m³" if pol == "CO" else "µg/m³"
    out = []

    def emit(level, prov, name, weight, series, sites):
        out.append([year, pol, unit, LABELS[level], prov, name, WEIGHT_LABELS[weight],
                    *annual_stats(series, sites, months, pct)])

    for key, (series, sites) in cities.items():
        emit("city", key[0], key[1], "station", series, sites)
    areas = [("province", p, p, sorted(k for k in cities if k[0] == p)) for p in sorted({k[0] for k in cities})]
    areas += [("cluster", "", name, sorted(members)) for name, members in groups.items()]
    for level, prov, name, members in areas:
        rows = [r for m in members for r in rows_of[m]]
        series, sites = station_mean(values, rows)
        emit(level, prov, name, "station", series, sites)
        by_city = city_mean([cities[m][0] for m in members])
        emit(level, prov, name, "city", by_city, sites)
    return out


def observe_year(task):
    """单年全部污染物的观测评价值和城市逐月统计。供进程池调用。"""
    root, year, pollutants, o3_limit, percentiles, daily_limits = task
    root = Path(root)
    station_file = root / "stations/air_stations.csv"
    codes = pd.read_csv(station_file, dtype=str)["监测点编码"].tolist()
    stations, groups = load_geography(station_file, HERE / "city_aliases.csv", HERE / "city_groups.csv")
    days = pd.date_range(f"{year}-01-01", f"{year}-12-31")
    masks = {pol: np.zeros((len(codes), len(days)), bool) for pol in pollutants}
    pm = [pol for pol in pollutants if pol in PM_TYPES.values()]
    corrections = {pol: {} for pol in pm}
    with ZipFile(root / f"hourly/china_sites_{year}.zip") as archive:
        members = hourly_members(archive, year)
        if set(members) != set(days):
            raise ValueError(f"{year} 小时包未覆盖全年，无法判定日值有效性")
        for j, day in enumerate(days):
            blob = archive.read(members[day])
            for pol, ok in day_validity(blob, day, codes, pollutants, o3_limit).items():
                masks[pol][:, j] = ok
            if pm:
                edits, _ = check_pm_day(blob, day, set(codes), pm)
                for pol, mapping in edits.items():
                    corrections[pol].update(mapping)
    months = days.month.to_numpy()
    out, monthly, by_pol = [], [], {}
    for pol in pollutants:
        daily, _, _ = clean_daily(root / DAILY_FILES[pol].format(y=year), codes, year, pol,
                                  corrections.get(pol, {}))
        values = daily.reindex(columns=days).to_numpy(dtype=float)
        values = np.where(masks[pol], values, np.nan)
        rows_of, cities = city_daily(values, codes, stations)
        by_pol[pol] = cities
        out.extend(unit_rows(year, pol, values, rows_of, cities, groups, months, percentiles[pol]))
        monthly.extend(monthly_rows(year, pol, cities, months, daily_limits[pol]))
    if "PM25" in by_pol and "O3" in by_pol:
        monthly.extend(compound_rows(year, by_pol["PM25"], by_pol["O3"], months,
                                     daily_limits["PM25"], o3_limit))
    return out, monthly


def observe(root, years, pollutants, o3_limit, percentiles, daily_limits, pool):
    """返回（年度观测评价值，城市逐月统计）两张表。daily_limits 为 {污染物: (过渡日限值, 最终日限值)}。"""
    tasks = [(str(root), year, tuple(pollutants), o3_limit, percentiles, daily_limits) for year in years]
    parts = list(pool.map(observe_year, tasks))
    annual = pd.DataFrame([row for part, _ in parts for row in part], columns=COLUMNS)
    monthly = pd.DataFrame([row for _, part in parts for row in part], columns=MONTHLY_COLUMNS)
    return annual, monthly
