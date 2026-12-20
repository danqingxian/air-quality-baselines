"""一次生成城市、省级、区域的年度 RF 双基线。"""
import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from dataConvert import city_days, digest, publish, save
from init import HERE, LEVELS, POLLUTANTS, RESULT, WEIGHTS, YEARS, data_root, selections, year_sources
from spatialBaseline import (ANNUAL, DAILY, LABELS, WEIGHT_LABELS, aggregate,
                             load_geography, regions, summarize)
from weatherRemove import fit

ALIASES = HERE / "city_aliases.csv"
GROUPS = HERE / "city_groups.csv"
AUDIT = "年份,省份,污染物,配对站,拟合站,站日数,入选城市,配对表SHA256,逐站结果SHA256,模型统计SHA256".split(",")


def process_province(task):
    year, p, pol, sites, result = task
    rel = Path(str(year)) / pol / p
    src = result / "Matched_Data" / rel / f"matched_data_with_{pol}.csv"
    folder = result / "WeatherRemove_Data" / rel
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


def workspace(root, output, pollutants, library=None):
    """站表、质控规则、源数据和训练代码任一变动均隔离结果。"""
    from wmoMatching import FIELDS
    sources = {y: year_sources(root, y, (*FIELDS, *pollutants)) for y in YEARS}
    files = {p for table in sources.values() for p in table.values()}
    manifest = {"inputs": {p.relative_to(root).as_posix(): digest(p) for p in files}}
    code = ["main.py", "init.py", "config.yaml", "dataMatching.py", "wmoMatching.py",
            "quality.py", "weather_analysis.R", "weatherRemove.py", "dataConvert.py",
            "baselineCaculator.py", "weatherRemovalBaselineCaculator.py",
            "spatialBaseline.py", "city_aliases.csv", "city_groups.csv"]
    if library:
        code.extend(("rf_batch.R", "rf_batch.py", "rf_fast.R", "rf_predict.c"))
        manifest["rf_predict_library"] = digest(Path(library))
    manifest["code"] = {name: digest(HERE / name) for name in code}
    content = json.dumps(manifest, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
    result = output / "final" / hashlib.sha256(content.encode()).hexdigest()[:16]
    result.mkdir(parents=True, exist_ok=True)
    (result / "inputs.json").write_text(content, encoding="utf-8")
    return result, sources


def run(audit_only=False, library=None, jobs=4, root=None, output=RESULT):
    from dataMatching import prepare_wmo_year
    from dataConvert import rows
    from quality import REVIEW_PM, REJECT_PM

    if jobs < 1:
        raise ValueError("并发数必须大于零")
    root = data_root(root)
    pollutants, levels, weights = selections()
    by_level = {level: ("station",) if level == "city" else weights for level in levels}
    result, sources = workspace(root, Path(output).resolve(), pollutants, library)
    print(f"输入目录 {root}\n本次目录 {result}", flush=True)
    # 固定站号和城市归属，6 年统一使用 2025 年坐标。
    stations, groups = load_geography(sources[YEARS[0]]["stations"], ALIASES, GROUPS)
    if sum(map(len, stations.values())) != 1587:
        raise ValueError("空气站名录应有 1,587 个不重复站号")
    areas = regions(stations, groups)
    coverage = []
    for year, paths in sources.items():
        print(f"核对 {year} 年气象站、小时异常和有效站日", flush=True)
        prepare_wmo_year(year, paths["stations"], paths, pollutants, result, audit_only)
        for pol in pollutants:
            records = list(rows(result / "station_audit" / str(year) / f"{pol}.csv"))
            observed = [int(r["质控后实测日数"]) for r in records]
            selected = [r for r in records if r["筛选结果"] == "入选"]
            coverage.append([year, pol, len(records), observed.count(0),
                             sum(0 < n < 100 for n in observed), sum(n >= 100 for n in observed),
                             sum(r["筛选结果"] == "气象配对不足100天" for r in records),
                             sum(int(r["配对日数"]) for r in selected), len(selected)])
    save(result / "station_audit" / "summary.csv",
         ["年份", "污染物", "固定名单", "质控后无值", "实测1至99天", "实测至少100天",
          "实测达标但配对不足100天", "入选站日数", "入选站数"], coverage)
    if audit_only:
        print(f"配对核验完成，共 {sum(r[-1] for r in coverage)} 个合格站年污染物组合，未训练 RF。")
        return result
    if library:
        from rf_batch import fit_fast
        keys = [(year, p, pol) for year in YEARS for pol in pollutants for p in sorted(stations)]
        print(f"批处理 RF 共 {len(keys)} 组，并发 {jobs}", flush=True)
        fit_fast(keys, result / "Matched_Data", result / "WeatherRemove_Data", library, jobs)
    out = result / "dual_baselines"
    if (pollutants, levels, weights) != (POLLUTANTS, LEVELS, WEIGHTS):
        subset = "_".join("-".join(items) for items in (pollutants, levels, weights))
        out = result / "runs" / subset
    out.mkdir(parents=True, exist_ok=True)
    annual = {level: [] for level in levels}
    audit = []
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        # 省份之间独立，每站训练前单独重置随机种子。
        with ProcessPoolExecutor(max_workers=min(jobs, os.cpu_count() or 1)) as pool:
            for year in YEARS:
                for pol in pollutants:
                    print(f"{year} {pol} 正在计算", flush=True)
                    by_city = {}
                    tasks = [(year, p, pol, sites, result) for p, sites in sorted(stations.items())]
                    for cities, record in pool.map(process_province, tasks):
                        by_city.update(cities)
                        audit.append(record)
                    summarize_year(stage, areas, annual, year, pol, by_city, by_level, pool)
        save(stage / "audit.csv", AUDIT, audit)
        info = {
            "年份": list(YEARS), "污染物": pollutants,
            "入选站": "质控后每站年单污染物实测至少100天，实际配对日也至少100天",
            "空间尺度": levels, "实际权重": by_level,
            "原始基线": "6.0 原始基线，保留有效首日，拟合至 N，10 点修尾，第二拐点偏移 +2",
            "去气象基线": "6.0 去气象基线，拟合至 N−1，5 点修尾，第二拐点偏移 +1",
            "区域来源": "京津冀及周边、长三角、汾渭、成渝、长江中游、珠三角按生态环境部2026年10月全国城市空气质量报告说明1；"
                        "东北地区取辽宁、吉林、黑龙江全部地级单元；天山北坡城市群取乌鲁木齐、昌吉州、石河子、五家渠、克拉玛依",
            "区域城市数": {name: len(members) for name, members in groups.items()},
            "名单SHA256": digest(sources[YEARS[0]]["stations"]),
            "拟合站年污染物数": sum(r[4] for r in audit), "年度表": {},
            "RF": {"树数": 300, "抽样次数": 300, "每站初始种子": 42,
                   "批量预测": bool(library), "并发": jobs},
            "气象配对": "空气站统一用2025年坐标，气象站用逐年坐标；同省五要素实测齐全至少100天的最近站，超过100公里仅提示",
            "气象短缺": "连续型气象变量仅补同站年内前后均有值的孤立1天，风向不补",
            "输入清单SHA256": digest(result / "inputs.json"),
            "颗粒物小时质控_微克每立方米": {"标记下限": REVIEW_PM, "剔除下限": REJECT_PM},
            "污染物处理": "小时爆表质控后按实测筛站，污染物不插值，仅配对日参与训练与汇总",
        }
        if (info["拟合站年污染物数"] != sum(row[-1] for row in coverage)
                or sum(r[5] for r in audit) != sum(row[-2] for row in coverage)):
            raise ValueError("拟合站数或站日数与质控筛选记录不符")
        for level, records in annual.items():
            path = stage / level / "annual.csv"
            save(path, ANNUAL, records)
            info["年度表"][level] = {"行数": len(records), "SHA256": digest(path)}
        for path in sorted(stage.rglob("*.csv")):
            dest = out / path.relative_to(stage)
            dest.parent.mkdir(parents=True, exist_ok=True)
            publish(path, dest)
        summary = stage / "run.json"
        summary.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        publish(summary, out / summary.name)
    for k, records in annual.items():
        print(f"{LABELS[k]} {len(records)} 行")
    print(f"结果在 {out}")
    return result


def arguments():
    parser = argparse.ArgumentParser(description="2020—2025 年双基线，默认读取本目录旁边的 data/")
    parser.add_argument("--data-root", type=Path, help="数据目录，默认为本目录旁边的 data/")
    parser.add_argument("--output-root", type=Path, default=RESULT, help="输出根目录")
    parser.add_argument("--wmo", action="store_true", help="旧命令兼容选项，流程与默认入口相同")
    parser.add_argument("--audit-only", action="store_true", help="仅质控和配对核查，不训练 RF")
    parser.add_argument("--fast-library", type=Path, help="可选，使用已编译的 RF 预测动态库")
    parser.add_argument("--jobs", type=int, default=4)
    return parser.parse_args()


if __name__ == "__main__":
    args = arguments()
    try:
        run(audit_only=args.audit_only, library=args.fast_library, jobs=args.jobs,
            root=args.data_root, output=args.output_root)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
