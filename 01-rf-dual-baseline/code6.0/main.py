"""省级污染物双基线分析。路径由同目录的 config.yaml 指定。"""
import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from init import get_data_paths, load_config
from dataConvert import YEARS, POLLUTANTS, digest, raw_table, read_stations, save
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


def main():
    parser = argparse.ArgumentParser(description="计算原始基线与随机森林去气象基线的相对变化")
    parser.add_argument("--year", type=int, choices=YEARS)
    parser.add_argument("--province", help="省份简称，例如 湖北")
    parser.add_argument("--pollutant", choices=POLLUTANTS)
    parser.add_argument("--refit", action="store_true", help="从配对表调用 R 训练随机森林，支持断点续跑")
    parser.add_argument("--jobs", type=int, choices=range(1, 7), default=1, help="并发训练任务数，每个任务使用 2 个 R 线程")
    parser.add_argument("--out", type=Path, help="另存报告的目录，默认按 config.yaml 输出")
    args = parser.parse_args()
    if args.province is not None and not args.province.isalpha():
        parser.error("请使用省份简称")
    run(**vars(args))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
