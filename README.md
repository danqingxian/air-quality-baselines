# Air Quality Baselines

研究 2020—2025 年中国城市、省级地区和城市群的污染浓度基线。逐站随机森林去气象后，分别计算观测序列与气象归一化序列的年度基线，比较二者的相对变化。

## 01 · 年度双基线结果

研究期覆盖六年，污染物包括 O₃、PM₂.₅、PM₁₀、SO₂、NO₂ 和 CO。下表中的一组对应一个年份、污染物、区域和权重组合。每组包含原始基线、去气象基线、相对变化和覆盖情况。

| 下载年度 CSV | 空间范围 | 权重 | 有双基线的组数 / 总组数 |
| --- | --- | --- | ---: |
| [城市](01-rf-dual-baseline/result/dual_baselines/city/annual.csv) | 337 个城市统计单元 | 城内监测站等权 | 12,017 / 12,132 |
| [省级](01-rf-dual-baseline/result/dual_baselines/province/annual.csv) | 31 个省级地区 | 监测站等权、城市等权 | 2,232 / 2,232 |
| [城市群](01-rf-dual-baseline/result/dual_baselines/cluster/annual.csv) | 京津冀、长三角、珠三角 | 监测站等权、城市等权 | 216 / 216 |

[运行参数与校验值](01-rf-dual-baseline/result/dual_baselines/run.json) · [计算方法、区域名单与数据格式](01-rf-dual-baseline/code6.0/README.md)

城市表保留 115 组空值，其中 79 组没有拟合站，36 组的拟合站在省级筛选时全部被排除。省级和城市群有结果的组合也可能缺日或缺少成员城市。三个尺度共有 99 组至少一条基线采用的天数少于 10 天。请结合“核查提示”列使用这些研究结果。

新版将两条日序列按同一批入选站和相同权重汇总，再分别计算基线。历史省级 O₃、PM₂.₅ 结果使用独立原始基线表。若需复现旧表，使用 `--legacy`。

## 运行

在仓库根目录执行以下命令。查看参数和运行合成数据测试无需研究数据。

```sh
cd 01-rf-dual-baseline/code6.0
python -m pip install -r requirements.txt
python main.py --help
python -m unittest discover -v
```

按 [01 说明](01-rf-dual-baseline/code6.0/README.md) 准备站点、气象与污染物日表及 R 环境后，使用 `python main.py --refit --jobs 2` 生成缺失的逐站结果并计算双基线。已有完整逐站结果时可以直接运行以下命令。

```sh
python main.py
python main.py --year 2025 --pollutant O3 PM2.5 --level province cluster --weight station city
```

## 仓库结构

每项任务保留 `code6.0/`、`data/`、`result/` 三个目录。01 发布源码、区域配置、年度汇总表和运行记录。原始数据、逐站预测、区域日表、缓存和日志仅保存在本地。

| 任务 | 状态 |
| --- | --- |
| [01-rf-dual-baseline](01-rf-dual-baseline/) | 随机森林双基线，已完成六年六项污染物的三种尺度计算 |
| [02-plan-a](02-plan-a/) | 预留 |
| [03-plan-b](03-plan-b/) | 预留 |
