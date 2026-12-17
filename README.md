# Air Quality Baselines

计算中国城市、省级地区和重点区域的年度污染基线，比较气象归一化前后的变化。研究覆盖 2020—2025 年的 O₃、PM₂.₅、PM₁₀、SO₂、NO₂ 和 CO。

## 01 · 随机森林双基线

| 年度结果 | 范围 | 每日汇总方法 |
| --- | --- | --- |
| [城市](01-rf-dual-baseline/result/dual_baselines/city/annual.csv) | 337 个城市统计单元 | 城内有效监测站等权 |
| [省级](01-rf-dual-baseline/result/dual_baselines/province/annual.csv) | 31 个省级地区 | 省内监测站等权、城市等权 |
| [区域](01-rf-dual-baseline/result/dual_baselines/cluster/annual.csv) | 六个区域，128 座城市 | 区域内监测站等权、城市等权 |

[区域名录](01-rf-dual-baseline/code6.0/city_groups.csv)采用生态环境部[《2026 年 10 月全国城市空气质量报告》说明 1](https://www.mee.gov.cn/hjzl/dqhj/cskqzlzkyb/202611/W020261127502400517106.pdf#page=8)的地理分组，六年使用同一份名单。

## 运行

按 [01 运行说明](01-rf-dual-baseline/code6.0/README.md) 准备本地日表和 R 环境后，在仓库根目录执行以下命令。

```sh
cd 01-rf-dual-baseline/code6.0
python -m pip install -r requirements.txt
python main.py
```

[配置文件](01-rf-dual-baseline/code6.0/config.yaml)可选择污染物、空间尺度和权重。默认计算六项污染物、三个尺度，省级和区域表按“权重”列区分两种日均值。原始数据、逐站模型输出和逐日序列均保存在本地。
