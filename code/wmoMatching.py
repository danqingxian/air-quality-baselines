"""按空气站坐标（6 年统一用 2025 年）和气象站逐年坐标配对。"""
import numpy as np
import pandas as pd

MIN_DAYS = 100
FIELDS = {
    "PRS": {"平均本站气压（0.1hPa）": "Mean_Pressure"},
    "RHU": {"平均相对湿度（1%）": "Mean_Humidity"},
    "TEM": {"平均气温（0.1℃）": "Mean_Temperature"},
    "WIN": {"平均风速（0.1m/s）": "Mean_Wind_Speed", "最大风速的风向（16方位）": "Max_Wind_Direction"},
}
KEY = ["区站号", "Date"]
MET = [name for group in FIELDS.values() for name in group.values()]


def distances(lat, lon, other_lat, other_lon):
    """Haversine 大圆距离，单位 km。支持广播。"""
    p, q = np.radians(lat), np.radians(other_lat)
    h = np.sin((p-q)/2)**2 + np.cos(p)*np.cos(q)*np.sin(np.radians(lon-other_lon)/2)**2
    return 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))


def unique_days(frame, fields):
    # 同号同日有时带两套坐标。只有气象要素完全一致才合并。
    records = frame[KEY + fields].drop_duplicates()
    conflict = records.duplicated(KEY, keep=False)
    if conflict.any():
        raise ValueError(f"同站同日气象值冲突 {records.loc[conflict, KEY].iloc[0].to_dict()}")
    return records


def weather_year(year, paths):
    tables, labels = [], []
    for variable, fields in FIELDS.items():
        frame = pd.read_csv(paths[variable], dtype={"区站号": str}, na_values=[32766])
        labels.append(frame[["区站号", "省份", "站名"]].drop_duplicates())
        frame["Date"] = pd.to_datetime(dict(year=frame["年"], month=frame["月"], day=frame["日"]))
        if (frame["区站号"].isna().any() or frame.Date.isna().any()
                or not frame.Date.dt.year.eq(year).all()):
            raise ValueError(f"{year} {variable} 区站号或日期错误")
        table = unique_days(frame, list(fields)).rename(columns=fields)
        tables.append(table.set_index(KEY, verify_integrity=True))
    sites = pd.concat(labels).drop_duplicates()
    if sites.区站号.duplicated().any() or sites.isna().any().any():
        raise ValueError("气象站号对应多个省份或站名，或信息缺失")
    calendar = pd.MultiIndex.from_product(
        [sites.区站号, pd.date_range(f"{year}-01-01", f"{year}-12-31")], names=KEY)
    records = pd.concat(tables, axis=1).reindex(calendar).astype(float)
    records = records.where(np.isfinite(records))
    for col in ["Mean_Pressure", "Mean_Temperature", "Mean_Wind_Speed"]:
        records[col] = records[col] / 10
    # 候选资格仅按处理前五要素齐全的实测日。插补不能把 99 天变成合格站。
    complete = records[MET].notna().all(axis=1)
    counts = complete.groupby(level="区站号").sum()
    sites["气象齐全日数"] = sites.区站号.map(counts).astype(int)
    # 只处理单站年内两端有值的孤立缺日。风向是类别，不按数字大小求中点。
    continuous = [col for col in MET if col != "Max_Wind_Direction"]
    grouped = records[continuous].groupby(level="区站号", sort=False)
    mid = (grouped.shift(1) + grouped.shift(-1)) / 2
    records[continuous] = records[continuous].fillna(mid)
    weather = records.dropna(subset=MET).copy()
    weather["WeatherFilled"] = ~complete.loc[weather.index]
    filled = weather.WeatherFilled.groupby(level="区站号").sum()
    sites["气象短缺补回日数"] = sites.区站号.map(filled).fillna(0).astype(int)
    return sites, weather.reset_index()


