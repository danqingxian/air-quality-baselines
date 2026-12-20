"""重点管控区识别：观测评价值 → 排放档、底子档 → O3、CO 达标 → PM2.5–O3 协同分区 → 对照国家重点区域
→ 稳健性检验 → 区域差异化分析 → 随机森林模型表现汇总 → 出图。

在 code/ 目录下运行：python -m zoning [--run <结果目录>] [--data-root <数据目录>] [--jobs 6]
结果写入 <结果目录>/control_zones/，图（PNG 和 PDF）在其中的 figures/，不改动双基线结果。
出图调用 R（zoning/figures.R），底图为 data/basemap/china_basemap.gpkg，由 zoning/basemap.R 生成。
"""
import argparse
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import yaml

from dataConvert import digest, publish
from init import DAILY_FILES, HERE, RESULT, YEARS, data_root
from spatialBaseline import load_geography

from . import classify, figures, observed, performance, policy, regional, robustness

PKG = Path(__file__).resolve().parent
OUT = "control_zones"
CODE = [PKG / name for name in ("__main__.py", "observed.py", "classify.py", "policy.py", "robustness.py",
                                "regional.py", "performance.py", "figures.py", "figures.R", "plotkit.R", "basemap.R",
                                "config.yaml", "policy_regions.csv", "regions_2026.csv")]
OBSERVED_CODE = [PKG / "observed.py", HERE / "quality.py", HERE / "spatialBaseline.py",
                 HERE / "init.py", HERE / "city_aliases.csv", HERE / "city_groups.csv"]
OBSERVED_NUMERIC = ["年均", "百分位", "百分位值", "有效天数", "月最少有效天数", "最少日站数", "最多日站数"]
LEVELS = {"城市": 0, "省级": 1, "区域": 2}
WEIGHTS = {"监测站等权": 0, "城市等权": 1}


def load_config(path=PKG / "config.yaml"):
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    years = [int(y) for y in cfg["years"]]
    if not years or set(years) - set(YEARS) or not 1 <= int(cfg["min_years"]) <= len(years):
        raise ValueError("config.yaml 的 years 或 min_years 不合理")
    fields = {"old", "transition", "final", "daily_transition", "daily_final", "percentile"}
    for pol, lim in cfg["annual"].items():
        if set(lim) != fields or not lim["old"] >= lim["transition"] >= lim["final"] > 0:
            raise ValueError(f"config.yaml 中 {pol} 的限值不完整或顺序不对")
    for pol, spec in cfg["percentile"].items():
        if set(spec) != {"limit", "percentile"}:
            raise ValueError(f"config.yaml 中 {pol} 应只有 limit 和 percentile")
    if "PM25" not in cfg["annual"] or "O3" not in cfg["percentile"] or set(cfg["annual"]) & set(cfg["percentile"]):
        raise ValueError("config.yaml 需要 PM25 在 annual、O3 在 percentile，且不能重复")
    cfg["years"] = years
    return cfg


def find_run(path=None):
    if path:
        run = Path(path).expanduser().resolve()
    else:
        runs = sorted(p.parent.parent for p in (RESULT / "final").glob("*/dual_baselines/run.json"))
        if len(runs) != 1:
            raise ValueError(f"result/final 下有 {len(runs)} 个完整的双基线结果，请用 --run 指定")
        run = runs[0]
    if not (run / "dual_baselines/run.json").is_file() or not (run / "inputs.json").is_file():
        raise ValueError(f"{run} 不是完整的双基线结果目录")
    return run


def check_inputs(run, root, pollutants):
    """观测评价值读取的每个文件都必须与该次双基线运行的输入一致。"""
    manifest = json.loads((run / "inputs.json").read_text(encoding="utf-8"))["inputs"]
    files = ["stations/air_stations.csv"]
    for year in YEARS:
        files.append(f"hourly/china_sites_{year}.zip")
        files += [DAILY_FILES[pol].format(y=year) for pol in pollutants]
    for rel in files:
        if manifest.get(rel) != digest(root / rel):
            raise ValueError(f"{rel} 与该次运行记录的输入不一致")


def read_table(path, numeric=()):
    t = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    t["年份"] = t["年份"].astype(int)
    for col in numeric:
        t[col] = pd.to_numeric(t[col], errors="coerce")
    return t


def save_frame(frame, path):
    out = frame.copy()
    floats = out.select_dtypes("float").columns
    out[floats] = out[floats].round(4)
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def ordered(frame, pollutants):
    rank = {pol: i for i, pol in enumerate(pollutants)}
    keys = [frame["污染物"].map(rank) if "污染物" in frame else None, frame["空间尺度"].map(LEVELS),
            frame["省份"], frame["区域名称"], frame["权重"].map(WEIGHTS)]
    order = pd.DataFrame({i: k for i, k in enumerate(keys) if k is not None})
    return frame.loc[order.sort_values(list(order.columns)).index].reset_index(drop=True)


