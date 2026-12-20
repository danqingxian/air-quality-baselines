"""区域差异化管控分析：把城市级结果汇总到政策区域，按"现状 → 成因 → 季节 → 分类 → 对照"组织。

做法沿用文献中的常规框架，依据见 人工复核/文献调研_区域差异化管控.md：
  现状    区域级三值（原始基线、去气象基线、观测年均）与限值的差距、所需削减比例、区内各档城市构成
          （Jin et al. 2022；刘莹等；Wang R. et al. 2026）。
  波动    双基线差 = 去气象基线 − 原始基线，表示年内天气和季节波动能把"干净日子"压低多少。
          随机森林逐站逐年建模、只在同一年内重抽样气象，去气象序列不含年际气象差异，
          所以不做 Zhai et al. 2019 那样的逐年气象贡献拆分。
  季节    国标有效日的逐月超标城市日占比。PM2.5 日均超过渡限值（60）、O3 日最大 8 小时超 160 记为超标；
          PM2.5 看秋冬季（10—3 月，秋冬季攻坚口径），O3 看 4—9 月（Niu et al. 2023；Xue et al. 2026）。
          另给覆盖八成超标天数的最短连续月份，作为超标集中时段。
  分类    区域级结果沿用城市的同一套规则（排放档、底子档、O3 状态、协同分区），不另立规则；
          区内各类城市的构成反映区内差异（Yan H. et al. 2020）。
  对照    2023 年行动计划分区和"十五五"分区（生态环境部 2026 年 2 月例行发布会）。
分组
  2023 年计划的 8 个区域（policy_regions.csv）；"十五五"新提出的海峡西岸、海南（regions_2026.csv）；
  不在 2023 年 8 个区域里的其他城市；全国。只有 8 个区域有区域级双基线，其余分组的区域值取城市均值。
"""
import numpy as np
import pandas as pd

from . import classify
from .policy import OUTSIDE

TIERS = ["一级", "二级", "三级", "关注", "达标", classify.UNKNOWN]
ZONES = ["协同管控区", "PM2.5主导区", "O3主导区", "巩固区", classify.UNKNOWN]
COLD = (10, 11, 12, 1, 2, 3)        # 秋冬季
WARM = (4, 5, 6, 7, 8, 9)           # O3 季
SHARE = 0.8                         # 超标集中时段覆盖的超标天数比例
RARE = 1.0                          # 超标城市日占比低于 1% 时不给集中时段
OTHER, NATION = "其他城市", "全国"
NEW_TYPES = ("重点区域", "对标重点区域", "先行区")
ORDER_2026 = {"重点区域": 0, "对标重点区域": 1, "先行区": 2}


def load_2026(path, regions_2023, known):
    """读取"十五五"分区名单。与 2023 年同名的区域，城市名单必须完全一致。"""
    t = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if list(t.columns) != ["区域", "类型", "省份", "城市"] or not t["类型"].isin(NEW_TYPES).all():
        raise ValueError(f"{path.name} 列名应为 区域,类型,省份,城市，类型只能是 {'、'.join(NEW_TYPES)}")
    if t.duplicated(["区域", "省份", "城市"]).any():
        raise ValueError(f"{path.name} 有重复行")
    unknown = sorted(set(zip(t["省份"], t["城市"])) - set(known))
    if unknown:
        raise ValueError(f"{path.name} 的城市不在站点名录中 {unknown}")
    old = {n: set(zip(g["省份"], g["城市"])) for n, g in regions_2023.groupby("区域")}
    for name, g in t.groupby("区域"):
        if name in old and set(zip(g["省份"], g["城市"])) != old[name]:
            raise ValueError(f"{path.name} 中 {name} 的城市与 policy_regions.csv 不一致")
    return t


