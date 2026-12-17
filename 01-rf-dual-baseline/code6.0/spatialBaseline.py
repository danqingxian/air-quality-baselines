"""按城市、全省或城市群汇总配对日值，再对两路时间序列分别识别基线。"""
import csv
import gzip
import json
import math
import os
from collections import defaultdict
from datetime import date
from pathlib import Path
from statistics import fmean
from tempfile import NamedTemporaryFile, TemporaryDirectory

from dataConvert import digest, read_stations, rows, save
from weatherRemovalBaselineCaculator import baseline, percentages

LEVELS = ("city", "province", "cluster")
WEIGHTS = ("station", "city")
LABELS = {"city": "城市", "province": "省级", "cluster": "城市群"}
ANNUAL = ("年份,污染物,单位,空间尺度,省份,区域名称,权重,原始基线,去气象基线,"
          "去气象基线占比_pct,归一化相对变化_pct,原始基线日数,去气象基线日数,"
          "原始拐点,去气象拐点,有效天数,最少日站数,最多日站数,名录城市数,"
          "最少日城市数,最多日城市数,全年未入选城市,核查提示").split(",")
DAILY = "省份,区域名称,权重,日期,站数,城市数,观测浓度,去气象浓度".split(",")


def load_geography(station_file, alias_file, group_file=None):
    """使用省份加城市作为键，统一旧地名。一个城市可以属于多个城市群。"""
    aliases = {}
    for row in rows(alias_file):
        key = row["省份"], row["城市"]
        if key in aliases or not all(key) or not row["地级单元"]:
            raise ValueError(f"重名或空白城市映射 {key}")
        aliases[key] = row["地级单元"]
    stations = defaultdict(dict)
    codes = set()
    for row in rows(station_file):
        prov, city, code = row["省份"], row["城市"], row["监测点编码"]
        if not (prov and city and code) or code in codes:
            raise ValueError(f"站点信息空白或重复 {code}")
        codes.add(code)
        stations[prov][code] = aliases.get((prov, city), city)
    if not stations:
        raise ValueError("站点名录为空")
    groups = defaultdict(set)
    if group_file is not None:
        known = {(prov, city) for prov, sites in stations.items() for city in sites.values()}
        for row in rows(group_file):
            name, prov, city = row["城市群"], row["省份"], row["城市"]
            unit = aliases.get((prov, city), city)
            if not name or (prov, unit) not in known or row.get("地级单元", unit) != unit:
                raise ValueError(f"城市群名录与站点不符 {name} {prov} {city}")
            groups[name].add((prov, unit))
        if not groups:
            raise ValueError("城市群名录为空")
    return dict(stations), dict(groups)


def city_days(key, sites, matched, weather, cache):
    """读取核实的逐站结果，缓存每城每日站数和两路浓度总和。"""
    year, prov, pol = key
    rel = Path(str(year)) / pol / prov
    src = matched / rel / f"matched_data_with_{pol}.csv"
    folder = weather / rel
    hashes = [digest(f) for f in (src, folder / "analysis_results.csv",
                                  folder / "model_statistics.csv")]
    mark = folder / "completed.json"
    if mark.is_file():
        sig = json.loads(mark.read_text(encoding="utf-8"))
        scripts = ["weather_analysis.R"]
        if len(sig) == 9:
            scripts.extend(["rf_batch.R", "rf_fast.R", "rf_predict.c"])
        expected = [hashes[0], *(digest(Path(__file__).with_name(n)) for n in scripts),
                    pol, 2, *hashes[1:]]
        if sig != expected:
            raise ValueError(f"{rel} 配对、RF 脚本或结果已变化，请核实来源")
    info = [1, hashes, sites]
    target = cache / rel.with_suffix(".json.gz")
    if target.is_file():
        try:
            with gzip.open(target, "rt", encoding="utf-8") as f:
                stored = json.load(f)
            if stored["key"] == info:
                return stored["cities"], stored["audit"]
        except (OSError, EOFError, ValueError, KeyError):
            pass  # 损坏的临时缓存从已经校验的原始输出恢复。
    values = defaultdict(lambda: defaultdict(list))

    def collect(code, day, obs, norm):
        if code not in sites:
            raise ValueError(f"{prov} 的站点 {code} 不在当前名录中")
        values[sites[code]][day].append((obs, norm))

    meta = read_stations(src, folder, key, on_record=collect)
    days = {}
    for city, series in values.items():
        days[city] = {dt: [len(pairs), math.fsum(x for x, _ in pairs),
                           math.fsum(y for _, y in pairs)] for dt, pairs in series.items()}
    audit = [year, prov, pol, meta["paired"], meta["fitted"], meta["kept"],
             len(days), len(meta["daily"]), meta["r2"], *hashes]
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        with gzip.open(name, "wt", encoding="utf-8", compresslevel=1) as f:
            json.dump(dict(key=info, cities=days, audit=audit), f, ensure_ascii=False, allow_nan=False)
        name.replace(target)
    finally:
        name.unlink(missing_ok=True)
    return days, audit


def aggregate(cities, weight):
    """每个输入序列来自一个城市。缺测不补零，两条浓度使用相同分母。"""
    if weight not in WEIGHTS:
        raise ValueError(f"未知权重 {weight}")
    by_day = defaultdict(list)
    for series in cities:
        for day, item in series.items():
            by_day[day].append(item)
    result = []
    for day, group in sorted(by_day.items()):
        n = sum(row[0] for row in group)
        if weight == "station":
            obs = math.fsum(row[1] for row in group) / n
            norm = math.fsum(row[2] for row in group) / n
        else:
            obs = fmean(v / count for count, v, _ in group)
            norm = fmean(v / count for count, _, v in group)
        result.append((day, n, len(group), obs, norm))
    return result