def assign_stations(air, sites, registry):
    """沿用同省最近站约束。距离并列时按区站号升序选取。"""
    if (registry.区站号.duplicated().any() or sites.区站号.duplicated().any()
            or air.监测点编码.duplicated().any()):
        raise ValueError("站号不唯一")
    if (air[["省份", "监测点编码", "城市", "监测点名称"]].isna().any().any()
            or not air.纬度.between(-90, 90).all() or not air.经度.between(-180, 180).all()):
        raise ValueError("空气站信息或经纬度非法")
    candidates = sites.loc[sites.气象齐全日数 >= MIN_DAYS]
    refs = candidates.merge(registry, on="区站号", how="left", validate="one_to_one")
    if (not refs.气象纬度.between(-90, 90).all() or not refs.气象经度.between(-180, 180).all()
            or not refs.WIGOS.eq("0-20000-0-" + refs.区站号).all()):
        raise ValueError("WMO 站号缺失、标识不一致或坐标非法")
    parts = []
    for province, stations in air.groupby("省份"):
        choices = refs.loc[refs.省份.eq(province)].sort_values("区站号").reset_index(drop=True)
        if choices.empty:
            raise ValueError(f"{province} 没有当年五要素实测齐全至少100天的同省气象站")
        km = distances(stations.纬度.to_numpy()[:, None], stations.经度.to_numpy()[:, None],
                       choices.气象纬度.to_numpy(), choices.气象经度.to_numpy())
        best = np.argmin(km, axis=1)
        chosen = choices.iloc[best].drop(columns="省份").reset_index(drop=True)
        block = pd.concat([stations.reset_index(drop=True), chosen], axis=1)
        block["距离_km"] = km.min(axis=1).round(3)
        block["距离复核"] = np.where(block.距离_km > 100, "超过100公里", "")
        parts.append(block)
    return pd.concat(parts, ignore_index=True).sort_values("监测点编码").reset_index(drop=True)


def prepare_weather(year, air_path, paths):
    sites, weather = weather_year(year, paths)
    registry = pd.read_csv(paths["locations"], dtype={"区站号": str})
    registry = registry[(registry.起始年 <= year) & (registry.结束年 >= year)]
    air = pd.read_csv(air_path, dtype={"监测点编码": str})
    links = assign_stations(air, sites, registry)
    return links, weather


def paired_observations(links, weather, value_path, pollutant, year, corrections=None):
    """先处理已核实的异常小时，再按实测日及实际配对日分别过门槛。"""
    from quality import clean_daily

    raw, counts_before, edits = clean_daily(
        value_path, links.监测点编码, year, pollutant, corrections or {})
    counts = raw.count(axis=1)
    eligible = raw.loc[counts >= MIN_DAYS]
    # 日表原缺失保留，只将有观测的站日交给 RF。没有对污染物进行任何填补。
    observed = eligible.reset_index().melt(
        id_vars="Station_Code", var_name="Date", value_name=pollutant).dropna(subset=[pollutant])
    observed["Date"] = pd.to_datetime(observed["Date"])
    columns = {"监测点编码": "Station_Code", "监测点名称": "Station_Name",
               "省份": "Province", "气象纬度": "Latitude", "气象经度": "Longitude"}
    crosswalk = links[[*columns, "区站号"]].rename(columns=columns)
    matched = observed.merge(crosswalk, on="Station_Code", validate="many_to_one")
    matched = matched.merge(weather, on=KEY, validate="many_to_one")
    if matched.duplicated(["Station_Code", "Date"]).any():
        raise ValueError("重复的监测站日")
    summary = links[["省份", "城市", "监测点编码", "区站号"]].copy()
    def by_station(values):
        return summary.监测点编码.map(values).fillna(0).astype(int)

    summary["原始非空日数"] = by_station(counts_before)
    summary["质控后实测日数"] = by_station(counts)
    summary["质控涉及日数"] = by_station(edits)
    per_site = matched.groupby("Station_Code")
    summary["配对日数"] = by_station(per_site.size())
    summary["配对含气象短缺处理日数"] = by_station(per_site.WeatherFilled.sum())
    summary["筛选结果"] = np.select(
        [summary.质控后实测日数 == 0, summary.质控后实测日数 < MIN_DAYS,
         summary.配对日数 < MIN_DAYS],
        ["全年无有效数据", "实测不足100天", "气象配对不足100天"], default="入选")
    accepted = summary.loc[summary.筛选结果.eq("入选"), "监测点编码"]
    matched = matched.loc[matched.Station_Code.isin(accepted)].rename(columns={"区站号": "Station_Number"})
    matched["v1"] = pollutant
    matched["Observed"] = True
    order = ["Province", "Station_Name", "Station_Number", "Latitude", "Longitude",
             "Date", *MET, "Station_Code", pollutant, "v1", "Observed", "WeatherFilled"]
    return matched[order].sort_values(["Station_Code", "Date"]), summary