def build_groups(cities, regions_2023, regions_2026):
    """返回 (分组成员长表, 分组说明表)。分组说明含 2023 年类型、"十五五"类型和排列顺序。"""
    everyone = set(zip(cities["省份"], cities["城市"]))
    members, meta = [], {}
    kind_2023 = regions_2023.groupby("区域")["类型"].first().to_dict()
    kind_2026 = regions_2026.groupby("区域")["类型"].first().to_dict()
    for source in (regions_2026, regions_2023):
        for name, g in source.groupby("区域", sort=False):
            if name not in meta:
                meta[name] = (kind_2023.get(name, "—"), kind_2026.get(name, "未单列"))
                members += [(name, p, c) for p, c in zip(g["省份"], g["城市"])]
    listed = set(zip(regions_2023["省份"], regions_2023["城市"]))
    members += [(OTHER, p, c) for p, c in sorted(everyone - listed)]
    members += [(NATION, p, c) for p, c in sorted(everyone)]
    meta[OTHER] = (OUTSIDE, "—")
    meta[NATION] = ("—", "—")
    info = pd.DataFrame([(n, a, b) for n, (a, b) in meta.items()], columns=["分组", "2023年类型", "十五五类型"])
    rank = [ORDER_2026.get(b, 3 if n not in (OTHER, NATION) else 4 + (n == NATION))
            for n, b in zip(info["分组"], info["十五五类型"])]
    info = info.assign(_r=rank).sort_values("_r", kind="stable").drop(columns="_r").reset_index(drop=True)
    info["顺序"] = range(1, len(info) + 1)
    t = pd.DataFrame(members, columns=["分组", "省份", "城市"])
    return t, info


def peak_window(counts, share=SHARE):
    """12 个月的超标天数 → 覆盖至少 share 的最短连续月份（可跨年）。等长时取覆盖最多的。无超标返回 None。"""
    counts = np.asarray(counts, float)
    total = counts.sum()
    if total <= 0:
        return None
    for length in range(1, 13):
        best = None
        for start in range(12):
            cover = counts[[(start + i) % 12 for i in range(length)]].sum() / total
            if cover >= share - 1e-9 and (best is None or cover > best[1] + 1e-12):
                best = (start, cover)
        if best:
            first = best[0] + 1
            return first, (best[0] + length - 1) % 12 + 1, best[1]
    return None


def window_label(window):
    if window is None:
        return "无超标"
    a, b, _ = window
    return f"{a}月" if a == b else f"{a}—{b}月"


def region_monthly(monthly, groups, years):
    """分组 × 污染物 × 月：有效城市日、超标城市日、超标率，以及城市等权的月均（主时段各年平均）。"""
    m = monthly[monthly["年份"].isin(years)].merge(groups, on=["省份", "城市"])
    sums = m.groupby(["分组", "污染物", "月"])[["有效天数", "超标天数_过渡值", "超标天数_最终值"]].sum()
    city = m.groupby(["分组", "污染物", "省份", "城市", "月"])["月均"].mean()
    mean = city.groupby(["分组", "污染物", "月"]).mean()
    t = sums.join(mean).reset_index().rename(columns={"有效天数": "有效城市日", "超标天数_过渡值": "超标城市日",
                                                      "超标天数_最终值": "超标城市日_最终值"})
    with np.errstate(invalid="ignore", divide="ignore"):
        t["超标率_pct"] = 100 * t["超标城市日"] / t["有效城市日"]
        t["超标率_最终值_pct"] = 100 * t["超标城市日_最终值"] / t["有效城市日"]
    cols = ["分组", "污染物", "月", "有效城市日", "超标城市日", "超标率_pct", "超标城市日_最终值",
            "超标率_最终值_pct", "月均"]
    return t[cols]


def city_table(tiers, status, cities, stability):
    """每个城市一行：PM2.5 三值与分类、需降比例、O3 百分位值与状态、协同分区、结论稳健性。"""
    pm = tiers[(tiers["污染物"] == "PM25") & (tiers["空间尺度"] == "城市")]
    pm = pm[["省份", "区域名称", "原始基线", "去气象基线", "观测年均", "百分位值", "需降比例_过渡值", "需降比例_最终值"]]
    o3 = status[(status["污染物"] == "O3") & (status["空间尺度"] == "城市")][["省份", "区域名称", "单年最高百分位值"]]
    t = cities.rename(columns={"城市": "区域名称"}).merge(pm, on=["省份", "区域名称"], how="left")
    t = t.merge(o3, on=["省份", "区域名称"], how="left")
    stable = stability[["省份", "城市", "结论稳健性"]].rename(columns={"城市": "区域名称"})
    t = t.merge(stable, on=["省份", "区域名称"], how="left")
    return t.rename(columns={"区域名称": "城市"})


