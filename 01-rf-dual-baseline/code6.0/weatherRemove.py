"""对每个省、年份和污染物组合调用一次 R，沿用固定的随机森林参数。"""
import json
import os
import shutil
import subprocess
from pathlib import Path

from dataConvert import digest

HERE = Path(__file__).resolve().parent


def fit(matched, target, pol):
    """每轮是独立省年污染物，整省逐站运行。只复用本轮输出中输入和参数一致的完整任务。"""
    target.mkdir(parents=True, exist_ok=True)
    script = HERE / "weather_analysis.R"
    mark = target / "completed.json"
    prediction = target / "analysis_results.csv"
    statistics = target / "model_statistics.csv"
    pending = target / "training.pending"
    if pending.exists():
        raise ValueError(f"检测到上次训练中断，请检查 {target} 中的训练日志")
    if prediction.is_file() and statistics.is_file():
        return  # 汇总前由 city_days 核验配对表、有效日和每个站日的观测。
    if mark.exists() or prediction.exists() or statistics.exists():
        raise ValueError(f"{target} 逐站输出不完整，请先核对该目录")
    signature = [digest(matched), digest(script), pol, 2]
    r = shutil.which("Rscript")
    if not r:
        raise RuntimeError("重训需要 Rscript 和 R 包。未找到 Rscript，请查看 README.md。")
    env = dict(os.environ, TZ="Asia/Shanghai")
    if os.name == "nt":
        for lang in ("LC_CTYPE", "LC_ALL", "LANG"):
            if env.get(lang) == "C.UTF-8":
                env.pop(lang)
    log = target / "training.log"
    pending.touch()
    with log.open("wb") as stream:
        status = subprocess.run([r, "--vanilla", str(script), str(matched), str(prediction),
                                 pol, str(target), "FALSE", "2"], env=env, cwd=target,
                                stdout=stream, stderr=subprocess.STDOUT)
    if status.returncode:
        raise RuntimeError(f"R 训练失败，详见 {log}")
    mark.write_text(json.dumps(signature + [digest(prediction), digest(statistics)]), encoding="utf-8")
    pending.unlink(missing_ok=True)
