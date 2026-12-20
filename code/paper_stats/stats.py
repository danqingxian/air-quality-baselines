"""论文结果部分 ①②③ 用到的统计，只读已有结果表，不改动双基线和管控分区的输出。

① 去气象效果：逐城市逐年比较观测日浓度和去气象日浓度。去气象序列由随机森林在年内重抽样气象和
   日序、星期得到，年均值与观测接近，差别在日变化和季节变化上，所以给出标准差降幅、
   气象分量（观测减去气象）的方差占比和逐月均值。
② 两种基线对比：城市三年平均（与管控分区相同的 2023—2025 年）、省级城市等权三年平均、
   地理分区中位数，以及 2020—2025 年逐年全国中位数和逐城市 Theil–Sen 斜率。
③ 对标国内外标准：观测指标按各标准自己的评价方式计算；基线与限值的关系分三类，
   已达标（观测指标不超过限值）、有下降潜力（观测超标但基线不超过限值）、
   有压力（基线已超过限值，降到低扰动水平也达不到）。
"""
import numpy as np
import pandas as pd

KEY = ["省份", "城市"]
SEASONS = {12: "冬", 1: "冬", 2: "冬", 3: "春", 4: "春", 5: "春",
           6: "夏", 7: "夏", 8: "夏", 9: "秋", 10: "秋", 11: "秋"}
CLASSES = ["已达标", "有下降潜力", "有压力"]


def quantiles(s):
    s = pd.Series(s).dropna()
    return pd.Series({"城市数": len(s), "中位数": s.median(), "P25": s.quantile(0.25), "P75": s.quantile(0.75)})


# ---------- ① 去气象效果 ----------

def deweather_city_year(daily):
    """daily：污染物、年份、省份、城市、日期、观测浓度、去气象浓度。"""
    d = daily.dropna(subset=["观测浓度", "去气象浓度"]).copy()
    d["气象分量"] = d["观测浓度"] - d["去气象浓度"]
    g = d.groupby(["污染物", "年份", *KEY])
    out = g.agg(日数=("观测浓度", "size"), 观测均值=("观测浓度", "mean"), 去气象均值=("去气象浓度", "mean"),
                观测标准差=("观测浓度", "std"), 去气象标准差=("去气象浓度", "std"),
                气象分量方差=("气象分量", "var"))
    out["均值相对差_pct"] = 100 * (out["去气象均值"] - out["观测均值"]) / out["观测均值"]
    out["标准差降幅_pct"] = 100 * (1 - out["去气象标准差"] / out["观测标准差"])
    out["气象分量方差占比_pct"] = 100 * out["气象分量方差"] / out["观测标准差"] ** 2
    return out.drop(columns="气象分量方差").reset_index()


def deweather_summary(city_year):
    rows = []
    for pol, t in city_year.groupby("污染物", sort=False):
        row = {"污染物": pol, "城市年数": len(t)}
        for col in ["观测均值", "去气象均值", "均值相对差_pct", "观测标准差", "去气象标准差",
                    "标准差降幅_pct", "气象分量方差占比_pct"]:
            q = quantiles(t[col])
            row.update({f"{col}_中位数": q["中位数"], f"{col}_P25": q["P25"], f"{col}_P75": q["P75"]})
        row["均值相差超过5pct的城市年_pct"] = 100 * (t["均值相对差_pct"].abs() > 5).mean()
        rows.append(row)
    return pd.DataFrame(rows)


def weather_component_monthly(daily, divisions):
    """逐月气象分量：先算每个城市 2020—2025 年同月的平均，再取全国和各地理分区的中位数。"""
    d = daily.dropna(subset=["观测浓度", "去气象浓度"]).copy()
    d["月"] = pd.to_datetime(d["日期"]).dt.month
    d["气象分量"] = d["观测浓度"] - d["去气象浓度"]
    city = d.groupby(["污染物", *KEY, "月"], as_index=False).agg(
        观测=("观测浓度", "mean"), 去气象=("去气象浓度", "mean"), 气象分量=("气象分量", "mean"))
    city = city.merge(divisions, on="省份", how="left")
    parts = []
    for name, t in [("全国", city), *[(k, v) for k, v in city.groupby("地理分区")]]:
        g = t.groupby(["污染物", "月"])
        m = g.agg(城市数=("城市", "nunique"), 观测_中位数=("观测", "median"), 去气象_中位数=("去气象", "median"),
                  气象分量_中位数=("气象分量", "median"),
                  气象分量_P25=("气象分量", lambda s: s.quantile(0.25)),
                  气象分量_P75=("气象分量", lambda s: s.quantile(0.75))).reset_index()
        m.insert(0, "范围", name)
        parts.append(m)
    out = pd.concat(parts, ignore_index=True)
    out["季节"] = out["月"].map(SEASONS)
    return out