def region_level(tiers, status, zones, name):
    """8 个区域的区域级结果（城市等权）。其余分组返回 None。"""
    key = lambda t: (t["空间尺度"] == "区域") & (t["区域名称"] == name) & (t["权重"] == "城市等权")
    pm = tiers[key(tiers) & (tiers["污染物"] == "PM25")]
    if pm.empty:
        return None
    o3 = status[key(status) & (status["污染物"] == "O3")]
    z = zones[key(zones)]
    r = pm.iloc[0]
    return {"原始基线": r["原始基线"], "去气象基线": r["去气象基线"], "观测年均": r["观测年均"],
            "排放档": r["排放档"], "底子档": r["底子档"],
            "需降比例_过渡值": r["需降比例_过渡值"], "需降比例_最终值": r["需降比例_最终值"],
            "O3百分位值": o3.iloc[0]["百分位值"] if len(o3) else np.nan,
            "O3状态": o3.iloc[0]["状态"] if len(o3) else classify.UNKNOWN,
            "协同分区": z.iloc[0]["协同分区"] if len(z) else classify.UNKNOWN}


def city_mean_level(c, lim, o3_limit):
    """没有区域级基线的分组：取城市均值，再用与城市相同的规则分类。"""
    raw, dw, obs, value = (c[col].mean() for col in ("原始基线", "去气象基线", "观测年均", "百分位值"))
    o3 = c["O3百分位值"].mean()
    o3_high = c["单年最高百分位值"].mean()
    tier = classify.emission_tier(dw, obs, value, lim)
    o3_state = classify.percentile_status(o3, o3_high, o3_limit)
    cut = lambda limit: max((dw - limit) / dw, 0) if np.isfinite(dw) else np.nan
    return {"原始基线": raw, "去气象基线": dw, "观测年均": obs, "排放档": tier,
            "底子档": classify.floor_tier(raw, lim),
            "需降比例_过渡值": cut(lim["transition"]), "需降比例_最终值": cut(lim["final"]),
            "O3百分位值": o3, "O3状态": o3_state, "协同分区": classify.synergy_zone(tier, o3_state)}


def advice(r):
    """按方案第 0 节的逻辑写管控重点：去气象基线定要不要管、多急，原始基线定怎么管，O3 单独看。"""
    parts = []
    tier, floor = r["排放档"], r["底子档"]
    if tier in ("一级", "二级"):
        parts.append(f"过渡期内即需减排，降到 30 需降 {r['需降比例_过渡值']:.0%}、降到 25 需降 {r['需降比例_最终值']:.0%}")
    elif tier == "三级":
        parts.append(f"2031 年前需降到 25，需降 {r['需降比例_最终值']:.0%}")
    elif tier == "关注":
        parts.append("排放水平已不超 25，观测仍超标，巩固并防不利时段反弹")
    elif tier == "达标":
        parts.append("巩固达标成果")
    if tier in classify.CONTROL_TIERS:
        if floor in ("超过渡值", "超最终值"):
            parts.append("原始基线也超过 25，需全年持续减排")
        elif floor == "达标":
            parts.append(f"原始基线达标，重点抓 {r['PM25超标集中时段']} 超标时段")
    high = int(r["一级"])
    if tier not in ("一级", classify.UNKNOWN) and high:
        parts.append(f"其中 {high} 市为一级")
    if r["O3状态"] in classify.PROBLEM:
        parts.append(f"O3 {r['O3状态']}，{r['O3超标集中时段']} 需与 PM2.5 协同")
    elif r["O3问题城市数"]:
        parts.append(f"其中 {int(r['O3问题城市数'])} 市 O3 超标或波动超标")
    return "；".join(parts)


