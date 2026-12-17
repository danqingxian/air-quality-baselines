"""读取配对数据与逐站 RF 结果，核对站点和日期后汇总省级日序列。"""
import csv
import math
from collections import defaultdict
from hashlib import sha256
from statistics import fmean

YEARS = list(range(2020, 2026))
LEGACY_POLLUTANTS = ("O3", "PM25")
POLLUTANTS = LEGACY_POLLUTANTS + ("PM10", "SO2", "NO2", "CO")
STATION_RULES = ("max_days", "all_valid")


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def finite(x):
    value = float(x)
    if not math.isfinite(value):
        raise ValueError(f"存在非有限数值 {x!r}")
    return value


def raw_table(path):
    raw = {}
    for r in rows(path):
        key = int(r["年份"]), r["省份"], r["污染物"]
        if key in raw:
            raise ValueError(f"原始基线重复 {key}")
        raw[key] = finite(r["原始基线"])
    provinces = {p for _, p, _ in raw}
    if len(provinces) != 31 or set(raw) != {(y, p, q) for y in YEARS for p in provinces for q in LEGACY_POLLUTANTS}:
        raise ValueError("原始表须覆盖 31 省 × 6 年 × 2 种污染物，请核实年份、省名与污染物")
    return raw


def read_stations(matched, folder, key, on_record=None, station_rule="max_days"):
    """先核验所有拟合站，再按规则筛选。两条序列只使用当天有配对值的站。"""
    if station_rule not in STATION_RULES:
        raise ValueError(f"未知筛站规则 {station_rule}")
    year, province, pol = key
    days = defaultdict(dict)
    with matched.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        cols = next(reader)
        st, dt, pr, po, val, wind = map(cols.index, ["Station_Code", "Date", "Province", "v1", pol, "Mean_Wind_Speed"])
        for line in reader:
            code, day = line[st], line[dt]
            if line[pr] != province or line[po] != pol or not day.startswith(f"{year}-") or day in days[code]:
                raise ValueError(f"配对表分组或重复站日异常 {key} {code} {day}")
            days[code][day] = None if line[wind] in ("", "NA") or line[val] in ("", "NA") else finite(line[val])
    eligible = {s: {d for d, x in ds.items() if x is not None} for s, ds in days.items()}
    eligible = {s: ds for s, ds in eligible.items() if len(ds) >= 100}
    stats = list(rows(folder / "model_statistics.csv"))
    counts = {r["Station_Code"]: int(r["n_obs"]) for r in stats}
    if not counts or len(counts) != len(stats) or counts != {s: len(ds) for s, ds in eligible.items()}:
        raise ValueError(f"RF 拟合站点、有效天数和配对表不一致 {key}")
    if any(int(r["oob_n_trees"]) != 300 for r in stats):
        raise ValueError(f"非 300 棵树 RF 结果 {key}")
    max_days = max(counts.values())
    keep = {s for s, n in counts.items() if station_rule == "all_valid" or n == max_days}
    by_date = defaultdict(list)
    all_date = defaultdict(list)
    with (folder / "analysis_results.csv").open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        cols = next(reader)
        st, dt, pr, po, val, h = map(cols.index, ["Station_Code", "Date", "Province", "v1", pol, "human_effect"])
        for line in reader:
            code, day = line[st], line[dt]
            if line[pr] != province or line[po] != pol or day not in eligible.get(code, ()):
                raise ValueError(f"RF 结果存在错配或重复站日 {key} {code} {day}")
            eligible[code].remove(day)
            obs, human = finite(line[val]), finite(line[h])
            if not math.isclose(days[code][day], obs, abs_tol=1e-8):
                raise ValueError(f"RF 观测值和配对输入不一致 {key} {code} {day}")
            all_date[day].append(human)
            if code in keep:
                by_date[day].append((obs, human))
                if on_record is not None:
                    on_record(code, day, obs, human)
    if any(eligible.values()):
        raise ValueError(f"RF 输出有缺行 {key}")
    daily = [[d, len(v), fmean(x for x, _ in v), fmean(x for _, x in v)]
             for d, v in sorted(by_date.items())]
    valid_r2 = [finite(r["test_r_squared"]) for r in stats
                if r["test_r_squared"] not in ("NA", "", "NaN", "-Inf", "Inf")]
    return dict(paired=len(days), fitted=len(counts), kept=len(keep), daily=daily,
                skip=sorted(days.keys() - counts.keys()), dropped=sorted(counts.keys() - keep),
                r2=fmean(valid_r2) if valid_r2 else "",
                alternate=[fmean(v) for _, v in sorted(all_date.items())] if len(keep) != len(counts) else [])


def save(path, header, records):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(records)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()
