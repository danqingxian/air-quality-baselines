"""01 的固定数据目录和运行范围。"""
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
RESULT = HERE.parent / "result"
YEARS = range(2020, 2026)
POLLUTANTS = ("O3", "PM25", "PM10", "SO2", "NO2", "CO")


def selected_pollutants():
    with (HERE / "config.yaml").open(encoding="utf-8") as f:
        selected = yaml.safe_load(f)["pollutants"]
    if isinstance(selected, str):
        selected = [selected]
    names = {str(p).strip().upper().replace("PM2.5", "PM25") for p in selected}
    if not names or names.difference(POLLUTANTS):
        raise ValueError(f"污染物请选择 {', '.join(POLLUTANTS)}")
    return [name for name in POLLUTANTS if name in names]


def daily_source(year, variable):
    folder = DATA / "MeteorologicalData" / str(year) / variable
    files = list(folder.glob("*.csv"))
    if len(files) != 1:
        raise ValueError(f"{folder} 需要一张 CSV 日表，找到 {len(files)} 张")
    return files[0]
