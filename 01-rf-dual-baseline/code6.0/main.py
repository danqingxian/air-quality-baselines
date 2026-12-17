"""逐站 RF 去气象，按所选尺度与权重生成年度双基线。"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from init import get_data_paths, load_config
from dataConvert import YEARS, LEGACY_POLLUTANTS, POLLUTANTS, digest, raw_table, read_stations, rows, save
from weatherRemove import fit
from weatherRemovalBaselineCaculator import results

HERE = Path(__file__).resolve().parent
HEADER = "年份,省份,污染物,原始基线,人为驱动基线,人为基线占比_pct,归一化相对变化_pct,配对站数,拟合站数,省均站数,省日数,去气象基线日数,拐点选择,站点平均测试R2,核查提示".split(",")


def prepare_matched(config, matched, keys):
    """缺少整年某污染物的配对表时，沿用 6.0 的全国配对过程。"""
    for year, pollutant in sorted({(y, q) for y, _, q in keys}):
        target = matched / str(year) / pollutant
        missing = [p for y, p, q in keys if (y, q) == (year, pollutant)
                   and not (target / p / f"matched_data_with_{q}.csv").is_file()]
        if not missing:
            continue
        if target.exists() and any(target.iterdir()):
            raise ValueError(f"{target} 配对表不完整，缺少 {missing}，请核对输入")
        import dataMatching
        paths = get_data_paths(year, pollutant, config)
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temp:
            dataMatching.process_data(
                station_data_path=paths["station_data"], data_prs_path=paths["prs"],
                data_rhu_path=paths["rhu"], data_tem_path=paths["tem"],
                data_win_path=paths["win"], value_path=paths["value"],
                value_name=pollutant, output_dir=temp,
            )
            if any(not (Path(temp) / p / f"matched_data_with_{pollutant}.csv").is_file() for p in missing):
                raise ValueError(f"{year} {pollutant} 配对不完整")
            target.mkdir(exist_ok=True)
            for province in Path(temp).iterdir():
                province.rename(target / province.name)


def run(year=None, province=None, pollutant=None, refit=False, jobs=1, out=None):
    config = load_config(HERE / "config.yaml")
    data = (HERE / config["base_data_dir"]).resolve()
    root = (HERE / config["base_result_dir"]).resolve()
    config["base_data_dir"] = str(data)
    directories = config["output_directories"]
    matched = root / directories["Matched_Data"]
    weather = root / directories["WeatherRemove_Data"]
    raw_file = root / directories["Province_Baseline_Data"] / config["original_baseline"]
    cache_file = root / directories["Converted_Data"] / config["daily_cache"]
    raw = raw_table(raw_file)
    if out is None:
        out = root / directories["Province_Baseline_Data_With_WeatherRemove"]
        if year or province or pollutant:
            out = out / str(year or "all") / (pollutant or "all") / (province or "all")
        elif refit:
            out = out / "refit"
    out = out.resolve()
    keys = [k for k in sorted(raw) if (year is None or k[0] == year) and
            (not province or k[1] == province) and (not pollutant or k[2] == pollutant)]
    if not keys:
        raise ValueError("无匹配数据，省份请用简称，例如 湖北")
    if out == root or any(out == p or p in out.parents for p in (data, matched, weather, raw_file.parent, cache_file.parent)):
        raise ValueError("请把报告输出到独立的目录")
    out.mkdir(parents=True, exist_ok=True)
    if refit:
        prepare_matched(config, matched, keys)

        def train(key):
            y, p, q = key
            rel = Path(str(y)) / q / p
            src = matched / rel / f"matched_data_with_{q}.csv"
            print(f"RF 训练或检查断点 {rel}", flush=True)
            fit(src, weather / rel, q)

        # 每批最多同时启动 jobs 个 R 进程，失败时不再提交下一批。
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for start in range(0, len(keys), jobs):
                list(pool.map(train, keys[start:start+jobs]))
    archive = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() and not refit else None
    annual, daily, alerts, alternatives = [], [], [], []
    for i, key in enumerate(keys, 1):
        y, p, q = key
        rel = Path(str(y)) / q / p
        src = matched / rel / f"matched_data_with_{q}.csv"
        if refit or i == 1 or i % 20 == 0 or i == len(keys):
            print(f"[{i}/{len(keys)}] {y} {p} {q}", flush=True)
        if archive is not None:
            group = archive[rel.as_posix()]
            if group["input"] != digest(src):
                raise ValueError(f"配对表已变化，不能使用旧 RF 缓存 {rel}")
        else:
            folder = weather / rel
            group = read_stations(src, folder, key)
        record, warn, alt = results(key, raw[key], group)
        annual.append(record)
        daily.extend([[*key, *row] for row in group["daily"]])
        if warn:
            alerts.append(warn)
        if alt:
            alternatives.append(alt)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        save(stage / "年度双基线.csv", HEADER, annual)
        save(stage / "省级逐日浓度.csv", ["年份","省份","污染物","日期","当日站数","入选站观测均值","人为驱动浓度"], daily)
        save(stage / "站点与日期核查.csv", ["年份","省份","污染物","未拟合站号","旧省均筛除站号","缺少日期"], alerts)
        save(stage / "筛站影响核查.csv", ["年份","省份","污染物","原规则人为基线","原规则变化_pct",
              "按每日有效站人为基线","按每日有效站变化_pct","变化反号"], alternatives)
        info = {"计算方式": "重训RF" if refit else ("复算随包省日缓存" if archive is not None else "复核逐站RF结果"),
                "组数": len(annual), "省日数": len(daily), "拟合站年污染物数": sum(x[8] for x in annual),
                "原始基线表SHA256": digest(raw_file), "结果SHA256": {f.name:digest(f) for f in stage.glob("*.csv")}}
        (stage / "运行记录.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        for f in stage.iterdir():
            os.replace(f, out / f.name)
    print(f"已完成 {len(annual)} 组，{len(daily)} 个省日。结果在 {out}")


def choose(values, allowed, label):
    """接受参数列表、逗号分隔和常用中英文写法，固定输出顺序。"""
    aliases = {"PM2.5": "PM25", "臭氧": "O3", "监测站等权": "station", "站点等权": "station",
               "城市等权": "city", "省": "province", "省级": "province", "城市": "city",
               "城市群": "cluster", "全部": "all"}
    names = {str(x).upper(): x for x in allowed}
    names.update(aliases)
    names["ALL"] = "all"
    if isinstance(values, (str, int)):
        values = [values]
    selected = set()
    for value in values:
        for part in str(value).replace("，", ",").split(","):
            key = part.strip().upper().translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789"))
            item = names.get(key)
            if item == "all":
                selected.update(allowed)
            elif item in allowed:
                selected.add(item)
            else:
                raise ValueError(f"未知{label} {part!r}，可选 {', '.join(map(str, allowed))}")
    if not selected:
        raise ValueError(f"{label}不能为空")
    return [x for x in allowed if x in selected]


def ensure_predictions(config, keys, matched, weather, refit, jobs, library):
    """只训练缺失的组。独立归档的旧结果也必须通过逐站、逐日核验。"""
    if refit:
        prepare_matched(config, matched, keys)
    missing = []
    archive = None
    for year, prov, pol in keys:
        rel = Path(str(year)) / pol / prov
        folder = weather / rel
        pred, stats = folder / "analysis_results.csv", folder / "model_statistics.csv"
        if pred.is_file() and stats.is_file():
            if not (folder / "completed.json").is_file():
                if pol not in LEGACY_POLLUTANTS or (folder / "training.pending").exists():
                    raise ValueError(f"{folder} 缺少 RF 完成标记，请核对中断的训练")
                if archive is None:
                    root = (HERE / config["base_result_dir"]).resolve()
                    cache = root / config["output_directories"]["Converted_Data"] / config["daily_cache"]
                    if not cache.exists():
                        raise ValueError(f"{folder} 无完成标记，复用旧归档需提供原 RF 省日缓存")
                    archive = json.loads(cache.read_text(encoding="utf-8"))
                src = matched / rel / f"matched_data_with_{pol}.csv"
                if archive[rel.as_posix()]["input"] != digest(src):
                    raise ValueError(f"旧归档的配对表已变化 {rel}")
            continue
        if pred.exists() or stats.exists() or (folder / "completed.json").exists():
            raise ValueError(f"{folder} 的 RF 输出不完整，请核对后再续跑")
        missing.append((year, prov, pol))
    if not missing:
        return
    if not refit:
        raise ValueError(f"缺少 {len(missing)} 组逐站 RF 结果（首组 {missing[0]}），请准备数据后加 --refit")
    print(f"准备拟合 {len(missing)} 组，其余 {len(keys)-len(missing)} 组复用逐站结果。", flush=True)
    if library:
        from rf_batch import fit_fast
        fit_fast(missing, matched, weather, library, jobs)
        return

    def train(key):
        year, prov, pol = key
        rel = Path(str(year)) / pol / prov
        print(f"RF 训练 {rel}", flush=True)
        fit(matched / rel / f"matched_data_with_{pol}.csv", weather / rel, pol)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for i in range(0, len(missing), jobs):
            list(pool.map(train, missing[i:i+jobs]))


def spatial(args):
    from dataConvert import STATION_RULES
    from spatialBaseline import LEVELS, WEIGHTS, load_geography, report
    from weatherRemovalBaselineCaculator import TRIM_POINTS
    config = load_config(HERE / "config.yaml")
    options = config["analysis"]
    years = choose(args.year or YEARS, YEARS, "年份")
    pollutants = choose(args.pollutant or options["pollutants"], POLLUTANTS, "污染物")
    levels = choose(args.level or options["levels"], LEVELS, "空间尺度")
    if args.list_groups or ((args.group or args.group_file) and not args.level):
        levels = ["cluster"]
    weights = choose(args.weight or options["weights"], WEIGHTS, "权重")
    station_rules = choose(args.station_rule or options["station_rules"], STATION_RULES, "筛站方式")
    trim_points = choose(args.trim_points or options["trim_points"], TRIM_POINTS, "修尾达标点数")
    if args.city_basis == "original":
        if args.level and levels != ["city"]:
            raise ValueError("原始地名只适用于 --level city，政策名单以归并后的统计单元为准")
        levels = ["city"]
    if args.province and "cluster" in levels:
        if args.level or len(levels) == 1:
            raise ValueError("不能用单省截取城市群，请去掉 --province 或只选 city province")
        levels.remove("cluster")
    data = (HERE / config["base_data_dir"]).resolve()
    root = (HERE / config["base_result_dir"]).resolve()
    config["base_data_dir"] = str(data)
    dirs = config["output_directories"]
    matched = root / dirs["Matched_Data"]
    weather = root / dirs["WeatherRemove_Data"]
    cache = root / dirs["Converted_Data"] / "City_Daily"
    if args.city_basis == "original":
        cache = cache / "original_names"
    inputs = {"站点名录": data / "StationList" / "StationList.csv"}
    if args.city_basis != "original":
        inputs["城市名称映射"] = HERE / options["aliases"]
    group_file = None
    if "cluster" in levels:
        names = options["groups"]
        group_file = ([args.group_file.resolve()] if args.group_file else
                      [HERE / n for n in ([names] if isinstance(names, str) else names)])
        for i, path in enumerate(group_file, 1):
            inputs[f"区域名单{i} {path.name}"] = path
        if args.list_groups:
            for path in group_file:
                print(path.name)
                for name in sorted({r["城市群"] for r in rows(path)}):
                    print(f"  {name}")
            return
    elif args.group_file or args.group:
        raise ValueError("--group-file 和 --group 需要选择 cluster")
    stations, groups = load_geography(inputs["站点名录"], inputs.get("城市名称映射"), group_file)
    if args.group:
        unknown = set(args.group) - set(groups)
        if unknown:
            raise ValueError(f"找不到区域 {sorted(unknown)}，可选 {sorted(groups)}")
        groups = groups.subset(args.group)
    if args.province:
        if args.province not in stations:
            raise ValueError("未找到省份，请使用站点名录中的简称，例如 湖北")
        stations = {args.province: stations[args.province]}
    provinces = sorted({p for members in groups.values() for p, _ in members}
                       if levels == ["cluster"] else stations)
    keys = [(y, p, pol) for y in years for pol in pollutants for p in provinces]
    full = (years == YEARS and tuple(pollutants) == POLLUTANTS and tuple(levels) == LEVELS
            and tuple(weights) == WEIGHTS and not args.province and not args.group_file
            and not args.group and tuple(station_rules) == STATION_RULES and tuple(trim_points) == TRIM_POINTS)
    name = "_".join(["-".join(map(str, years)) if years != YEARS else "all",
                     "-".join(pollutants), "-".join(levels), "-".join(weights), args.province or "all"])
    name += "_" + "-".join(station_rules) + "_" + "-".join(map(str, trim_points))
    if args.city_basis == "original":
        name += "_original"
    if args.group_file or args.group:
        name += "_" + sha256(json.dumps([sorted(groups), [digest(p) for p in group_file]]).encode()).hexdigest()[:10]
    default = root / "dual_baselines"
    out = (args.out or (default if full else root / "runs" / name)).resolve()
    protected = [data, HERE, *(root / directory for directory in dirs.values())]
    if out == root or out in root.parents or any(out == p or p in out.parents for p in protected):
        raise ValueError("请使用独立的报告目录")
    if not full and (out == default or default in out.parents):
        raise ValueError("部分运行请另存，避免覆盖全量报告")
    ensure_predictions(config, keys, matched, weather, args.refit, args.jobs, args.fast_lib)
    reference = root / dirs["Province_Baseline_Data"] / config["original_baseline"]
    use_reference = ("province" in levels and "station" in weights
                     and set(LEGACY_POLLUTANTS).intersection(pollutants) and reference.is_file())
    report(years, pollutants, levels, weights, stations, groups, matched, weather, cache, out, inputs,
           station_rules=station_rules, trim_points=trim_points, reference_file=reference if use_reference else None)


def main():
    parser = argparse.ArgumentParser(description="计算年度原始基线与随机森林去气象基线")
    parser.add_argument("--year", nargs="+", help="2020 至 2025 中的一年或多年，默认全部")
    parser.add_argument("--province", help="只计算该省的城市和省级结果，例如 湖北")
    parser.add_argument("--pollutant", "--pollutants", nargs="+", help="O3 PM2.5 PM10 SO2 NO2 CO，可多选")
    parser.add_argument("--level", "--levels", nargs="+", help="city province cluster，可多选")
    parser.add_argument("--weight", "--weights", nargs="+", help="station city，可多选，单个城市内按站均值")
    parser.add_argument("--group-file", type=Path, help="自定义城市群 CSV，省份、城市与站点名录对应")
    parser.add_argument("--group", nargs="+", help="仅汇总选定区域，可多选，例如 2023-汾渭平原")
    parser.add_argument("--list-groups", action="store_true", help="查看内置或自定义区域名称，无需研究数据")
    parser.add_argument("--city-basis", choices=("merged", "original"), default="merged",
                        help="merged 使用归并单元，original 仅按名录原始地名输出城市表")
    parser.add_argument("--station-rule", "--station-rules", nargs="+",
                        help="max_days 省内有效日数最多的站，all_valid 全部拟合站，可多选")
    parser.add_argument("--trim-points", nargs="+", help="累计 R² 不低于 0.95 的修尾门槛，5 或 10，可多选")
    parser.add_argument("--refit", action="store_true", help="生成缺失配对表和逐站 RF，已有完整结果核验后复用")
    parser.add_argument("--jobs", type=int, choices=range(1, 13), default=1, help="并发 R 任务数，每个任务 2 线程")
    parser.add_argument("--fast-lib", type=Path, help="可选的 rf_predict 动态库，须与 --refit 同用")
    parser.add_argument("--out", type=Path, help="另存报告的目录")
    parser.add_argument("--legacy", action="store_true", help="按旧版 01 的独立原始基线表复算 O3、PM25 省级结果")
    args = parser.parse_args()
    if args.province is not None and not args.province.isalpha():
        parser.error("请使用省份简称")
    if args.fast_lib and not args.refit:
        parser.error("--fast-lib 需要 --refit")
    if args.legacy:
        if (args.level or args.weight or args.group_file or args.group or args.list_groups or args.fast_lib
                or args.station_rule or args.trim_points or args.city_basis != "merged"):
            parser.error("--legacy 固定为省级、监测站等权，仅支持原 R 入口")
        years = choose(args.year, YEARS, "年份") if args.year else []
        pols = choose(args.pollutant, LEGACY_POLLUTANTS, "污染物") if args.pollutant else []
        if len(years) > 1 and years != YEARS:
            parser.error("--legacy 只支持单年或全部年份")
        run(years[0] if len(years) == 1 else None, args.province, pols[0] if len(pols) == 1 else None,
            args.refit, args.jobs, args.out)
    else:
        spatial(args)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
