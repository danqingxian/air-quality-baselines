"""对照国家重点区域：每个城市所属的政策区域、对照结论和汇总表。

政策区域见同目录 policy_regions.csv，依据《空气质量持续改善行动计划》（国发〔2023〕24 号）：
  重点区域：京津冀及周边地区、长三角地区、汾渭平原；
  指导区域：成渝地区、长江中游城市群、东北地区、天山北坡城市群；
  先行示范区：粤港澳大湾区，用珠三角 9 市代表。
对照结论（城市级）
  重点区域内：PM2.5 一级或二级 → 维持重点；否则 O3 超标或波动超标 → 转向臭氧；否则 → 降为一般管控。
  重点区域外：PM2.5 一级或 O3 超标 → 建议纳入重点；否则 → 维持现状。
  一侧证据已足以下结论时（如 PM2.5 一级）不要求另一侧可分类。
"""
import pandas as pd

from .classify import KEY_TIERS, UNKNOWN

TYPES = ("重点区域", "指导区域", "先行示范区")
OUTSIDE = "未列入"


def load_regions(path, known):
    """读取政策区域名单，检查列名、类型、重复城市，以及城市是否在站点名录中。"""
    t = pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    if list(t.columns) != ["区域", "类型", "省份", "城市"]:
        raise ValueError(f"{path.name} 列名应为 区域,类型,省份,城市")
    if (t == "").any().any() or not t["类型"].isin(TYPES).all():
        raise ValueError(f"{path.name} 有空白或未知类型")
    if t.duplicated(["省份", "城市"]).any():
        raise ValueError(f"{path.name} 有城市重复归属")
    if t.groupby("区域")["类型"].nunique().gt(1).any():
        raise ValueError(f"{path.name} 同一区域有多个类型")
    unknown = sorted(set(zip(t["省份"], t["城市"])) - set(known))
    if unknown:
        raise ValueError(f"{path.name} 的城市不在站点名录中 {unknown}")
    return t


def conclusion(kind, tier, status):
    """一侧证据已足以下结论时不等另一侧；否则任一侧无法分类即无法分类。"""
    unknown_pm, unknown_o3 = tier in (UNKNOWN, ""), status in (UNKNOWN, "")
    if kind == "重点区域":
        if tier in KEY_TIERS:
            return "维持重点", f"PM2.5{tier}"
        if unknown_pm or unknown_o3:
            return UNKNOWN, ""
        if status in ("超标", "波动超标"):
            return "转向臭氧", f"PM2.5{tier}；O3{status}"
        return "降为一般管控", f"PM2.5{tier}；O3{status}"
    reasons = [r for r, hit in ((f"PM2.5{tier}", tier == "一级"), ("O3超标", status == "超标")) if hit]
    if reasons:
        return "建议纳入重点", "；".join(reasons)
    return (UNKNOWN, "") if unknown_pm or unknown_o3 else ("维持现状", "")


def compare(cities, regions):
    """cities 为城市级协同分区表。返回逐城市对照表。"""
    names = regions.rename(columns={"城市": "区域名称", "区域": "政策区域", "类型": "区域类型"})
    t = cities.merge(names, on=["省份", "区域名称"], how="left", validate="one_to_one")
    t["政策区域"] = t["政策区域"].fillna("")
    t["区域类型"] = t["区域类型"].fillna(OUTSIDE)
    pairs = [conclusion(k, a, b) for k, a, b in zip(t["区域类型"], t["PM25排放档"], t["O3状态"])]
    t["对照结论"] = [p[0] for p in pairs]
    t["依据"] = [p[1] for p in pairs]
    cols = ["省份", "区域名称", "政策区域", "区域类型", "PM25排放档", "PM25底子档", "PM25管控类型",
            "O3状态", "O3百分位值", "协同分区", "对照结论", "依据"]
    return t[cols].rename(columns={"区域名称": "城市"})


def summary(table):
    """长表：统计项、分组、类别、城市数。"""
    parts = []
    for item, group, cat in (("区域类型×PM2.5排放档", "区域类型", "PM25排放档"),
                             ("区域类型×协同分区", "区域类型", "协同分区"),
                             ("政策区域×对照结论", "政策区域", "对照结论"),
                             ("区域类型×对照结论", "区域类型", "对照结论")):
        counts = table.assign(**{group: table[group].replace("", OUTSIDE)}).groupby([group, cat]).size()
        parts.append(counts.rename("城市数").reset_index().rename(columns={group: "分组", cat: "类别"})
                     .assign(统计项=item))
    return pd.concat(parts, ignore_index=True)[["统计项", "分组", "类别", "城市数"]]
