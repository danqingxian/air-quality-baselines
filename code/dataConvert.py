"""核对逐站 RF 文件，将观测和去气象浓度汇总成配对城市日值。"""
import csv
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def finite(x):
    value = float(x)
    if not math.isfinite(value):
        raise ValueError(f"存在非有限数值 {x!r}")
    return value


def save(path, header, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(records)


def publish(staged, target):
    """通常原子替换。部分 Windows 临时目录无法执行重命名，改用复制。"""
    try:
        staged.replace(target)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 650:
            raise
        from shutil import copyfile
        copyfile(staged, target)
        staged.unlink()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def city_days(year, province, pol, sites, src, folder):
    """all_valid。所有拟合成功且至少有 100 个有效日的站都参加当日平均。"""
    predictions = folder / "analysis_results.csv"
    stats = folder / "model_statistics.csv"
    hashes = [digest(p) for p in (src, predictions, stats)]
    mark = folder / "completed.json"
    if (folder / "training.pending").exists():
        raise ValueError(f"训练未完成 {folder}")
    if mark.is_file():
        signature = json.loads(mark.read_text(encoding="utf-8"))
        # 不同导出版本的脚本签名长度可不同，配对表、污染物和两个输出必须相符。
        if (not isinstance(signature, list) or len(signature) < 6 or signature[0] != hashes[0]
                or signature[-4:] != [pol, 2, *hashes[1:]]):
            raise ValueError(f"配对表或 RF 结果校验失败 {folder}")

    key = year, province, pol
    begin = date(year, 1, 1)
    dates = {(begin + timedelta(days=i)).isoformat()
             for i in range((date(year + 1, 1, 1) - begin).days)}
    days = defaultdict(dict)
    with src.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        cols = next(reader)
        st, dt, pr, po, val, wind = map(cols.index, ["Station_Code", "Date", "Province", "v1", pol, "Mean_Wind_Speed"])
        for line in reader:
            s, d = line[st], line[dt]
            if (s not in sites or line[pr] != province or line[po] != pol or
                    d not in dates or d in days[s]):
                raise ValueError(f"配对表分组或重复站日异常 {key} {s} {d}")
            days[s][d] = None if line[wind] in ("", "NA") or line[val] in ("", "NA") else finite(line[val])
    eligible = {s: {d for d, value in ds.items() if value is not None} for s, ds in days.items()}
    eligible = {s: ds for s, ds in eligible.items() if len(ds) >= 100}
    models = list(rows(stats))
    counts = {r["Station_Code"]: int(r["n_obs"]) for r in models}
    if len(counts) != len(models) or counts != {s: len(ds) for s, ds in eligible.items()}:
        raise ValueError(f"拟合站或有效日数不符 {key}")
    if any(int(r["oob_n_trees"]) != 300 for r in models):
        raise ValueError(f"非 300 棵树的 RF 输出 {key}")
    values = defaultdict(lambda: defaultdict(list))
    with predictions.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        cols = next(reader)
        st, dt, pr, po, val, h = map(cols.index, ["Station_Code", "Date", "Province", "v1", pol, "human_effect"])
        for line in reader:
            s, d = line[st], line[dt]
            if line[pr] != province or line[po] != pol or d not in eligible.get(s, ()):
                raise ValueError(f"逐站结果错配或有重复站日 {key} {s} {d}")
            eligible[s].remove(d)
            obs, norm = finite(line[val]), finite(line[h])
            if not math.isclose(days[s][d], obs, abs_tol=1e-8):
                raise ValueError(f"观测值和配对输入不一致 {key} {s} {d}")
            values[sites[s]][d].append((obs, norm))
    if any(eligible.values()):
        raise ValueError(f"逐站结果缺行 {key}")
    cities = {}
    for city, series in values.items():
        # 保留城市每日站数和浓度和，汇总时按站数或按城市数分别求均值。
        cities[city] = {d: (len(pairs), math.fsum(x for x, _ in pairs), math.fsum(y for _, y in pairs))
                        for d, pairs in series.items()}
    audit = [year, province, pol, len(days), len(counts), sum(counts.values()), len(cities), *hashes]
    return cities, audit
