"""年度配对入口。只生成基于真实污染物观测的模型输入。"""
from tempfile import TemporaryDirectory
from pathlib import Path

from dataConvert import publish, save
from quality import LOG_FIELDS, check_hourly
from wmoMatching import prepare_weather, paired_observations


def prepare_wmo_year(year, station_path, sources, pollutants, result, audit_only=False):
    """按年读取复核坐标、核查小时爆表、筛站、对齐真实观测和气象日期。"""
    audit = result / "station_audit" / str(year)
    audit.mkdir(parents=True, exist_ok=True)
    links, weather = prepare_weather(year, station_path, sources)
    links.to_csv(audit / "matching.csv", index=False, encoding="utf-8-sig")
    fixes, events = check_hourly(sources["hourly"], year, links.监测点编码, pollutants)
    save(audit / "pm_hourly_qc.csv", LOG_FIELDS, events)
    parent = result / "Matched_Data" / str(year)
    for pol in pollutants:
        paired, coverage = paired_observations(
            links, weather, sources[pol], pol, year, fixes.get(pol))
        coverage.to_csv(audit / f"{pol}.csv", index=False, encoding="utf-8-sig")
        if audit_only:
            continue
        if set(paired.Province) != set(links.省份):
            raise ValueError(f"{year} {pol} 有省份无合格站，请核对 station_audit")
        parent.mkdir(parents=True, exist_ok=True)
        # 写完再替换，防止把中断时的半份文件当作完整输入。
        with TemporaryDirectory(dir=parent) as tmp:
            for province, group in paired.groupby("Province"):
                target = parent / pol / province / f"matched_data_with_{pol}.csv"
                target.parent.mkdir(parents=True, exist_ok=True)
                staging = Path(tmp) / "paired.csv"
                group.to_csv(staging, index=False, encoding="utf-8", date_format="%Y-%m-%d")
                publish(staging, target)
