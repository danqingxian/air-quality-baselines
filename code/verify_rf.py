"""用临时合成站实跑 RF，独立核验逐站随机种子、有效样本和可选的加速路径。"""
import argparse
from datetime import date, timedelta
from math import sin
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import pandas as pd

from dataConvert import save
from rf_batch import fit_fast
from weatherRemove import fit


def sample(code, days):
    for i in range(days):
        row = ["H", code, code, "50001", 29.1, 113.1,
               (date(2024, 1, 1) + timedelta(days=i)).isoformat(),
               985 + i % 23, 57 + i % 17, 19 + 7 * sin(i / 20), 1 + i % 6, 1 + i % 16,
               63 + 10 * sin(i / 4) + i % 7, "O3", True]
        if code == "B":
            if i == 4:
                row[12] = None
            if i == 17:
                row[-1] = False
            if i == 21:
                row[9] = None
        yield row


def read_results(folder):
    frames = []
    for name in ["analysis_results", "model_statistics"]:
        frame = pd.read_csv(folder / f"{name}.csv")
        cols = ["Station_Code"] + (["Date"] if "Date" in frame else [])
        frames.append(frame.sort_values(cols).reset_index(drop=True))
    return frames


def verify(library=None):
    header = ("Province Station_Name Station_Code Station_Number Latitude Longitude Date "
              "Mean_Pressure Mean_Humidity Mean_Temperature Mean_Wind_Speed Max_Wind_Direction "
              "O3 v1 Observed").split()
    check = TestCase()
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        rel = Path("2024/O3/H")
        path = base / "inputs" / rel / "matched_data_with_O3.csv"
        save(path, header, [*sample("A", 116), *sample("B", 103), *sample("C", 99)])
        save(base / "single.csv", header, sample("B", 103))
        fit(path, base / "group", "O3")
        fit(base / "single.csv", base / "single", "O3")
        group, alone = read_results(base / "group"), read_results(base / "single")
        check.assertEqual(group[1].set_index("Station_Code").n_obs.to_dict(), {"A": 116, "B": 100})
        for many, one in zip(group, alone):
            subset = many.loc[many.Station_Code.eq("B")].reset_index(drop=True)
            pd.testing.assert_frame_equal(subset, one, check_exact=True)
        print("通过：每站独立随机种子，B 站有效 100 天，C 站 99 天不参与拟合。")
        if library:
            fit_fast([(2024, "H", "O3")], base / "inputs", base / "fast", library, 1)
            for normal, fast in zip(group, read_results(base / "fast" / rel)):
                pd.testing.assert_frame_equal(normal, fast, check_exact=True)
            print("通过：合成样本的常规和加速预测、统计完全一致。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fast-library", type=Path)
    verify(parser.parse_args().fast_library)
