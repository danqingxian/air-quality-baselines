"""随机森林去气象模型的表现汇总（论文附表）。

读取双基线结果 WeatherRemove_Data/<年>/<污染物>/<省>/model_statistics.csv，每行是一个站、一年、一种污染物的模型。
测试集指标来自 rmweather 按 8:2 随机划分后对测试集的预测，OOB R² 来自 ranger 的袋外估计。
模型总数必须等于 dual_baselines/run.json 记录的拟合数，否则说明读到的不是同一次运行的完整结果。
"""
import json
from pathlib import Path

import pandas as pd

COLUMNS = ["Station_Code", "n_obs", "test_r_squared", "test_rmse", "oob_r_squared"]
UNITS = {"CO": "mg/m³"}
ALL = "全部"


def collect(run_dir):
    """返回每个模型一行：年份、污染物、省份、站号、样本天数、测试集 R² 和 RMSE、OOB R²。"""
    root = Path(run_dir) / "WeatherRemove_Data"
    parts = []
    for path in sorted(root.glob("*/*/*/model_statistics.csv")):
        year, pol, prov = path.relative_to(root).parts[:3]
        t = pd.read_csv(path, usecols=COLUMNS, dtype={"Station_Code": str})
        t.insert(0, "省份", prov)
        t.insert(0, "污染物", pol)
        t.insert(0, "年份", int(year))
        parts.append(t)
    if not parts:
        raise ValueError(f"{root} 下没有 model_statistics.csv")
    models = pd.concat(parts, ignore_index=True)
    if models.duplicated(["年份", "污染物", "Station_Code"]).any():
        raise ValueError("同一站、同一年、同一污染物出现了不止一个模型")
    expected = json.loads((Path(run_dir) / "dual_baselines/run.json").read_text(encoding="utf-8"))["拟合站年污染物数"]
    if len(models) != expected:
        raise ValueError(f"读到 {len(models)} 个模型，与运行记录的 {expected} 个不一致")
    return models


def describe(group):
    r2 = group["test_r_squared"]
    return pd.Series({
        "模型数": len(group),
        "样本天数_中位数": group["n_obs"].median(),
        "测试集R2_中位数": r2.median(),
        "测试集R2_P25": r2.quantile(0.25),
        "测试集R2_P75": r2.quantile(0.75),
        "测试集R2为负_pct": (r2 < 0).mean() * 100,
        "测试集RMSE_中位数": group["test_rmse"].median(),
        "OOB_R2_中位数": group["oob_r_squared"].median(),
    })


def summarize(models, pollutants):
    """污染物 × 年份的汇总，另加各污染物全部年份、全部污染物全部年份两类行。RMSE 单位随污染物。"""
    years = f"{models['年份'].min()}—{models['年份'].max()}"
    rows = []
    for pol in [*pollutants, ALL]:
        sub = models if pol == ALL else models[models["污染物"] == pol]
        if sub.empty:
            continue
        unit = "—" if pol == ALL else UNITS.get(pol, "µg/m³")
        row = {"污染物": pol, "年份": years, "RMSE单位": unit, **describe(sub)}
        if pol == ALL:
            row["测试集RMSE_中位数"] = float("nan")   # 各污染物单位和量级不同，合在一起的 RMSE 没有意义
        rows.append(row)
        if pol != ALL:
            for year, g in sub.groupby("年份"):
                rows.append({"污染物": pol, "年份": str(year), "RMSE单位": unit, **describe(g)})
    out = pd.DataFrame(rows)
    out["模型数"] = out["模型数"].astype(int)
    return out


def rf_performance(run_dir, pollutants):
    models = collect(run_dir)
    unknown = set(models["污染物"]) - set(pollutants)
    if unknown:
        raise ValueError(f"模型里有配置之外的污染物：{sorted(unknown)}")
    return summarize(models, pollutants), len(models)
