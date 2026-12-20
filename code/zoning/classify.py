"""三年平均与分类规则。只做表格计算，不读写文件。

排放档（看去气象基线，决定要不要管、多急）
  一级：> 旧标准年均（PM2.5 为 35）；二级：> 过渡值（30）；三级：> 最终值（25）；
  其余看观测：观测年均 > 最终值或日均百分位 > 最终日均限值为"关注"，否则"达标"。
  旧标准等于过渡值的污染物（NO2、SO2）没有二级。
底子档（看原始基线，决定怎么管）
  > 过渡值为"超过渡值"（难达标）；> 最终值为"超最终值"（常年型）；否则"达标"（时段型）。
O3、CO
  三年平均百分位值 > 限值为"超标"；三年平均未超但某一年超过为"波动超标"；否则"达标"。
"""
from collections import defaultdict

import numpy as np
import pandas as pd

KEYS = ["空间尺度", "省份", "区域名称", "权重"]
KEY_TIERS = ("一级", "二级")       # 过渡期内就要攻坚
CONTROL_TIERS = ("一级", "二级", "三级")
PROBLEM = ("超标", "波动超标")
MODE = {"达标": "时段型", "超最终值": "常年型", "超过渡值": "难达标"}
UNKNOWN = "无法分类"


def three_year(baselines, observed, years, min_years):
    """同一污染物的逐年基线表和观测表 → 每个单元的多年平均。不足 min_years 年的一侧记为缺失。"""
    b = baselines.loc[baselines["年份"].isin(years)].copy()
    for col in ("原始基线", "去气象基线"):
        b[col] = pd.to_numeric(b[col], errors="coerce")
    ok = b.loc[b["原始基线"].notna() & b["去气象基线"].notna()]
    base = ok.groupby(KEYS).agg(基线年数=("年份", "nunique"), 原始基线=("原始基线", "mean"),
                                去气象基线=("去气象基线", "mean"))
    o = observed.loc[observed["年份"].isin(years)]
    good = o.loc[o["年度有效性"] == "满足"]
    obs = good.groupby(KEYS).agg(观测年数=("年份", "nunique"), 观测年均=("年均", "mean"),
                                 百分位值=("百分位值", "mean"), 单年最高百分位值=("百分位值", "max"))
    units = pd.concat([b[KEYS], o[KEYS]]).drop_duplicates().set_index(KEYS).index
    t = pd.DataFrame(index=units).join(base).join(obs)
    for col in ("基线年数", "观测年数"):
        t[col] = t[col].fillna(0).astype(int)
    t.loc[t["基线年数"] < min_years, ["原始基线", "去气象基线"]] = np.nan
    t.loc[t["观测年数"] < min_years, ["观测年均", "百分位值", "单年最高百分位值"]] = np.nan
    notes = defaultdict(list)
    for key, n in t["基线年数"].items():
        if n < min_years:
            notes[key].append(f"基线仅{n}年")
    thin = b.loc[b["核查提示"].str.contains("基线日数不足10天", na=False)]
    for key, ys in thin.groupby(KEYS)["年份"]:
        notes[key].append("基线日数不足10天：" + "、".join(map(str, sorted(ys))))
    for key, ys in o.loc[o["年度有效性"] != "满足"].groupby(KEYS)["年份"]:
        notes[key].append("观测年度有效性不足：" + "、".join(map(str, sorted(ys))))
    t["提示"] = ["；".join(notes.get(key, [])) for key in t.index]
    return t.reset_index().sort_values(KEYS, ignore_index=True)


def emission_tier(dw, obs_mean, obs_value, lim):
    if not np.isfinite(dw):
        return UNKNOWN
    if dw > lim["old"]:
        return "一级"
    if dw > lim["transition"]:
        return "二级"
    if dw > lim["final"]:
        return "三级"
    if not (np.isfinite(obs_mean) and np.isfinite(obs_value)):
        return UNKNOWN
    return "关注" if obs_mean > lim["final"] or obs_value > lim["daily_final"] else "达标"


