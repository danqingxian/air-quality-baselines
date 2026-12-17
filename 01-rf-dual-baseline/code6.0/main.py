"""一次生成城市、省级、区域的年度 RF 双基线。"""
import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from dataConvert import city_days, digest, save
from init import DATA, HERE, LEVELS, POLLUTANTS, RESULT, WEIGHTS, YEARS, daily_source, selections
from spatialBaseline import (ANNUAL, DAILY, LABELS, WEIGHT_LABELS, aggregate,
                             load_geography, regions, summarize)
from weatherRemove import fit

STATIONS = DATA / "StationList" / "StationList.csv"
ALIASES = HERE / "city_aliases.csv"
GROUPS = HERE / "city_groups.csv"
AUDIT = "年份,省份,污染物,配对站,拟合站,站日数,入选城市,配对表SHA256,逐站结果SHA256,模型统计SHA256".split(",")


def prepare_matched(year, pol, provinces):
    target = RESULT / "Matched_Data" / str(year) / pol
    missing = [p for p in provinces if not (target / p / f"matched_data_with_{pol}.csv").is_file()]
    if not missing:
        return
    if target.exists() and any(target.iterdir()):
        raise ValueError(f"{target} 缺少 {missing} 的配对数据，请核对来源")
    from dataMatching import process_data
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temp:
        process_data(station_data_path=STATIONS, data_prs_path=daily_source(year, "PRS"),
                     data_rhu_path=daily_source(year, "RHU"), data_tem_path=daily_source(year, "TEM"),
                     data_win_path=daily_source(year, "WIN"), value_path=daily_source(year, pol),
                     value_name=pol, output_dir=temp)
        if any(not (Path(temp) / p / f"matched_data_with_{pol}.csv").is_file() for p in provinces):
            raise ValueError(f"{year} {pol} 全国配对表不完整")
        target.mkdir(exist_ok=True)
        for province in Path(temp).iterdir():
            province.rename(target / province.name)


def process_province(task):
    year, p, pol, sites = task
    rel = Path(str(year)) / pol / p
    src = RESULT / "Matched_Data" / rel / f"matched_data_with_{pol}.csv"
    folder = RESULT / "WeatherRemove_Data" / rel
    fit(src, folder, pol)
    cities, audit = city_days(year, p, pol, sites, src, folder)
    return {(p, c): series for c, series in cities.items()}, audit


def summarize_unit(args):
    return summarize(*args)


def summarize_year(stage, areas, annual, year, pol, by_city, weights, pool):
    for level in annual:
        records, tasks = [], []
        for prov, name, members in areas[level]:
            missing = [f"{p}/{c}" for p, c in members if (p, c) not in by_city]
            cities = [by_city[m] for m in members if m in by_city]
            # 单个城市只有城内站均值，省级和城市群按所选权重分别汇总。
            for weight in weights[level]:
                series = aggregate(cities, weight)
                tasks.append((year, pol, level, prov, name, weight, series, members, missing))
                records.extend((prov, name, WEIGHT_LABELS[weight], *day) for day in series)
        annual[level].extend(pool.map(summarize_unit, tasks))
        save(stage / level / "daily" / f"{year}_{pol}.csv", DAILY, records)


def run():
    pollutants, levels, weights = selections()
    by_level = {level: ("station",) if level == "city" else weights for level in levels}
    stations, groups = load_geography(STATIONS, ALIASES, GROUPS)
    areas = regions(stations, groups)
    out = RESULT / "dual_baselines"
    if (pollutants, levels, weights) != (POLLUTANTS, LEVELS, WEIGHTS):
        subset = "_".join("-".join(items) for items in (pollutants, levels, weights))
        out = RESULT / "runs" / subset
    out.mkdir(parents=True, exist_ok=True)
    annual = {level: [] for level in levels}
    audit = []
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        # 省份之间独立，每个省内的站点顺序及 RF 随机数序列保持不变。
        with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            for year in YEARS:
                for pol in pollutants:
                    print(f"{year} {pol} 正在计算", flush=True)
                    prepare_matched(year, pol, stations)
                    by_city = {}
                    tasks = [(year, p, pol, sites) for p, sites in sorted(stations.items())]
                    for cities, record in pool.map(process_province, tasks):
                        by_city.update(cities)
                        audit.append(record)
                    summarize_year(stage, areas, annual, year, pol, by_city, by_level, pool)
        save(stage / "audit.csv", AUDIT, audit)
        info = {
            "年份": list(YEARS), "污染物": pollutants,
            "入选站": "all_valid，拟合有效日数至少100天",
            "空间尺度": levels, "实际权重": by_level,
            "原始基线": "6.0 原始基线，保留有效首日，拟合至 N，10 点修尾，第二拐点偏移 +2",
            "去气象基线": "6.0 去气象基线，拟合至 N−1，5 点修尾，第二拐点偏移 +1",
            "区域来源": "生态环境部2026年10月全国城市空气质量报告，说明1",
            "区域城市数": {name: len(members) for name, members in groups.items()},
            "名单SHA256": {p.name: digest(p) for p in (STATIONS, ALIASES, GROUPS)},
            "拟合站年污染物数": sum(r[4] for r in audit), "年度表": {},
        }
        for level, records in annual.items():
            path = stage / level / "annual.csv"
            save(path, ANNUAL, records)
            info["年度表"][level] = {"行数": len(records), "SHA256": digest(path)}
        for path in sorted(stage.rglob("*.csv")):
            dest = out / path.relative_to(stage)
            dest.parent.mkdir(parents=True, exist_ok=True)
            path.replace(dest)
        summary = stage / "run.json"
        summary.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        summary.replace(out / summary.name)
    for k, records in annual.items():
        print(f"{LABELS[k]} {len(records)} 行")
    print(f"结果在 {out}")


if __name__ == "__main__":
    argparse.ArgumentParser(description="按 config.yaml 的污染物、尺度和权重运行 2020—2025 年双基线").parse_args()
    try:
        run()
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
