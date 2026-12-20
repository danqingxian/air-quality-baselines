"""论文结果 ①②③ 的图：准备 figures.R 的输入并调用它。画图本身在 figures.R。

底图、Rscript 的查找和站点表沿用 zoning/figures.py，配色和地图部件沿用 zoning/plotkit.R。
每张图输出 PNG（600 dpi）和 PDF（矢量）。
"""
import json
import subprocess
from pathlib import Path

from zoning import figures as zoning_figures

PKG = Path(__file__).resolve().parent
SCRIPT = PKG / "figures.R"
NAMES = ["fig2_deweather", "fig3_baseline_compare", "fig4_baseline_trend", "fig5_standards"]
FILES = [f"{name}.{ext}" for name in NAMES for ext in ("png", "pdf")]


def draw(tables, stations, station_file, root, out, work):
    """tables 为本次统计表所在目录；work 放 R 的输入（不发布）；图写到 out。返回 {文件名: 路径}。"""
    work, out = Path(work), Path(out)
    work.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    station_csv = work / "stations.csv"
    zoning_figures.station_table(stations, station_file).to_csv(station_csv, index=False, encoding="utf-8-sig")
    params = {
        "stats": str(Path(tables).resolve()), "stations": str(station_csv.resolve()),
        "basemap": str(zoning_figures.basemap_path(root).resolve()), "out": str(out.resolve()),
        "plotkit": str(zoning_figures.PLOTKIT.resolve()),
    }
    spec = work / "figures.json"
    spec.write_text(json.dumps(params, ensure_ascii=False, indent=2), encoding="utf-8")
    log = work / "figures.log"
    with log.open("wb") as stream:
        status = subprocess.run([zoning_figures.rscript(), "--vanilla", str(SCRIPT), str(spec)],
                                env=zoning_figures.rscript_env(), stdout=stream, stderr=subprocess.STDOUT)
    text = log.read_text(encoding="utf-8", errors="replace")
    if status.returncode:
        raise RuntimeError(f"出图失败：\n{text[-2000:]}")
    missing = [name for name in FILES if not (out / name).is_file()]
    if missing:
        raise RuntimeError(f"出图不完整，缺少 {missing}")
    return {name: out / name for name in FILES}