def floor_tier(raw, lim):
    if not np.isfinite(raw):
        return ""
    if raw > lim["transition"]:
        return "超过渡值"
    if raw > lim["final"]:
        return "超最终值"
    return "达标"


def attains(mean, value, annual, daily):
    if not (np.isfinite(mean) and np.isfinite(value)):
        return ""
    return "是" if mean <= annual and value <= daily else "否"


def classify_annual(t, lim):
    t = t.copy()
    t["排放档"] = [emission_tier(*v, lim) for v in zip(t["去气象基线"], t["观测年均"], t["百分位值"])]
    t["底子档"] = [floor_tier(v, lim) for v in t["原始基线"]]
    t["管控类型"] = [f"{e}·{MODE[f]}" if e in CONTROL_TIERS and f else e
                     for e, f in zip(t["排放档"], t["底子档"])]
    for label, stage in (("过渡值", "transition"), ("最终值", "final")):
        limit = lim[stage]
        t[f"需降比例_{label}"] = ((t["去气象基线"] - limit) / t["去气象基线"]).clip(lower=0)
        t[f"观测达{label}"] = [attains(m, v, limit, lim[f"daily_{stage}"])
                              for m, v in zip(t["观测年均"], t["百分位值"])]
    return t


def percentile_status(value, highest, limit):
    if not np.isfinite(value):
        return UNKNOWN
    if value > limit:
        return "超标"
    return "波动超标" if highest > limit else "达标"


def classify_percentile(t, spec):
    t = t.copy()
    t["状态"] = [percentile_status(v, h, spec["limit"]) for v, h in zip(t["百分位值"], t["单年最高百分位值"])]
    t["峰值增量"] = t["百分位值"] - t["原始基线"]
    return t


def synergy_zone(tier, status):
    if tier in (UNKNOWN, "") or status in (UNKNOWN, ""):
        return UNKNOWN
    pm, o3 = tier in KEY_TIERS, status in PROBLEM
    if pm and o3:
        return "协同管控区"
    if pm:
        return "PM2.5主导区"
    return "O3主导区" if o3 else "巩固区"


def classify_all(base, obs, cfg):
    """全部污染物分类。base、obs 为逐年基线表和观测表；返回 (年均类分档, 百分位类状态, 协同分区)。"""
    years, min_years = cfg["years"], int(cfg["min_years"])
    tiers, status = [], []
    for pol, lim in cfg["annual"].items():
        t = three_year(base[base["污染物"] == pol], obs[obs["污染物"] == pol], years, min_years)
        tiers.append(classify_annual(t, lim).assign(污染物=pol, 单位="µg/m³", 百分位=lim["percentile"]))
    for pol, spec in cfg["percentile"].items():
        t = three_year(base[base["污染物"] == pol], obs[obs["污染物"] == pol], years, min_years)
        status.append(classify_percentile(t, spec).assign(
            污染物=pol, 单位="mg/m³" if pol == "CO" else "µg/m³", 百分位=spec["percentile"], 限值=spec["limit"]))
    tiers, status = pd.concat(tiers, ignore_index=True), pd.concat(status, ignore_index=True)
    zones = synergy(tiers[tiers["污染物"] == "PM25"], status[status["污染物"] == "O3"])
    return tiers, status, zones


def synergy(pm25, o3):
    """PM2.5 排放档 × O3 状态 → 协同分区。两表按单元外连接，缺一侧为无法分类。"""
    left = pm25[KEYS + ["排放档", "底子档", "管控类型"]].rename(
        columns={"排放档": "PM25排放档", "底子档": "PM25底子档", "管控类型": "PM25管控类型"})
    right = o3[KEYS + ["状态", "百分位值", "峰值增量"]].rename(
        columns={"状态": "O3状态", "百分位值": "O3百分位值", "峰值增量": "O3峰值增量"})
    t = left.merge(right, on=KEYS, how="outer")
    for col in ("PM25排放档", "PM25底子档", "PM25管控类型", "O3状态"):
        t[col] = t[col].fillna("")
    t["协同分区"] = [synergy_zone(a, b) for a, b in zip(t["PM25排放档"], t["O3状态"])]
    return t.sort_values(KEYS, ignore_index=True)
