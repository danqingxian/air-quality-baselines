"""站点 → 城市日均 → 省级和区域日均 → 年度双基线。"""
from collections import defaultdict
from datetime import date
from math import fsum
from statistics import fmean

from baselineCaculator import baseline as raw_baseline
from dataConvert import rows
from weatherRemovalBaselineCaculator import baseline as normalized_baseline, percentages

LABELS = {"city": "城市", "province": "省级", "cluster": "区域"}
WEIGHT_LABELS = {"station": "监测站等权", "city": "城市等权"}
ANNUAL = ("年份,污染物,单位,空间尺度,省份,区域名称,权重,原始基线,去气象基线,"
          "去气象基线占比_pct,归一化相对变化_pct,原始基线日数,去气象基线日数,"
          "原始拐点,去气象拐点,有效天数,最少日站数,最多日站数,名录城市数,"
          "最少日城市数,最多日城市数,全年未入选城市,核查提示").split(",")
DAILY = "省份,区域名称,权重,日期,站数,城市数,观测浓度,去气象浓度".split(",")


def load_geography(station_file, alias_file, region_file):
    aliases = {}
    for row in rows(alias_file):
        key = row["省份"], row["城市"]
        if key in aliases or not all(key) or not row["地级单元"]:
            raise ValueError(f"重复或空白城市映射 {key}")
        aliases[key] = row["地级单元"]
    stations, codes = defaultdict(dict), set()
    for row in rows(station_file):
        p, city, code = row["省份"], row["城市"], row["监测点编码"]
        if not (p and city and code) or code in codes:
            raise ValueError(f"站点信息空白或重复 {code}")
        codes.add(code)
        stations[p][code] = aliases.get((p, city), city)
    known = {(p, c) for p, sites in stations.items() for c in sites.values()}
    groups, assigned = defaultdict(list), set()
    for row in rows(region_file):
        name, p, city = row["区域"], row["省份"], row["城市"]
        key = p, city
        if not name or key not in known or key in assigned:
            raise ValueError(f"区域名单的城市无法识别或重复 {name} {key}")
        assigned.add(key)
        groups[name].append(key)
    if not groups:
        raise ValueError("区域名单为空")
    return dict(stations), dict(groups)


def regions(stations, groups):
    """省和区域直接按成员城市汇总。未列入六区的城市仍参与本省统计。"""
    units = {level: [] for level in LABELS}
    for p, sites in sorted(stations.items()):
        members = [(p, c) for c in sorted(set(sites.values()))]
        units["city"].extend((p, c, [(p, c)]) for _, c in members)
        units["province"].append((p, p, members))
    units["cluster"] = [("", name, sorted(group)) for name, group in groups.items()]
    return units


def aggregate(cities, weight):
    """先算当日区域浓度，两个序列使用相同的站和城市。"""
    if weight not in WEIGHT_LABELS:
        raise ValueError(f"未知权重 {weight}")
    by_day = defaultdict(list)
    for series in cities:
        for day, item in series.items():
            by_day[day].append(item)
    result = []
    for day, group in sorted(by_day.items()):
        n = sum(row[0] for row in group)
        if weight == "station":
            obs = fsum(row[1] for row in group) / n
            norm = fsum(row[2] for row in group) / n
        else:
            obs = fmean(v / count for count, v, _ in group)
            norm = fmean(v / count for count, _, v in group)
        result.append((day, n, len(group), obs, norm))
    return result


def summarize(year, pol, level, prov, name, weight, daily, members, missing):
    notes = []
    raw = norm = nr = nn = tr = tn = share = change = ""
    if not daily:
        notes.append("无入选站")
    else:
        if len(daily) < (date(year + 1, 1, 1) - date(year, 1, 1)).days:
            notes.append("有缺日")
        if min(d[2] for d in daily) < len(members):
            notes.append("城市覆盖不全")
        try:
            raw, nr, tr = raw_baseline(d[3] for d in daily)
        except ValueError as exc:
            notes.append(str(exc))
        try:
            norm, nn, tn = normalized_baseline(d[4] for d in daily)
        except ValueError as exc:
            notes.append(str(exc))
        if raw != "" and norm != "":
            try:
                share, change = percentages(raw, norm)
            except ValueError as exc:
                notes.append(str(exc))
        if any(n != "" and n < 10 for n in (nr, nn)):
            notes.append("基线日数不足10天")
    counts = [row[1] for row in daily]
    ncity = [row[2] for row in daily]
    return [year, pol, "mg/m³" if pol == "CO" else "µg/m³", LABELS[level], prov, name,
            WEIGHT_LABELS[weight], raw, norm, share, change, nr, nn, tr, tn,
            len(daily), min(counts, default=0), max(counts, default=0),
            len(members), min(ncity, default=0), max(ncity, default=0),
            "、".join(missing), "；".join(notes)]
