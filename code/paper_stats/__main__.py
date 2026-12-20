"""论文结果 ①②③ 的统计：去气象效果、两种基线对比、对标国内外标准。

在 code/ 目录下运行：python -m paper_stats [--run <结果目录>] [--data-root <数据目录>]
需要先跑完双基线主流程和 python -m zoning。结果写入 <结果目录>/paper_stats/，图在其下的 figures/，不改动其他输出。
出图调用 R（paper_stats/figures.R），底图和公用部件与 zoning 相同。
"""
import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import yaml

from dataConvert import digest, publish
from init import HERE, RESULT, YEARS, data_root
from spatialBaseline import load_geography
from zoning import figures as zoning_figures

from . import figures, stats

PKG = Path(__file__).resolve().parent
OUT = "paper_stats"
POLLUTANTS = ["PM25", "O3", "PM10", "NO2", "SO2", "CO"]
CODE = [*(PKG / name for name in ("__main__.py", "stats.py", "standards.csv", "divisions.csv", "figures.py",
                                    "figures.R")), zoning_figures.PLOTKIT]
MIN_YEAR_DAYS = 324


def find_run(path=None):
    if path:
        run = Path(path).expanduser().resolve()
    else:
        runs = sorted(p.parent.parent for p in (RESULT / "final").glob("*/control_zones/run.json"))
        if len(runs) != 1:
            raise ValueError(f"result/final 下有 {len(runs)} 个跑完管控分区的结果，请用 --run 指定")
        run = runs[0]
    if not (run / "control_zones/run.json").is_file():
        raise ValueError(f"{run} 还没有跑 python -m zoning")
    return run


def read(path, **kw):
    return pd.read_csv(path, encoding="utf-8-sig", **kw)


def city_rows(t):
    t = t[t["空间尺度"] == "城市"].rename(columns={"区域名称": "城市"})
    return t


def load_daily(run):
    parts = []
    for pol in POLLUTANTS:
        for year in YEARS:
            t = read(run / f"dual_baselines/city/daily/{year}_{pol}.csv")
            t = t[t["权重"] == "监测站等权"].rename(columns={"区域名称": "城市"})
            t.insert(0, "年份", year)
            t.insert(0, "污染物", pol)
            parts.append(t[["污染物", "年份", "省份", "城市", "日期", "观测浓度", "去气象浓度"]])
    return pd.concat(parts, ignore_index=True)