def regions(level, stations, groups):
    if level == "cluster":
        for name, members in sorted(groups.items()):
            yield "", name, sorted(members)
        return
    for prov, sites in sorted(stations.items()):
        members = [(prov, unit) for unit in sorted(set(sites.values()))]
        if level == "city":
            for member in members:
                yield prov, member[1], [member]
        elif level == "province":
            yield prov, prov, members


def summarize(year, pol, level, prov, name, weight, daily, members, missing):
    notes = []
    empty = [""] * 8
    if not daily:
        notes.append("无入选站")
    else:
        if len(daily) < (date(year + 1, 1, 1) - date(year, 1, 1)).days:
            notes.append("有缺日")
        if min(d[2] for d in daily) < len(members):
            notes.append("城市覆盖不全")
        try:
            raw, nr, tr = baseline(d[3] for d in daily)
            norm, nn, tn = baseline(d[4] for d in daily)
            share, change = percentages(raw, norm)
            empty = [raw, norm, share, change, nr, nn, tr, tn]
            if min(nr, nn) < 10:
                notes.append("基线日数不足10天")
        except ValueError as exc:
            notes.append(str(exc))
    counts = [row[1] for row in daily]
    ncity = [row[2] for row in daily]
    label = "监测站等权" if weight == "station" else "城市等权"
    return [year, pol, "mg/m³" if pol == "CO" else "µg/m³", LABELS[level],
            prov, name, label, *empty, len(daily), min(counts, default=0),
            max(counts, default=0), len(members), min(ncity, default=0),
            max(ncity, default=0), "、".join(missing), "；".join(notes)]


AUDIT = ("年份,省份,污染物,配对站,拟合站,入选站,入选城市,有效日,"
         "站点平均测试R2,配对表SHA256,逐站结果SHA256,模型统计SHA256").split(",")


def report(years, pollutants, levels, weights, stations, groups, matched, weather, cache, out, inputs):
    """一次只在内存中保留一个年份与污染物的城市日序列。"""
    areas = {level: list(regions(level, stations, groups)) for level in levels}
    required = sorted({p for units in areas.values() for _, _, members in units for p, _ in members})
    annual = {level: [] for level in levels}
    daily_counts = dict.fromkeys(levels, 0)
    audit = []
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        for level in levels:
            (stage / level / "daily").mkdir(parents=True)
        for year in years:
            for pol in pollutants:
                print(f"{year} {pol} 正在核对 {len(required)} 个省级地区的逐站结果", flush=True)
                by_city = {}
                fitted_cities = set()
                for province in required:
                    key = year, province, pol
                    data, record = city_days(key, stations[province], matched, weather, cache)
                    by_city.update({(province, name): series for name, series in data.items()})
                    if "city" in levels and set(stations[province].values()) - data.keys():
                        stats = weather / str(year) / pol / province / "model_statistics.csv"
                        fitted_cities.update((province, stations[province][r["Station_Code"]])
                                             for r in rows(stats))
                    audit.append(record)
                for level, units in areas.items():
                    target = stage / level / "daily" / f"{year}_{pol}.csv"
                    with target.open("w", encoding="utf-8-sig", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow(DAILY)
                        for prov, name, members in units:
                            missing = [f"{p}/{c}" for p, c in members if (p, c) not in by_city]
                            cities = [by_city[m] for m in members if m in by_city]
                            # 单座城市两种算法恒等，不复制一份相同的结果。
                            for weight in (("station",) if level == "city" else weights):
                                series = aggregate(cities, weight)
                                row = summarize(year, pol, level, prov, name, weight, series, members, missing)
                                if level == "city" and not series:
                                    row[-1] += "；省级筛站后未保留" if (prov, name) in fitted_cities else "；无拟合站"
                                annual[level].append(row)
                                daily_counts[level] += len(series)
                                writer.writerows((prov, name, row[6], *d) for d in series)
        save(stage / "audit.csv", AUDIT, audit)
        manifest = {
            "年份": years, "污染物": pollutants, "空间尺度": levels,
            "实际权重": {k: ["station"] if k == "city" else weights for k in levels},
            "省份": required, "城市群名录城市数": {k: len(v) for k, v in groups.items()},
            "输入SHA256": {key: digest(path) for key, path in inputs.items()},
            "RF省年污染物组数": len(audit),
            "配对站年污染物数": sum(r[3] for r in audit),
            "拟合站年污染物数": sum(r[4] for r in audit),
            "入选站年污染物数": sum(r[5] for r in audit),
            "基线口径": "两路均按省年污染物筛出的配对站和相同权重汇总，分别识别拐点",
            "结果": {},
        }
        for level, records in annual.items():
            path = stage / level / "annual.csv"
            save(path, ANNUAL, records)
            manifest["结果"][level] = {
                "年度行数": len(records), "双基线有效行数": sum(r[7] != "" for r in records),
                "基线日数不足10天的行数": sum("基线日数不足10天" in r[-1] for r in records),
                "有缺日的行数": sum("有缺日" in r[-1] for r in records),
                "城市覆盖不全的行数": sum("城市覆盖不全" in r[-1] for r in records),
                "日值行数": daily_counts[level], "年度表SHA256": digest(path),
            }
        summary = stage / "run.json"
        summary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # 所有组完成后才替换报告，最后写入运行记录。
        for path in sorted(stage.rglob("*.csv")):
            dest = out / path.relative_to(stage)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, dest)
        os.replace(summary, out / summary.name)
    print(f"结果在 {out}")
    for k, stats in manifest["结果"].items():
        print(f"{LABELS[k]} 有效双基线 {stats['双基线有效行数']}/{stats['年度行数']} 组")
    return manifest
