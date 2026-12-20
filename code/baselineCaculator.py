"""6.0 原始基线。输入只有逐日浓度，首个有效日期也参与计算。"""
import math

import numpy as np
import pandas as pd
from scipy.stats import ks_2samp, linregress


def trim(scores, minimum):
    """6.0 两套程序的修尾操作，达标次数由各自的函数指定。"""
    if sum(r >= 0.95 for r in scores) >= minimum:
        while scores and (scores[-1] < 0.95 or math.isnan(scores[-1])):
            scores.pop()
    return scores


def peak(scores):
    # 沿用 6.0 查找最大值后再从整个序列取首个相同值的位置。
    return scores.index(max(scores[len(scores) // 6:]))


def choose(ordered, first, second):
    """分别按两个候选位置切分，沿用 6.0 短段、K-S 平局及均值规则。"""
    index, label = first, "单拐点"
    if second != first:
        left = ordered[:first + 1]
        middle = ordered[first + 1:second + 1]
        right = ordered[second + 1:]
        label = "第一（短段）"
        if min(len(left), len(middle), len(right)) >= 10:
            dl = ks_2samp(middle, left).statistic
            dr = ks_2samp(middle, right).statistic
            if dl < dr:
                label = "第一"
            else:
                index = second
                label = "第二（平局）" if dl == dr else "第二"
    return float(np.mean(ordered[:index + 1])), index + 1, label


def cumulative_r2(ordered):
    """原始基线从前 2 个拟合到全部 N 个，累计 10 个达标点才修尾。"""
    scores = []
    for n in range(2, len(ordered) + 1):
        scores.append(linregress(range(1, n + 1), ordered[:n]).rvalue ** 2)
    return trim(scores, 10)


def baseline(values):
    # 地区标签已在汇总时分离。3σ 筛查和排序均从第一列日值开始。
    daily = pd.Series(list(values), dtype=float)
    mean, sd = daily.mean(), daily.std(ddof=1)
    ordered = sorted(daily[daily.between(mean - 3 * sd, mean + 3 * sd)].tolist())
    if len(ordered) < 10:
        raise ValueError("原始浓度去极值后不足 10 天")
    scores = cumulative_r2(ordered)
    first = peak(scores)
    second = first
    latter = cumulative_r2(ordered[first + 1:len(scores)])
    if len(latter) >= 10:
        j = peak(latter)
        if len(latter) // 6 + 2 < j < len(latter) - 3:
            second = first + 2 + j
    return choose(ordered, first, second)