def save(frame, path):
    out = frame.copy()
    floats = out.select_dtypes("float").columns
    out[floats] = out[floats].round(4)
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def run(run_dir=None, root=None):
    run_dir, root = find_run(run_dir), data_root(root)
    zoning_figures.basemap_path(root)   # 缺底图或缺 R 时在计算之前就报错
    zoning_figures.rscript()
    zones = run_dir / "control_zones"
    cfg = yaml.safe_load((PKG.parent / "zoning/config.yaml").read_text(encoding="utf-8"))
    main_years = [int(y) for y in cfg["years"]]
    min_years = int(cfg["min_years"])
    divisions = read(PKG / "divisions.csv")
    standards = read(PKG / "standards.csv")
    print(f"结果目录 {run_dir}", flush=True)

    tiers = city_rows(read(zones / "pm_tiers.csv"))
    status = city_rows(read(zones / "percentile_status.csv"))
    obs = read(zones / "observed_annual.csv")
    obs_city = city_rows(obs[obs["年度有效性"] == "满足"])
    monthly = read(zones / "observed_monthly.csv", dtype={"省份": str, "城市": str, "污染物": str})
    annual = city_rows(read(run_dir / "dual_baselines/city/annual.csv"))
    province = read(run_dir / "dual_baselines/province/annual.csv")
    rf = read(zones / "rf_performance.csv")
    unknown = set(annual["省份"]) - set(divisions["省份"])
    if unknown:
        raise ValueError(f"divisions.csv 缺少省份 {sorted(unknown)}")

    print("① 去气象效果：读入城市逐日观测和去气象浓度", flush=True)
    daily = load_daily(run_dir)
    dw_city = stats.deweather_city_year(daily)
    dw_summary = stats.deweather_summary(dw_city)
    all_years = rf[rf["年份"] == f"{YEARS[0]}—{YEARS[-1]}"]
    dw_summary = dw_summary.merge(all_years[["污染物", "测试集R2_中位数", "测试集R2_P25", "测试集R2_P75", "OOB_R2_中位数"]],
                                  on="污染物", how="left")
    dw_month = stats.weather_component_monthly(daily, divisions)

    print("② 两种基线对比", flush=True)
    main_obs = (obs_city[obs_city["年份"].isin(main_years)].groupby(["污染物", "省份", "城市"])["年均"]
                .agg(["mean", "size"]).reset_index())
    main_obs = main_obs[main_obs["size"] >= min_years].rename(columns={"mean": "观测年均"}).drop(columns="size")
    base_cols = ["污染物", "省份", "城市", "基线年数", "原始基线", "去气象基线"]
    city = pd.concat([tiers[base_cols], status[base_cols]], ignore_index=True)
    city = city.merge(main_obs, on=["污染物", "省份", "城市"], how="left")
    city = stats.add_relative(city).merge(divisions, on="省份", how="left")
    national = stats.baseline_national(city)
    by_division = stats.baseline_divisions(city, divisions)

    prov = province[(province["权重"] == "城市等权") & province["年份"].isin(main_years)]
    prov = prov.groupby(["污染物", "省份"])[["原始基线", "去气象基线"]].mean().reset_index()
    prov_obs = obs[(obs["空间尺度"] == "省级") & (obs["权重"] == "城市等权") & obs["年份"].isin(main_years)]
    prov_obs = prov_obs.groupby(["污染物", "省份"])["年均"].mean().rename("观测年均").reset_index()
    prov = stats.add_relative(prov.merge(prov_obs, on=["污染物", "省份"], how="left"))
    prov = prov.merge(divisions, on="省份", how="left").sort_values(["污染物", "相对差_pct"], ascending=[True, False])

    yearly_in = annual[["污染物", "年份", "省份", "城市", "原始基线", "去气象基线"]].merge(
        obs_city[["污染物", "年份", "省份", "城市", "年均"]].rename(columns={"年均": "观测年均"}),
        on=["污染物", "年份", "省份", "城市"], how="left")
    complete = yearly_in.dropna(subset=["原始基线", "去气象基线"]).groupby(["污染物", "省份", "城市"])["年份"].nunique()
    complete = complete[complete == len(YEARS)].reset_index()[["污染物", "省份", "城市"]]
    panel = yearly_in.merge(complete, on=["污染物", "省份", "城市"])
    yearly = stats.baseline_yearly(panel)
    trends = stats.baseline_trends(panel)
    trend_sum = stats.trend_summary(trends)

    print("③ 对标国内外标准", flush=True)
    o3_daily = daily[daily["污染物"] == "O3"]
    o3m = stats.o3_daily_metrics(o3_daily)
    o3m = o3m[o3m["日数"] >= MIN_YEAR_DAYS]
    peak = stats.o3_peak_season(monthly[monthly["污染物"] == "O3"])
    o3_year = o3m.merge(peak, on=["年份", "省份", "城市"], how="outer")
    cols = ["第90百分位数_日表", "第99百分位数", "第4高值", "第19高值", "超过120天数", "峰值季均值"]
    o3_main = o3_year[o3_year["年份"].isin(main_years)]
    o3_city = o3_main.groupby(["省份", "城市"])[cols].agg(lambda s: s.mean() if s.notna().sum() >= min_years
                                                         else np.nan).reset_index()
    o3_city["峰值季起始月_众数"] = o3_main.groupby(["省份", "城市"])["峰值季起始月"].agg(
        lambda s: s.mode().iloc[0] if s.notna().any() else np.nan).values
    o3_city = o3_city.merge(status[status["污染物"] == "O3"][["省份", "城市", "百分位值"]], on=["省份", "城市"],
                            how="left").rename(columns={"百分位值": "第90百分位数"})
    metrics = city.copy()
    metrics["年均值"] = metrics["观测年均"]
    o3_cols = {"第90百分位数": "MDA8 第 90 百分位数", "第99百分位数": "MDA8 第 99 百分位数",
               "峰值季均值": "峰值季 MDA8 均值", "第4高值": "MDA8 年第 4 高值", "第19高值": "MDA8 年第 19 高值"}
    o3_part = o3_city.rename(columns=o3_cols)[["省份", "城市", *o3_cols.values()]]
    o3_part.insert(0, "污染物", "O3")
    metrics = metrics.merge(o3_part, on=["污染物", "省份", "城市"], how="left")
    compare = stats.standard_classes(metrics, standards)
    pot = stats.potential(city)
    per_city = []
    for _, s in standards.iterrows():
        t = metrics[metrics["污染物"] == s["污染物"]]
        for basis in ["原始基线", "去气象基线"]:
            per_city.append(pd.DataFrame({
                "污染物": s["污染物"], "标准": s["标准"], "级别": s["级别"], "指标": s["指标"], "限值": s["限值"],
                "基线": basis, "省份": t["省份"].values, "城市": t["城市"].values,
                "观测指标": t[s["指标"]].values, "基线值": t[basis].values,
                "类别": [stats.judge(m, b, s["限值"]) for m, b in zip(t[s["指标"]], t[basis])]}))
    per_city = pd.concat(per_city, ignore_index=True)
    check = o3_city.dropna(subset=["第90百分位数", "第90百分位数_日表"])
    gap = (check["第90百分位数_日表"] - check["第90百分位数"]).abs()
    print(f"   O3 第 90 百分位数：日表与国标口径之差，中位数 {gap.median():.2f}，最大 {gap.max():.2f} µg/m³", flush=True)

    out = run_dir / OUT
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        tables = {
            "deweather_city_year.csv": dw_city, "deweather_summary.csv": dw_summary,
            "weather_component_monthly.csv": dw_month,
            "baseline_city.csv": city, "baseline_national.csv": national, "baseline_province.csv": prov,
            "baseline_divisions.csv": by_division, "baseline_yearly.csv": yearly,
            "baseline_trends.csv": trends, "baseline_trend_summary.csv": trend_sum,
            "o3_metrics_year.csv": o3_year, "o3_metrics_city.csv": o3_city,
            "standards_compare.csv": compare, "standards_city.csv": per_city, "potential.csv": pot,
        }
        staged = {name: save(frame, stage / name) for name, frame in tables.items()}
        print("出图", flush=True)
        stations, _ = load_geography(root / "stations/air_stations.csv", HERE / "city_aliases.csv",
                                     HERE / "city_groups.csv")
        pictures = figures.draw(stage, stations, root / "stations/air_stations.csv", root,
                                stage / "figures", stage / "work")
        info = {
            "说明": "论文结果 ①②③ 的统计，见 code/paper_stats/README.md",
            "主时段": main_years, "逐年分析": f"{YEARS[0]}—{YEARS[-1]}，只用六年基线都有的城市",
            "O3第90百分位数_日表与国标口径之差": {"中位数": round(float(gap.median()), 3),
                                          "最大": round(float(gap.max()), 3)},
            "代码": {p.name: digest(p) for p in CODE},
            "输入": {str(p.relative_to(run_dir)).replace("\\", "/"): digest(p) for p in [
                zones / "pm_tiers.csv", zones / "percentile_status.csv", zones / "observed_annual.csv",
                zones / "observed_monthly.csv", zones / "rf_performance.csv",
                run_dir / "dual_baselines/city/annual.csv", run_dir / "dual_baselines/province/annual.csv"]},
            "输出": {name: digest(path) for name, path in staged.items()},
            "图": {name: digest(path) for name, path in pictures.items() if name.endswith(".png")},
        }
        (stage / "run.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / "figures").mkdir(exist_ok=True)
        for name, path in pictures.items():
            publish(path, out / "figures" / name)
        for name in [*tables, "run.json"]:
            publish(stage / name, out / name)
    print(f"完成，结果在 {out}", flush=True)


def arguments():
    parser = argparse.ArgumentParser(description="论文结果 ①②③ 的统计")
    parser.add_argument("--run", type=Path, help="结果目录，即 result/final/<摘要>")
    parser.add_argument("--data-root", type=Path, help="数据目录，默认为 code 旁边的 data/；出图要用其中的站点表和底图")
    return parser.parse_args()


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")   # 输出重定向到 GBK 文件时，µ、³ 等字符不致中断运行
    args = arguments()
    try:
        run(args.run, args.data_root)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
