# 随机森林去气象与年度双基线

研究期为 2020—2025 年，污染物包括 O₃、PM₂.₅、PM₁₀、SO₂、NO₂、CO。程序在站点上完成气象归一化，分别从观测和归一化的日浓度序列计算区域年度基线。

[城市结果](../result/dual_baselines/city/annual.csv) · [省级结果](../result/dual_baselines/province/annual.csv) · [六区结果](../result/dual_baselines/cluster/annual.csv) · [区域名录](city_groups.csv)

## 运行

使用 Python 3.11 和 R。在 R 控制台安装 `dplyr`、`rmweather`、`ranger`、`ggplot2`、`purrr`，确保终端可以调用 `Rscript`。本次计算使用 R 4.6.2、rmweather 0.2.63 和 ranger 0.18.0。

在 `code6.0` 目录运行以下命令。

```sh
python -m pip install -r requirements.txt
python main.py
```

[config.yaml](config.yaml) 分别选择污染物、空间尺度和权重。各项可保留一个或多个值。

```yaml
pollutants: [O3, PM25, PM10, SO2, NO2, CO]
levels: [city, province, cluster]
weights: [station, city]
```

## 本地输入

`code6.0/`、`data/`、`result/` 位于同一任务目录。研究数据在本地准备。

| 文件位置 | 格式 |
| --- | --- |
| `data/StationList/StationList.csv` | 监测点编码、监测点名称、城市、省份、经度、纬度 |
| `data/MeteorologicalData/<年>/<污染物>/` | 一张 CSV，首列为监测点编码，其余列为逐日浓度，列名为日期。目录名用 O3、PM25、PM10、SO2、NO2 或 CO |
| `data/MeteorologicalData/<年>/<气象变量>/` | PRS、RHU、TEM、WIN 各一张 CSV，沿用 6.0 的气象站逐日数据格式 |

首次运行自动配对、训练并汇总。再次运行会复用 `result/Matched_Data/` 和 `result/WeatherRemove_Data/` 中的逐站文件，核对站号、日期、浓度与样本量。若替换原始日表或站点名录，先把这两个中间目录另存到任务目录之外，程序会从新数据重新生成。

## 计算方法

1. 每个站按年份、污染物独立训练随机森林，使用 300 棵树、300 次重抽样，随机种子为 42。固定目标日期趋势，重抽其他输入。当前训练入口直接调用 `rmweather::rmw_do_all`。
2. 使用 `all_valid`，保留有效日数至少 100 天且完成拟合的站。观测值来自 6.0 配对表，包含配对阶段的插值。两条序列使用相同的站日。
3. 按[地名映射](city_aliases.csv)归并站点。城市只计算一次城内有效站点的日均值。省级和区域按 `weights` 分别计算。`station` 对当日有效站点等权，`city` 对当日有数据的城市等权。未列入六区的城市仍参与本省计算。
4. 两套 6.0 算法均从首个有效日开始筛查，分别进行 3σ 筛选、排序和拐点识别。原始基线回归至 N，累计 10 个 R² 达到 0.95 后修尾，第二拐点偏移为 +2。去气象基线回归至 N−1，累计 5 个 R² 达到 0.95 后修尾，第二拐点偏移为 +1。
5. 去气象基线占比为 100 × 去气象基线 ÷ 原始基线。归一化相对变化为 100 减去该占比。正值表示归一化后基线降低，负值表示升高。该指标不能直接解释为排放源贡献率。

## 空间范围

按生态环境部[《2026 年 10 月全国城市空气质量报告》说明 1](https://www.mee.gov.cn/hjzl/dqhj/cskqzlzkyb/202611/W020261127502400517106.pdf#page=8)，将六个地理分区固定用于研究期内所有年份。报告另列的其他重点城市保留在城市和省级表。

| 区域 | 名录城市数 |
| --- | ---: |
| 京津冀及周边地区 | 38 |
| 长三角地区 | 31 |
| 汾渭平原 | 13 |
| 成渝地区 | 16 |
| 长江中游城市群 | 21 |
| 珠三角地区 | 9 |

## 输出

全量年度表写入 `result/dual_baselines/<尺度>/annual.csv`。每个年份、污染物、空间单元和权重组合一行。仅计算部分组合时另存到 `result/runs/<污染物>_<尺度>_<权重>/`。O₃ 使用日最大 8 小时平均浓度，其他污染物使用日均值。CO 的单位为 mg/m³，其余为 µg/m³。

`run.json` 记录研究范围、方法和年度表校验值。区域日表及 `audit.csv` 只保存在本地。运行 `python -m unittest discover -v` 可使用合成数据测试，无需研究数据。
