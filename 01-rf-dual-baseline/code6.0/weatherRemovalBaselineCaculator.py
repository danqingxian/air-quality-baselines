"""对每个空间单元的逐日浓度独立计算基线及其相对变化。"""
import math
from datetime import date, timedelta
from statistics import fmean, pstdev

from dataConvert import finite


TRIM_POINTS = (5, 10)


def cumulative_r2(values, trim_points=5):
    """复现 weatherRemovalBaselineCaculator 的 2…N-1 累积回归与修尾规则。"""
    if trim_points not in TRIM_POINTS:
        raise ValueError("修尾所需达标点数只能选 5 或 10")
    scores = []
    sy = syy = sxy = 0.0
    for n, y in enumerate(values[:-1], 1):
        y -= values[0]
        sy += y
        syy += y * y
        sxy += n * y
        if n < 2:
            continue
        xx = n * (n*n - 1) / 12
        yy = syy - sy*sy / n
        xy = sxy - (n+1)*sy / 2
        scores.append(min(1., xy*xy / (xx*yy)) if yy > 0 else 0.)
    if sum(r >= .95 for r in scores) >= trim_points:
        while scores and scores[-1] < .95:
            scores.pop()
    return scores


def ks(left, right):
    """两段已经按浓度升序切分。仅交界浓度并列时 K-S 距离可能小于 1。"""
    if left[-1] < right[0]:
        return 1.
    return max(1 - left.count(left[-1])/len(left), 1 - right.count(right[0])/len(right))


def baseline(values, trim_points=5):
    """索引偏移、短段回退及平局选择沿用 6.0 的去气象基线算法。"""
    values = [finite(x) for x in values]
    if len(values) < 30:
        raise ValueError("有效浓度不足 30 天")
    mean, sd = fmean(values), pstdev(values)
    ordered = sorted(x for x in values if mean-3*sd <= x <= mean+3*sd)
    if len(ordered) < 30 or ordered[0] == ordered[-1]:
        raise ValueError("去极值后有效日不足或浓度恒定，无法识别拐点")
    scores = cumulative_r2(ordered, trim_points)
    first = scores.index(max(scores[len(scores)//6:]))
    second = first
    latter = cumulative_r2(ordered[first+1:len(scores)], trim_points)
    if len(latter) >= 5:
        j = latter.index(max(latter[len(latter)//6:]))
        if len(latter)//6 + 2 < j < len(latter) - 3:
            second = first + 1 + j
    a, b, c = ordered[:first+1], ordered[first+1:second+1], ordered[second+1:]
    label, index = "单拐点", first
    if second != first:
        label = "第一（短段）"
        if min(len(a), len(b), len(c)) >= 10:
            d1, d2 = ks(a, b), ks(b, c)
            if d1 < d2:
                label = "第一"
            else:
                label, index = ("第二（平局）" if d1 == d2 else "第二"), second
    return fmean(ordered[:index+1]), index+1, label


def percentages(raw, norm):
    if not math.isfinite(raw) or raw <= 0:
        raise ValueError("原始基线须为有限正数")
    share = 100 * finite(norm) / raw
    return share, 100 - share


def results(key, raw, group):
    year, prov, pol = key
    daily = group["daily"]
    dates = {d for d, *_ in daily}
    start, end = date(year, 1, 1), date(year+1, 1, 1)
    calendar = {(start + timedelta(days=i)).isoformat() for i in range((end-start).days)}
    if not dates <= calendar or len(dates) != len(daily):
        raise ValueError(f"省级序列日期异常 {key}")
    norm, n, label = baseline(row[3] for row in daily)
    share, change = percentages(raw, norm)
    notes = []
    if group["skip"]:
        notes.append(f'{len(group["skip"])}站不足100天')
    if group["dropped"]:
        notes.append(f'旧规则筛掉{len(group["dropped"])}站')
    if calendar - dates:
        notes.append(f"缺{len(calendar-dates)}天")
    check = [*key, " ".join(group["skip"]), " ".join(group["dropped"]), " ".join(sorted(calendar-dates))]
    alternate = []
    if group["alternate"]:
        alt = baseline(group["alternate"])[0]
        alt_pct = percentages(raw, alt)[1]
        alternate = [*key, norm, change, alt, alt_pct, "是" if change*alt_pct < 0 else "否"]
    annual = [*key, raw, norm, share, change, group["paired"], group["fitted"],
              group["kept"], len(daily), n, label, group["r2"], " / ".join(notes)]
    return annual, check if notes else [], alternate
