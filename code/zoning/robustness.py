"""稳健性检验：城市级结论在换时段、换口径后有多少不变。

时段对比（看格局随时间的变化，不计入稳健性判断）
  单年 2023、2024、2025；前期 2020—2022 三年平均。
口径检验（计入"结论一致次数"）
  档界−1、档界+1：PM2.5 三条年均界线同时下移或上移 1 µg/m³。
  去气象年均：用去气象日序列的年均值代替去气象基线。
  主流程观测口径：观测评价值改用双基线流程的城市日序列（参与 RF 的站，有 1 小时即算日均）。
"""
import copy

import numpy as np
import pandas as pd

from .classify import UNKNOWN, classify_all
from .observed import COLUMNS, annual_stats
from .policy import compare

RANK = {"一级": 4, "二级": 3, "三级": 2, "关注": 1, "达标": 0}
TIERS = [*RANK, UNKNOWN]
CHECKS = ("档界-1", "档界+1", "去气象年均", "主流程观测口径")
LISTS = ("建议纳入重点", "转向臭氧", "降为一般管控")
CITY_KEYS = ["省份", "区域名称", "权重"]


def city_daily(run_dir, years, pollutants):
    frames = []
    for year in years:
        for pol in pollutants:
            d = pd.read_csv(run_dir / "dual_baselines/city/daily" / f"{year}_{pol}.csv", encoding="utf-8-sig")
            frames.append(d.assign(年份=year, 污染物=pol, 日期=pd.to_datetime(d["日期"])))
    return pd.concat(frames, ignore_index=True)


def with_normalized_mean(base, daily):
    """城市 PM2.5 的去气象基线换成去气象日序列年均；原本没有基线的年份保持空白。"""
    means = daily[daily["污染物"] == "PM25"].groupby(["年份", *CITY_KEYS])["去气象浓度"].mean()
    out = base.copy()
    rows = (out["空间尺度"] == "城市") & (out["污染物"] == "PM25") & (out["去气象基线"] != "")
    keys = list(zip(out.loc[rows, "年份"], out.loc[rows, "省份"], out.loc[rows, "区域名称"], out.loc[rows, "权重"]))
    out.loc[rows, "去气象基线"] = [means.get(k, np.nan) for k in keys]
    return out


def pipeline_observed(obs, daily, percentiles):
    """城市 PM2.5、O3 的观测评价值改由双基线流程的日序列计算，年度有效性规则不变。"""
    rows = []
    for (year, pol, prov, name, weight), g in daily.groupby(["年份", "污染物", *CITY_KEYS]):
        days = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        s = g.set_index("日期")
        series = s["观测浓度"].reindex(days).to_numpy(dtype=float)
        sites = s["站数"].reindex(days).fillna(0).to_numpy(dtype=int)
        unit = "µg/m³"
        rows.append([year, pol, unit, "城市", prov, name, weight,
                     *annual_stats(series, sites, days.month.to_numpy(), percentiles[pol])])
    new = pd.DataFrame(rows, columns=COLUMNS)
    replaced = (obs["空间尺度"] == "城市") & obs["污染物"].isin(new["污染物"].unique())
    return pd.concat([obs[~replaced], new], ignore_index=True)


def shifted(cfg, delta):
    out = copy.deepcopy(cfg)
    for key in ("old", "transition", "final"):
        out["annual"]["PM25"][key] += delta
    return out


def with_years(cfg, years, min_years):
    out = copy.deepcopy(cfg)
    out["years"], out["min_years"] = list(years), min_years
    return out


def variants(cfg, base, obs, run_dir):
    """(名称, 组别, 说明, 配置, 基线表, 观测表)。第一项为主方案。"""
    percentiles = {pol: spec["percentile"] for pol, spec in {**cfg["annual"], **cfg["percentile"]}.items()}
    daily = city_daily(run_dir, cfg["years"], ["PM25", "O3"])
    yield "主方案", "主方案", f"{cfg['years'][0]}—{cfg['years'][-1]} 三年平均", cfg, base, obs
    for year in cfg["years"]:
        yield f"单年{year}", "时段对比", f"只用 {year} 年", with_years(cfg, [year], 1), base, obs
    yield "前期2020—2022", "时段对比", "2020—2022 三年平均", with_years(cfg, [2020, 2021, 2022], 2), base, obs
    for delta in (-1, 1):
        yield f"档界{delta:+d}", "口径检验", f"PM2.5 三条年均界线各 {delta:+d} µg/m³", shifted(cfg, delta), base, obs
    yield "去气象年均", "口径检验", "去气象基线换成去气象日序列年均", cfg, with_normalized_mean(base, daily), obs
    yield ("主流程观测口径", "口径检验", "观测评价值改用双基线流程的城市日序列", cfg, base,
           pipeline_observed(obs, daily, percentiles))


def city_results(cfg, base, obs, regions):
    tiers, status, zones = classify_all(base, obs, cfg)
    cities = compare(zones[zones["空间尺度"] == "城市"], regions)
    return cities.set_index(["省份", "城市"])


def agreement(main, other, column, ordinal=False):
    both = main[column].isin(RANK if ordinal else main[column].unique()) & (main[column] != UNKNOWN)
    both &= other[column].reindex(main.index).ne(UNKNOWN) & other[column].reindex(main.index).notna()
    a, b = main.loc[both, column], other[column].reindex(main.index)[both]
    if not len(a):
        return np.nan, np.nan
    same = float((a == b).mean())
    if not ordinal:
        return same, np.nan
    return same, float((a.map(RANK) - b.map(RANK)).abs().le(1).mean())


def run_checks(cfg, base, obs, regions, run_dir):
    """返回 (汇总表, 逐城市表)。"""
    results, summary = {}, []
    for name, group, note, c, b, o in variants(cfg, base, obs, run_dir):
        results[name] = city_results(c, b, o, regions)
        cur, main = results[name], results["主方案"]
        same_tier, near_tier = agreement(main, cur, "PM25排放档", ordinal=True)
        row = {"方案": name, "组别": group, "说明": note}
        row.update({f"PM2.5{t}": int((cur["PM25排放档"] == t).sum()) for t in TIERS})
        row.update({"与主方案同档比例": same_tier, "相差不超过一档比例": near_tier,
                    "O3状态一致比例": agreement(main, cur, "O3状态")[0],
                    "对照结论一致比例": agreement(main, cur, "对照结论")[0]})
        for label in LISTS:
            kept = main.index[main["对照结论"] == label]
            row[f"{label}_保留"] = f"{int((cur['对照结论'].reindex(kept) == label).sum())}/{len(kept)}"
        summary.append(row)
    main = results["主方案"]
    table = main[["区域类型", "PM25排放档", "O3状态", "对照结论"]].rename(
        columns={"PM25排放档": "主方案_PM25排放档", "O3状态": "主方案_O3状态", "对照结论": "主方案_对照结论"})
    for name, cur in results.items():
        if name == "主方案":
            continue
        table[f"{name}_PM25排放档"] = cur["PM25排放档"].reindex(main.index)
        table[f"{name}_对照结论"] = cur["对照结论"].reindex(main.index)
    agree = sum((results[n]["对照结论"].reindex(main.index) == main["对照结论"]).astype(int) for n in CHECKS)
    table["口径检验结论一致次数"] = agree
    table["结论稳健性"] = np.where(main["对照结论"] == UNKNOWN, "",
                              np.where(agree == len(CHECKS), "稳健", "敏感"))
    return pd.DataFrame(summary), table.reset_index()
