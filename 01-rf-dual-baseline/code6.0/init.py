"""01 的固定数据目录和运行范围。"""
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
RESULT = HERE.parent / "result"
YEARS = range(2020, 2026)
POLLUTANTS = ("O3", "PM25", "PM10", "SO2", "NO2", "CO")
LEVELS = ("city", "province", "cluster")
WEIGHTS = ("station", "city")


def selections(path=HERE / "config.yaml"):
    with path.open(encoding="utf-8") as f:
        config = yaml.safe_load(f)

    def select(key, allowed):
        items = config.get(key) if isinstance(config, dict) else None
        if isinstance(items, str):
            items = [items]
        if not isinstance(items, list) or not items:
            raise ValueError(f"{key} 不能为空")
        names = {str(v).strip() for v in items}
        if key == "pollutants":
            names = {v.upper().replace("PM2.5", "PM25") for v in names}
        if names.difference(allowed):
            raise ValueError(f"{key} 请选择 {', '.join(allowed)}")
        return tuple(name for name in allowed if name in names)

    return select("pollutants", POLLUTANTS), select("levels", LEVELS), select("weights", WEIGHTS)


def daily_source(year, variable):
    folder = DATA / "MeteorologicalData" / str(year) / variable
    files = list(folder.glob("*.csv"))
    if len(files) != 1:
        raise ValueError(f"{folder} 需要一张 CSV 日表，找到 {len(files)} 张")
    return files[0]
