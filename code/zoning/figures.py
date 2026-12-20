"""出图的 Python 端：准备 figures.R 需要的输入并调用它。画图本身在 figures.R。

底图来自 data/basemap/china_basemap.gpkg，由 zoning/basemap.R 从 1:100 万公众版基础地理信息数据生成。
每张图输出 PNG（600 dpi）和 PDF（矢量）。
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pandas as pd

PKG = Path(__file__).resolve().parent
SCRIPT = PKG / "figures.R"
PLOTKIT = PKG / "plotkit.R"
BASEMAP = Path("basemap/china_basemap.gpkg")
NAMES = ["fig0_workflow", "fig1_dual_baseline_scatter", "fig2_province_pm25", "fig3_pm25_tier_map",
         "fig4_synergy_map", "fig34_tier_synergy_map", "fig5_policy_map", "fig6_region_profile",
         "fig7_region_monthly"]
FILES = [f"{name}.{ext}" for name in NAMES for ext in ("png", "pdf")]


def basemap_path(root):
    path = Path(root) / BASEMAP
    if not path.is_file():
        raise ValueError(f"缺少底图 {path}。请先在 code/ 目录下运行：Rscript zoning/basemap.R")
    return path


def met_station_count(path):
    """气象站表中的站数（同一区站号按年份分段，只算一次）。"""
    return int(pd.read_csv(path, dtype={"区站号": str}, encoding="utf-8-sig")["区站号"].nunique())


def rscript():
    path = shutil.which("Rscript")
    if not path:
        raise ValueError("出图需要 R（Rscript）。没有在 PATH 里找到 Rscript，安装和所需的包见 README.md")
    return path


def station_table(stations, station_file):
    """站点 → 所属城市（经过别名合并后的地级单元）和坐标。stations 为 load_geography 的站点映射。"""
    coords = pd.read_csv(station_file, dtype={"监测点编码": str}, encoding="utf-8-sig").set_index("监测点编码")
    rows = [(code, p, city) for p, sites in stations.items() for code, city in sites.items()]
    t = pd.DataFrame(rows, columns=["监测点编码", "省份", "城市"])
    t[["经度", "纬度"]] = coords.loc[t["监测点编码"], ["经度", "纬度"]].to_numpy()
    if t[["经度", "纬度"]].isna().any().any():
        raise ValueError("有监测站缺坐标")
    return t.sort_values("监测点编码", ignore_index=True)


def rscript_env():
    env = dict(os.environ)
    if os.name == "nt":
        for lang in ("LC_CTYPE", "LC_ALL", "LANG"):
            if env.get(lang) == "C.UTF-8":
                env.pop(lang)
    return env


def draw(tables, stations, station_file, root, regions, pm25, years, counts, out, work):
    """tables 为本次结果表所在目录；work 放 R 的输入（不发布）；图写到 out。返回 {文件名: 路径}。

    counts 为技术路线图里的数字：air_stations、met_stations、models、cities、years（如 2020—2025）。
    """
    work, out = Path(work), Path(out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    station_csv = work / "stations.csv"
    station_table(stations, station_file).to_csv(station_csv, index=False, encoding="utf-8-sig")
    params = {
        "tables": str(Path(tables).resolve()), "stations": str(station_csv.resolve()),
        "basemap": str(basemap_path(root).resolve()), "regions": str(Path(regions).resolve()),
        "out": str(out.resolve()), "plotkit": str(PLOTKIT.resolve()),
        "pm25": {k: pm25[k] for k in ("old", "transition", "final")},
        "period": f"{years[0]}—{years[-1]}",
        "counts": counts,
    }
    spec = work / "figures.json"
    spec.write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
    log = work / "figures.log"
    with log.open("wb") as stream:
        status = subprocess.run([rscript(), "--vanilla", str(SCRIPT), str(spec)], env=rscript_env(),
                                stdout=stream, stderr=subprocess.STDOUT)
    text = log.read_text(encoding="utf-8", errors="replace")
    if status.returncode:
        raise RuntimeError(f"出图失败：\n{text[-2000:]}")
    missing = [name for name in FILES if not (out / name).is_file()]
    if missing:
        raise RuntimeError(f"出图不完整，缺少 {missing}")
    return {name: out / name for name in FILES}
