"""6.0 去气象基线及两种基线的相对变化。"""
import math

import numpy as np
from scipy.stats import linregress

from baselineCaculator import choose, peak, trim
from dataConvert import finite


def cumulative_r2(ordered):
    """去气象基线从前 2 个拟合到前 N−1 个，累计 5 个达标点才修尾。"""
    scores = []
    for n in range(2, len(ordered)):
        scores.append(linregress(np.arange(n), ordered[:n]).rvalue ** 2)
    return trim(scores, 5)


def baseline(values):
    daily = np.asarray(list(values), dtype=float)
    daily = daily[~np.isnan(daily)]
    if len(daily) < 10:
        raise ValueError("去气象浓度不足 10 天")
    mean, sd = daily.mean(), daily.std(ddof=0)
    ordered = np.sort(daily[(daily >= mean - 3 * sd) & (daily <= mean + 3 * sd)])
    if len(ordered) < 30:
        raise ValueError("去气象浓度去极值后不足 30 天")
    scores = cumulative_r2(ordered)
    first = peak(scores)
    second = first
    latter = cumulative_r2(ordered[first + 1:len(scores)])
    if len(latter) >= 5:
        j = peak(latter)
        if len(latter) // 6 + 2 < j < len(latter) - 3:
            second = first + 1 + j
    return choose(ordered, first, second)


def percentages(raw, norm):
    if not math.isfinite(raw) or raw <= 0:
        raise ValueError("原始基线须为有限正数")
    share = 100 * finite(norm) / raw
    return share, 100 - share
