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
    signature = [digest(matched), digest(script), pol, 2]
    prediction = target / "analysis_results.csv"
    statistics = target / "model_statistics.csv"
    if mark.is_file() and prediction.is_file() and statistics.is_file():
        if json.loads(mark.read_text(encoding="utf-8")) == signature + [digest(prediction), digest(statistics)]:
            print("  已完成，继续下一组。", flush=True)
            return
        raise ValueError(f"{target} 输入或旧结果已变化，请在 config.yaml 中指定新的 WeatherRemove_Data 目录")
    if mark.exists() or prediction.exists() or statistics.exists():
        raise ValueError(f"{target} 已有归档或不完整输出，重训请在 config.yaml 中指定新的 WeatherRemove_Data 目录")
    r = shutil.which("Rscript")
    if not r:
        raise RuntimeError("重训需要 Rscript 和 R 包。未找到 Rscript，请查看 README.md。")
    env = dict(os.environ, TZ="Asia/Shanghai")
    if os.name == "nt":
        for lang in ("LC_CTYPE", "LC_ALL", "LANG"):
            if env.get(lang) == "C.UTF-8":
                env.pop(lang)
    log = target / "training.log"
    pending = target / "training.pending"
    pending.touch()
    with log.open("wb") as stream:
        status = subprocess.run([r, "--vanilla", str(script), str(matched), str(prediction),
                                 pol, str(target), "FALSE", "2"], env=env, cwd=target,
                                stdout=stream, stderr=subprocess.STDOUT)
    if status.returncode:
        raise RuntimeError(f"R 训练失败，详见 {log}")
    mark.write_text(json.dumps(signature + [digest(prediction), digest(statistics)]), encoding="utf-8")
    pending.unlink(missing_ok=True)