def run(run_dir=None, root=None, jobs=6):
    cfg = load_config()
    run_dir, root = find_run(run_dir), data_root(root)
    basemap = figures.basemap_path(root)   # 缺底图或缺 R 时在耗时计算之前就报错
    figures.rscript()
    annual, percentile = cfg["annual"], cfg["percentile"]
    pollutants = [*annual, *percentile]
    percentiles = {pol: spec["percentile"] for pol, spec in {**annual, **percentile}.items()}
    daily_limits = {**{pol: (lim["daily_transition"], lim["daily_final"]) for pol, lim in annual.items()},
                    **{pol: (spec["limit"], spec["limit"]) for pol, spec in percentile.items()}}
    out = run_dir / OUT
    out.mkdir(exist_ok=True)
    print(f"双基线结果 {run_dir}\n输出目录 {out}", flush=True)

    # 观测评价值最耗时（逐日读小时包），签名不变时直接复用。
    sig = hashlib.sha256(json.dumps({
        "inputs": digest(run_dir / "inputs.json"),
        "code": {p.name: digest(p) for p in OBSERVED_CODE},
        "o3_limit": percentile["O3"]["limit"], "percentiles": percentiles, "daily_limits": daily_limits,
    }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    obs_path, month_path, meta_path = out / "observed_annual.csv", out / "observed_monthly.csv", out / "run.json"
    reuse = False
    if obs_path.is_file() and month_path.is_file() and meta_path.is_file():
        old = json.loads(meta_path.read_text(encoding="utf-8")).get("观测评价值", {})
        reuse = (old.get("签名") == sig and old.get("SHA256") == digest(obs_path)
                 and old.get("逐月SHA256") == digest(month_path))

    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        staged = {}
        if reuse:
            print("观测评价值签名一致，直接复用", flush=True)
        else:
            print("核对数据与该次运行的输入一致", flush=True)
            check_inputs(run_dir, root, pollutants)
            print(f"按国标有效性计算观测评价值，{YEARS[0]}—{YEARS[-1]} 年，并发 {jobs}", flush=True)
            with ProcessPoolExecutor(max_workers=max(1, min(jobs, len(YEARS)))) as pool:
                table, monthly = observed.observe(root, YEARS, pollutants, percentile["O3"]["limit"],
                                                  percentiles, daily_limits, pool)
            staged["observed_annual.csv"] = save_frame(ordered(table, pollutants), stage / "observed_annual.csv")
            staged["observed_monthly.csv"] = save_frame(monthly, stage / "observed_monthly.csv")
        obs = read_table(staged.get("observed_annual.csv", obs_path), OBSERVED_NUMERIC)

        base = pd.concat([read_table(run_dir / "dual_baselines" / level / "annual.csv")
                          for level in ("city", "province", "cluster")], ignore_index=True)
        tiers, status, zones = classify.classify_all(base, obs, cfg)

        stations, groups = load_geography(root / "stations/air_stations.csv",
                                          HERE / "city_aliases.csv", HERE / "city_groups.csv")
        known = {(p, c) for p, sites in stations.items() for c in sites.values()}
        regions = policy.load_regions(PKG / "policy_regions.csv", known)
        listed = {name: set(zip(t["省份"], t["城市"])) for name, t in regions.groupby("区域")}
        if listed != {name: set(members) for name, members in groups.items()}:
            raise ValueError("zoning/policy_regions.csv 与 city_groups.csv 的区域名单不一致，城市群基线须覆盖全部政策区域")
        cities = policy.compare(zones[zones["空间尺度"] == "城市"], regions)

        head = ["污染物", "单位", *classify.KEYS]
        tier_cols = head + ["基线年数", "原始基线", "去气象基线", "观测年数", "观测年均", "百分位", "百分位值",
                            "排放档", "底子档", "管控类型", "需降比例_过渡值", "需降比例_最终值",
                            "观测达过渡值", "观测达最终值", "提示"]
        status_cols = head + ["基线年数", "原始基线", "去气象基线", "观测年数", "百分位", "百分位值",
                              "单年最高百分位值", "限值", "状态", "峰值增量", "提示"]
        staged["pm_tiers.csv"] = save_frame(ordered(tiers[tier_cols], pollutants), stage / "pm_tiers.csv")
        staged["percentile_status.csv"] = save_frame(ordered(status[status_cols], pollutants),
                                                     stage / "percentile_status.csv")
        staged["synergy.csv"] = save_frame(ordered(zones, pollutants), stage / "synergy.csv")
        staged["policy_cities.csv"] = save_frame(cities, stage / "policy_cities.csv")
        staged["policy_summary.csv"] = save_frame(policy.summary(cities), stage / "policy_summary.csv")

        print("稳健性检验：换时段、换档界、换去气象口径、换观测口径", flush=True)
        checks, stability = robustness.run_checks(cfg, base, obs, regions, run_dir)
        staged["robustness_summary.csv"] = save_frame(checks, stage / "robustness_summary.csv")
        staged["robustness_cities.csv"] = save_frame(stability, stage / "robustness_cities.csv")

        print("区域差异化分析：现状、双基线差、季节、分类、两套政策分区对照", flush=True)
        regions_2026 = regional.load_2026(PKG / "regions_2026.csv", regions, known)
        monthly = pd.read_csv(staged.get("observed_monthly.csv", month_path), encoding="utf-8-sig",
                              dtype={"省份": str, "城市": str, "污染物": str})
        prof, months, members = regional.analyze(cities, tiers, status, zones, stability, monthly,
                                                 regions, regions_2026, cfg)
        staged["region_profile.csv"] = save_frame(prof, stage / "region_profile.csv")
        staged["region_monthly.csv"] = save_frame(months, stage / "region_monthly.csv")
        staged["region_members.csv"] = save_frame(members, stage / "region_members.csv")

        print("随机森林模型表现：汇总各站各年的测试集和袋外 R2", flush=True)
        rf, n_models = performance.rf_performance(run_dir, pollutants)
        staged["rf_performance.csv"] = save_frame(rf, stage / "rf_performance.csv")

        print("出图", flush=True)
        counts = {"air_stations": sum(len(sites) for sites in stations.values()),
                  "met_stations": figures.met_station_count(root / "stations/met_stations.csv"),
                  "models": n_models, "cities": int(len(cities)), "years": f"{YEARS[0]}—{YEARS[-1]}"}
        pictures = figures.draw(stage, stations, root / "stations/air_stations.csv", root,
                                PKG / "policy_regions.csv", annual["PM25"], cfg["years"], counts,
                                stage / "figures", stage / "figure_inputs")

        info = {
            "双基线结果": run_dir.name,
            "主时段": cfg["years"], "最少年数": int(cfg["min_years"]),
            "限值": {"annual": annual, "percentile": percentile},
            "观测评价值": {
                "签名": sig, "年份": list(YEARS),
                "SHA256": digest(staged.get("observed_annual.csv", obs_path)),
                "逐月SHA256": digest(staged.get("observed_monthly.csv", month_path)),
                "规则": "GB 3095-2026 表 4 站日有效；HJ 663 百分位；年度有效为全年≥324天且每月≥27天（二月≥25天）",
            },
            "政策区域城市数": regions.groupby("区域").size().to_dict(),
            "代码SHA256": {p.name: digest(p) for p in CODE},
            "图": {"底图": f"{basemap.name}（1:100 万公众版基础地理信息数据 2021）",
                  "底图SHA256": digest(basemap),
                  "SHA256": {name: digest(path) for name, path in pictures.items()}},
            "输出": {name: {"行数": int(len(pd.read_csv(path, usecols=[0]))), "SHA256": digest(path)}
                     for name, path in {"observed_annual.csv": obs_path, "observed_monthly.csv": month_path,
                                        **staged}.items()},
        }
        meta = stage / "run.json"
        meta.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for name, path in staged.items():
            publish(path, out / name)
        (out / "figures").mkdir(exist_ok=True)
        for name, path in pictures.items():
            publish(path, out / "figures" / name)
        for old in (out / "figures").glob("*"):   # 旧版本留下、这次没有生成的图
            if old.suffix in (".png", ".pdf") and old.name not in pictures:
                old.unlink()
        publish(meta, meta_path)

    city = tiers[(tiers["污染物"] == "PM25") & (tiers["空间尺度"] == "城市")]
    print("城市 PM2.5 排放档", city["排放档"].value_counts().to_dict())
    o3 = status[(status["污染物"] == "O3") & (status["空间尺度"] == "城市")]
    print("城市 O3 状态", o3["状态"].value_counts().to_dict())
    print("城市协同分区", cities["协同分区"].value_counts().to_dict())
    print("对照结论", cities["对照结论"].value_counts().to_dict())
    print("结论稳健性", stability["结论稳健性"].value_counts().to_dict())
    print(f"结果在 {out}")
    return out


def arguments():
    parser = argparse.ArgumentParser(description="重点管控区识别。默认读取 result/final 下唯一的双基线结果和旁边的 data/")
    parser.add_argument("--run", type=Path, help="双基线结果目录，即 result/final/<摘要>")
    parser.add_argument("--data-root", type=Path, help="数据目录，默认为 code 旁边的 data/")
    parser.add_argument("--jobs", type=int, default=6, help="计算观测评价值时按年份并发")
    return parser.parse_args()


if __name__ == "__main__":
    args = arguments()
    try:
        run(args.run, args.data_root, args.jobs)
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        sys.exit(f"运行失败。{exc}")