# ---------- ② 两种基线对比 ----------

def add_relative(t, raw="原始基线", dw="去气象基线"):
    t = t.copy()
    t["基线差"] = t[dw] - t[raw]
    t["相对差_pct"] = 100 * t["基线差"] / t[raw]
    return t


def baseline_national(city):
    """city：污染物、省份、城市、原始基线、去气象基线、观测年均（均为 2023—2025 年平均）。"""
    rows = []
    for pol, t in city.groupby("污染物", sort=False):
        t = t.dropna(subset=["原始基线", "去气象基线", "观测年均"])   # 三者都有的城市，与管控分区一致
        row = {"污染物": pol, "城市数": len(t)}
        for col in ["原始基线", "去气象基线", "观测年均", "基线差", "相对差_pct"]:
            q = quantiles(t[col])
            row.update({f"{col}_中位数": q["中位数"], f"{col}_P25": q["P25"], f"{col}_P75": q["P75"]})
        row["原始基线占观测_中位数"] = (t["原始基线"] / t["观测年均"]).median()
        row["去气象基线占观测_中位数"] = (t["去气象基线"] / t["观测年均"]).median()
        row["去气象低于原始_城市数"] = int((t["基线差"] < 0).sum())
        row["相对差在10pct以内_城市数"] = int((t["相对差_pct"].abs() <= 10).sum())
        row["相对差超过50pct_城市数"] = int((t["相对差_pct"] > 50).sum())
        rows.append(row)
    return pd.DataFrame(rows)


def baseline_divisions(city, divisions):
    t = city if "地理分区" in city else city.merge(divisions, on="省份", how="left")
    g = t.groupby(["污染物", "地理分区"])
    out = g.agg(城市数=("城市", "size"), 原始基线_中位数=("原始基线", "median"),
                去气象基线_中位数=("去气象基线", "median"), 观测年均_中位数=("观测年均", "median"),
                相对差_pct_中位数=("相对差_pct", "median"),
                去气象低于原始_城市数=("基线差", lambda s: int((s < 0).sum()))).reset_index()
    return out


def theil_sen(years, values):
    x, y = np.asarray(years, float), np.asarray(values, float)
    ok = np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) < 4:
        return np.nan
    i, j = np.triu_indices(len(x), 1)
    return float(np.median((y[j] - y[i]) / (x[j] - x[i])))


def baseline_yearly(annual):
    """annual：污染物、年份、省份、城市、原始基线、去气象基线、观测年均（逐年）。"""
    t = add_relative(annual)
    g = t.groupby(["污染物", "年份"])
    out = g.agg(城市数=("城市", "size"), 原始基线_中位数=("原始基线", "median"),
                去气象基线_中位数=("去气象基线", "median"), 观测年均_中位数=("观测年均", "median"),
                基线差_中位数=("基线差", "median"), 相对差_pct_中位数=("相对差_pct", "median")).reset_index()
    for col in ["原始基线", "去气象基线", "观测年均"]:
        out[f"{col}_P25"] = g[col].quantile(0.25).values
        out[f"{col}_P75"] = g[col].quantile(0.75).values
    return out


def baseline_trends(annual):
    rows = []
    for (pol, prov, city), t in annual.groupby(["污染物", *KEY]):
        t = t.sort_values("年份")
        rows.append({"污染物": pol, "省份": prov, "城市": city, "年数": int(t["原始基线"].notna().sum()),
                     "原始基线斜率": theil_sen(t["年份"], t["原始基线"]),
                     "去气象基线斜率": theil_sen(t["年份"], t["去气象基线"]),
                     "观测年均斜率": theil_sen(t["年份"], t["观测年均"])})
    return pd.DataFrame(rows)


def trend_summary(trends):
    rows = []
    for pol, t in trends.groupby("污染物", sort=False):
        row = {"污染物": pol}
        for col in ["原始基线斜率", "去气象基线斜率", "观测年均斜率"]:
            s = t[col].dropna()
            row.update({f"{col}_城市数": len(s), f"{col}_中位数": s.median(),
                        f"{col}_下降城市_pct": 100 * (s < 0).mean() if len(s) else np.nan})
        rows.append(row)
    return pd.DataFrame(rows)


