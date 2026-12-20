"""核查固定名录内颗粒物爆表记录。只重算命中剔除规则的日均，不改原文件。"""
import math
import re
from collections import defaultdict
from pathlib import PurePosixPath
from zipfile import ZipFile

import numpy as np
import pandas as pd

# 项目保守质控规则（µg/m³），不是设备统一量程。沙尘时个别站可同步过万。
PM_TYPES = {b"PM2.5": "PM25", b"PM10": "PM10"}
REVIEW_PM = 10_000
REJECT_PM = 100_000
DIGITS = bytes.maketrans(b"0123456789", b"0" * 10)
LOG_FIELDS = ["日期", "小时", "监测点编码", "污染物", "异常小时值", "处理", "剩余小时数", "重算日均"]


def check_pm_day(blob, day, station_set, pollutants):
    """读取项目的 china_sites 宽表；每日 O3_8h 等其他产品不参与颗粒物日均。"""
    lines = blob.splitlines()
    codes = lines[0].decode("utf-8-sig").strip().split(",")
    if codes[:3] != ["date", "hour", "type"]:
        raise ValueError(f"{day} 小时表表头不符")
    codes = codes[3:]
    rows = defaultdict(dict)
    flagged = []
    stamp = day.strftime("%Y%m%d").encode()
    for line in lines[1:]:
        if not line.strip():
            continue
        date, hour, field, payload = line.split(b",", 3)
        pol = PM_TYPES.get(field)
        if pol is None or pol not in pollutants:
            continue
        h = int(hour)
        if date != stamp or h not in range(24) or h in rows[pol]:
            raise ValueError(f"{day} {pol} 小时键异常或重复")
        rows[pol][h] = payload
        # 避免给每个小时的数千个普通数值创建对象。科学计数法也必须检查。
        if (b"0" * len(str(REVIEW_PM)) not in payload.translate(DIGITS)
                and b"e" not in payload and b"E" not in payload):
            continue
        values = payload.split(b",")
        if len(values) != len(codes):
            raise ValueError(f"{day} {h} {pol} 小时表列数不同")
        for col, value in enumerate(values):
            if value and float(value) >= REVIEW_PM and codes[col] in station_set:
                if codes.count(codes[col]) != 1:
                    raise ValueError(f"{day} 异常小时所属站号重复 {codes[col]}")
                flagged.append((pol, col, h, float(value)))
    edits = defaultdict(dict)
    log = []
    for pol, col, h, value in flagged:
        count, new = "", ""
        action = "保留并标记"
        if value >= REJECT_PM:
            # 使用原口径，按有值实测小时求平均，无剩余实测则保持缺失。
            valid = []
            for payload in rows[pol].values():
                record = payload.split(b",")[col]
                if record and 0 <= float(record) < REJECT_PM:
                    valid.append(float(record))
            count = len(valid)
            new = math.fsum(valid) / count if count else np.nan
            edits[pol][(codes[col], day)] = new
            action = "剔除该小时"
        log.append([day.date().isoformat(), h, codes[col], pol, value, action, count, new])
    return edits, log


def check_hourly(path, year, station_codes, pollutants):
    changes, log = defaultdict(dict), []
    if not set(pollutants).intersection(PM_TYPES.values()):
        return changes, log
    codes = set(station_codes)
    with ZipFile(path) as archive:
        members = {}
        for entry in archive.infolist():
            match = re.fullmatch(r"china_sites_(\d{8})\.csv", PurePosixPath(entry.filename).name)
            if not match:
                continue
            day = pd.Timestamp(match[1])
            if day in members or day.year != year:
                raise ValueError(f"{path} 日期重复或年份不符 {day.date()}")
            members[day] = entry
        expected = pd.date_range(f"{year}-01-01", f"{year}-12-31")
        if set(expected) != set(members):
            raise ValueError(f"{path} 未覆盖该年所有逐日小时文件，无法完整核查")
        for day in expected:
            edits, warnings = check_pm_day(archive.read(members[day]), day, codes, pollutants)
            for pol, mapping in edits.items():
                changes[pol].update(mapping)
            log.extend(warnings)
    return changes, log


def clean_daily(value_path, station_codes, year, pollutant, corrections):
    raw = pd.read_csv(value_path, index_col=0)
    if not raw.index.is_unique or raw.index.hasnans:
        raise ValueError("污染物日表站号重复或缺失")
    raw.columns = pd.to_datetime(raw.columns, format="%Y-%m-%d")
    if not raw.columns.is_unique or not (raw.columns.year == year).all():
        raise ValueError("污染物日表日期重复或年份不符")
    raw = raw.reindex(station_codes).astype(float)
    raw.index.name = "Station_Code"
    before = raw.count(axis=1)
    dirty = (raw < 0) | (raw.notna() & ~np.isfinite(raw))
    if pollutant in PM_TYPES.values():
        dirty |= raw >= REJECT_PM
    raw = raw.mask(dirty)
    for (code, day), repaired in corrections.items():
        if code not in raw.index or day not in raw.columns:
            raise ValueError(f"质控记录与日表无法对应 {code} {day}")
        # 上游未发布的日值不因本次纠错而新增。
        if pd.notna(raw.at[code, day]) or dirty.at[code, day]:
            raw.at[code, day] = repaired
            dirty.at[code, day] = True
    return raw, before, dirty.sum(axis=1)
