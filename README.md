# Air Quality Baselines

研究 2020—2025 年中国城市、省级地区和城市群的污染浓度基线。逐站随机森林去气象后，分别计算观测序列与气象归一化序列的年度基线，比较二者的相对变化。

## 01 · 年度双基线结果

研究期覆盖六年，污染物包括 O₃、PM₂.₅、PM₁₀、SO₂、NO₂ 和 CO。每行记录对应一个年份、污染物、区域、权重、筛站方式和修尾门槛的组合。可按这些字段筛选原始基线、去气象基线及其相对变化。

| 下载年度 CSV | 空间范围 | 权重 |
| --- | --- | --- |
| [城市](01-rf-dual-baseline/result/dual_baselines/city/annual.csv) | 337 个城市统计单元 | 城内监测站等权 |
| [省级](01-rf-dual-baseline/result/dual_baselines/province/annual.csv) | 31 个省级地区 | 监测站等权、城市等权 |
| [城市群](01-rf-dual-baseline/result/dual_baselines/cluster/annual.csv) | 按政策版本和统计范围分组 | 监测站等权、城市等权 |

[运行参数与校验值](01-rf-dual-baseline/result/dual_baselines/run.json) · [计算方法、区域名单与数据格式](01-rf-dual-baseline/code6.0/README.md)

## 区域名单

同一份区域名单固定用于 2020—2025 年，便于跨年比较。分组名称中的年份表示名单版本。各版本可能包含同一批城市，不跨表相加。

| 名单 | 用途 | 分组数 |
| --- | --- | ---: |
| [大气污染防治政策](01-rf-dual-baseline/code6.0/policy_groups.md) | 三轮行动计划、行业特别排放限值区及大气污染传输通道 | 24 |
| [重点区域大气污染防治“十二五”规划](01-rf-dual-baseline/code6.0/historic_groups.md) | 京津冀、长三角、珠三角及十个城市群 | 13 |
| [生态环境部月报](01-rf-dual-baseline/code6.0/monitoring_groups.md) | 两版全国城市空气质量排名分区，每版六区 | 12 |

## 运行

在仓库根目录执行以下命令。查看参数和运行合成数据测试无需研究数据。

```sh
cd 01-rf-dual-baseline/code6.0
python -m pip install -r requirements.txt
python main.py --help
python main.py --list-groups
python -m unittest discover -v
```

按 [01 说明](01-rf-dual-baseline/code6.0/README.md) 准备站点、气象与污染物日表及 R 环境后，使用 `python main.py --refit --jobs 2` 生成缺失的逐站结果并计算双基线。已有完整逐站结果时可以直接运行以下命令。

```sh
python main.py
python main.py --year 2025 --pollutant O3 PM2.5 --group 2023-汾渭平原 --weight city --station-rule all_valid --trim-points 5
```

## 仓库结构

每项任务保留 `code6.0/`、`data/`、`result/` 三个目录。01 发布源码、区域配置、年度汇总表和运行记录。原始数据、逐站预测、区域日表、缓存和日志仅保存在本地。

| 任务 | 状态 |
| --- | --- |
| [01-rf-dual-baseline](01-rf-dual-baseline/) | 随机森林双基线，已完成六年六项污染物的三种尺度计算 |
| [02-plan-a](02-plan-a/) | 预留 |
| [03-plan-b](03-plan-b/) | 预留 |