def profile(city, groups, info, tiers, status, zones, months, cfg):
    """每个分组一行：区域值与分类、双基线差、城市构成、季节特征、管控重点。"""
    lim, o3_limit, years = cfg["annual"]["PM25"], cfg["percentile"]["O3"]["limit"], cfg["years"]
    rows = []
    for _, g in info.iterrows():
        name = g["分组"]
        c = city.merge(groups[groups["分组"] == name], on=["省份", "城市"])
        level = region_level(tiers, status, zones, name)
        r = {"分组": name, "2023年类型": g["2023年类型"], "十五五类型": g["十五五类型"], "城市数": len(c),
             "区域值口径": "区域基线" if level else "城市均值"}
        r.update(level or city_mean_level(c, lim, o3_limit))
        r["双基线差"] = r["去气象基线"] - r["原始基线"]
        counts = c["PM25排放档"].value_counts()
        r.update({tier: int(counts.get(tier, 0)) for tier in TIERS})
        known = c[c["PM25排放档"] != classify.UNKNOWN]
        r["一二级占比"] = known["PM25排放档"].isin(classify.KEY_TIERS).mean() if len(known) else np.nan
        floors = c[c["PM25底子档"] != ""]
        r["底子超最终值占比"] = floors["PM25底子档"].isin(["超过渡值", "超最终值"]).mean() if len(floors) else np.nan
        over = c[c["去气象基线"] > lim["final"]]["需降比例_最终值"]
        r["城市需降比例_最终值_中位数"] = over.median() if len(over) else np.nan
        r["城市需降比例_最终值_最大"] = over.max() if len(over) else np.nan
        r["O3问题城市数"] = int(c["O3状态"].isin(classify.PROBLEM).sum())
        zc = c["协同分区"].value_counts()
        # 加前缀：排放档和协同分区都有“无法分类”，不加会互相覆盖
        r.update({f"协同_{zone}": int(zc.get(zone, 0)) for zone in ZONES})
        for cols in (TIERS, [f"协同_{zone}" for zone in ZONES]):
            if sum(r[k] for k in cols) != len(c):
                raise ValueError(f"{name}：{cols[0]} 等计数之和不等于城市数 {len(c)}")
        judged = c[c["结论稳健性"].isin(["稳健", "敏感"])]
        r["结论稳健占比"] = (judged["结论稳健性"] == "稳健").mean() if len(judged) else np.nan
        for pol, label, season, name_season in (("PM25", "PM25", COLD, "秋冬季占比"), ("O3", "O3", WARM, "4—9月占比")):
            m = months[(months["分组"] == name) & (months["污染物"] == pol)].set_index("月")
            hits = m["超标城市日"].reindex(range(1, 13), fill_value=0)
            rate = 100 * hits.sum() / m["有效城市日"].sum() if m["有效城市日"].sum() else np.nan
            r[f"{label}超标率_pct"] = rate
            r[f"{label}超标{name_season}"] = hits[list(season)].sum() / hits.sum() if hits.sum() else np.nan
            r[f"{label}超标集中时段"] = (window_label(peak_window(hits.to_numpy())) if rate >= RARE
                                     else "超标很少")
        both = months[(months["分组"] == name) & (months["污染物"] == "PM25+O3")]
        r["复合超标率_pct"] = (100 * both["超标城市日"].sum() / both["有效城市日"].sum()
                            if both["有效城市日"].sum() else np.nan)
        rows.append(r)
    t = pd.DataFrame(rows)
    t["管控重点"] = [advice(r) for _, r in t.iterrows()]
    return t


def analyze(cities, tiers, status, zones, stability, monthly, regions_2023, regions_2026, cfg):
    """返回 (区域画像, 分组逐月, 分组成员)。"""
    groups, info = build_groups(cities, regions_2023, regions_2026)
    city = city_table(tiers, status, cities, stability)
    months = region_monthly(monthly, groups, cfg["years"])
    prof = profile(city, groups, info, tiers, status, zones, months, cfg)
    order = dict(zip(info["分组"], info["顺序"]))
    rank = {"PM25": 0, "O3": 1, "PM25+O3": 2}
    months = (months.assign(_o=months["分组"].map(order), _p=months["污染物"].map(rank))
              .sort_values(["_o", "_p", "月"]).drop(columns=["_o", "_p"]))
    members = groups.assign(_o=groups["分组"].map(order)).sort_values(["_o", "省份", "城市"]).drop(columns="_o")
    return prof, months.reset_index(drop=True), members.reset_index(drop=True)