# ---------- ③ 对标国内外标准 ----------

def judge(metric, base, limit):
    if not (np.isfinite(metric) and np.isfinite(base)):
        return "无法判断"
    if metric <= limit:
        return "已达标"
    return "有下降潜力" if base <= limit else "有压力"


def o3_daily_metrics(daily_o3):
    """由城市逐日 MDA8 计算 WHO 8 h（第 99 百分位数）、美国（年第 4 高值）和欧盟（年第 19 高值、超过 120 的天数）的指标。"""
    rows = []
    for (year, prov, city), t in daily_o3.dropna(subset=["观测浓度"]).groupby(["年份", *KEY]):
        v = np.sort(t["观测浓度"].to_numpy())[::-1]
        rows.append({"年份": year, "省份": prov, "城市": city, "日数": len(v),
                     "第90百分位数_日表": np.percentile(v, 90), "第99百分位数": np.percentile(v, 99),
                     "第4高值": v[3] if len(v) > 3 else np.nan, "第19高值": v[18] if len(v) > 18 else np.nan,
                     "超过120天数": int((v > 120).sum())})
    return pd.DataFrame(rows)


def o3_peak_season(monthly_o3, min_days=20):
    """WHO 峰值季：一年内 MDA8 月均值最高的连续 6 个月的平均。12 个月都有效才计算。"""
    rows = []
    for (year, prov, city), t in monthly_o3.groupby(["年份", *KEY]):
        t = t.set_index("月").reindex(range(1, 13))
        if t["月均"].isna().any() or (t["有效天数"] < min_days).any():
            rows.append({"年份": year, "省份": prov, "城市": city, "峰值季均值": np.nan, "峰值季起始月": np.nan})
            continue
        run = t["月均"].rolling(6).mean()
        end = int(run.idxmax())
        rows.append({"年份": year, "省份": prov, "城市": city, "峰值季均值": float(run.max()),
                     "峰值季起始月": end - 5})
    return pd.DataFrame(rows)


def standard_classes(city, standards):
    """city：污染物、省份、城市、原始基线、去气象基线，以及各指标列。standards：standards.csv。"""
    rows = []
    for _, s in standards.iterrows():
        t = city[city["污染物"] == s["污染物"]]
        if s["指标"] not in t:
            raise KeyError(f"城市表缺少指标列 {s['指标']}")
        for basis in ["原始基线", "去气象基线"]:
            cls = [judge(m, b, s["限值"]) for m, b in zip(t[s["指标"]], t[basis])]
            counts = pd.Series(cls).value_counts()
            n = int(sum(counts.get(c, 0) for c in CLASSES))
            row = {k: s[k] for k in ["污染物", "标准", "级别", "指标", "限值"]}
            row.update({"基线": basis, "可判断城市数": n})
            for c in CLASSES:
                row[f"{c}_城市数"] = int(counts.get(c, 0))
                row[f"{c}_pct"] = 100 * counts.get(c, 0) / n if n else np.nan
            row["基线不超限值_pct"] = 100 * (row["已达标_城市数"] + row["有下降潜力_城市数"]) / n if n else np.nan
            row["达标但基线超限值_城市数"] = int(sum(
                np.isfinite(m) and np.isfinite(b) and m <= s["限值"] < b for m, b in zip(t[s["指标"]], t[basis])))
            rows.append(row)
    return pd.DataFrame(rows)


def potential(city):
    """下降潜力的大小：观测年均高出原始基线的比例，即降到低扰动水平可减少的份额。"""
    rows = []
    for pol, t in city.dropna(subset=["观测年均", "原始基线"]).groupby("污染物", sort=False):
        share = 100 * (t["观测年均"] - t["原始基线"]) / t["观测年均"]
        share_dw = 100 * (t["观测年均"] - t["去气象基线"]) / t["观测年均"]
        q, qd = quantiles(share), quantiles(share_dw)
        rows.append({"污染物": pol, "城市数": int(q["城市数"]),
                     "高出原始基线_pct_中位数": q["中位数"], "高出原始基线_pct_P25": q["P25"],
                     "高出原始基线_pct_P75": q["P75"],
                     "高出去气象基线_pct_中位数": qd["中位数"], "高出去气象基线_pct_P25": qd["P25"],
                     "高出去气象基线_pct_P75": qd["P75"]})
    return pd.DataFrame(rows)
