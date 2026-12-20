"""研究范围与输入数据。数据默认在本目录旁边的 data/，结果写入旁边的 result/。"""
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
RESULT = HERE.parent / "result"
YEARS = range(2020, 2026)
POLLUTANTS = ("O3", "PM25", "PM10", "SO2", "NO2", "CO")
LEVELS = ("city", "province", "cluster")
WEIGHTS = ("station", "city")
# 污染物 O3 对应的日表是日最大 8 小时平均（MDA8）。
DAILY_FILES = {
    "O3": "pollutants/{y}/O3_MDA8.csv",
    "PM25": "pollutants/{y}/PM25.csv",
    "PM10": "pollutants/{y}/PM10.csv",
    "SO2": "pollutants/{y}/SO2.csv",
    "NO2": "pollutants/{y}/NO2.csv",
    "CO": "pollutants/{y}/CO.csv",
    "PRS": "meteorology/{y}/PRS.csv",
    "RHU": "meteorology/{y}/RHU.csv",
    "TEM": "meteorology/{y}/TEM.csv",
    "WIN": "meteorology/{y}/WIN.csv",
}


def data_root(path=None):
    root = Path(path).expanduser().resolve() if path else DATA
    if not (root / "stations").is_dir():
        raise ValueError(f"找不到 stations 目录，请用 --data-root 指定数据目录，当前为 {root}")
    return root


def year_sources(root, year, variables):
    paths = {
        "stations": root / "stations/air_stations.csv",
        "locations": root / "stations/met_stations.csv",
        "hourly": root / f"hourly/china_sites_{year}.zip",
    }
    for var in variables:
        paths[var] = root / DAILY_FILES[var].format(y=year)
    for path in paths.values():
        if not path.is_file():
            raise FileNotFoundError(path)
    return paths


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
