"""Optional batched rmweather execution, with per-province restart points."""
import csv
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from dataConvert import digest, publish
from weatherRemove import HERE


def signature(matched, pol):
    sources = [digest(HERE / name) for name in
               ("weather_analysis.R", "rf_batch.R", "rf_fast.R", "rf_predict.c")]
    return [digest(matched), *sources, pol, 2]


def outputs(folder):
    return [digest(folder / name) for name in ("analysis_results.csv", "model_statistics.csv")]


def train_batch(tasks, library, rscript):
    env = dict(os.environ, TZ="Asia/Shanghai")
    if os.name == "nt":
        for key in ("LC_CTYPE", "LC_ALL", "LANG"):
            if env.get(key) == "C.UTF-8":
                env.pop(key)
    with TemporaryDirectory() as tmp:
        job = Path(tmp) / "tasks.csv"
        with job.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["input", "output", "pollutant"])
            for source, folder, pol, _ in tasks:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "training.pending").touch()
                writer.writerow([source, folder / "analysis_results.csv", pol])
        log = tasks[0][1] / "batch.log"
        count = 0
        with log.open("wb") as stream, subprocess.Popen(
            [rscript, "--vanilla", str(HERE / "rf_batch.R"), str(library), str(job)],
            env=env, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        ) as child:
            for line in child.stdout:
                stream.write(line)
                if not line.startswith(b"FINISHED "):
                    continue
                if int(line.split()[1]) != count + 1:
                    raise RuntimeError(f"RF 进度异常，见 {log}")
                source, folder, pol, sig = tasks[count]
                mark = folder / "completed.json"
                stage = mark.with_suffix(".tmp")
                stage.write_text(json.dumps(sig + outputs(folder)), encoding="utf-8")
                publish(stage, mark)
                (folder / "training.pending").unlink(missing_ok=True)
                count += 1
                print("完成", folder, flush=True)
        if child.returncode or count != len(tasks):
            raise RuntimeError(f"RF 批处理异常，见 {log}")


def fit_fast(keys, matched, weather, library, jobs):
    rscript = shutil.which("Rscript")
    library = Path(library).resolve(strict=True)
    if not rscript:
        raise RuntimeError("未找到 Rscript")
    work = []
    for y, province, pol in keys:
        rel = Path(str(y)) / pol / province
        src = matched / rel / f"matched_data_with_{pol}.csv"
        folder = weather / rel
        mark = folder / "completed.json"
        sig = signature(src, pol)
        if mark.is_file():
            if json.loads(mark.read_text(encoding="utf-8")) != sig + outputs(folder):
                raise ValueError(f"{folder} 已有结果或输入发生变化，请指定独立的训练目录")
            continue
        if (folder / "analysis_results.csv").exists():
            raise ValueError(f"{folder} 已有未校验的逐站输出，请不要覆盖")
        work.append((src, folder, pol, sig))
    # Interleave large and small provinces to balance batches.
    work.sort(key=lambda task: -task[0].stat().st_size)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        tasks = []
        for offset in range(0, len(work), jobs * 24):
            for i in range(jobs):
                group = work[offset + i:offset + jobs * 24:jobs]
                if group:
                    tasks.append(pool.submit(train_batch, group, library, rscript))
        for task in tasks:
            task.result()
