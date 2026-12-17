# 随机森林去气象与年度双基线

在固定的 1,587 站名录上，按站点、年份、污染物拟合随机森林。观测浓度和去气象浓度按同一规则汇总成区域日序列，再分别识别年度基线。提供城市、省级、城市群三个尺度以及监测站等权、城市等权两种汇总方式。

[城市年度结果](../result/dual_baselines/city/annual.csv) · [省级年度结果](../result/dual_baselines/province/annual.csv) · [城市群年度结果](../result/dual_baselines/cluster/annual.csv) · [运行记录](../result/dual_baselines/run.json)

## 快速使用

在 `01-rf-dual-baseline/code6.0` 目录使用 Python 3.11。

```sh
python -m pip install -r requirements.txt
python main.py --help
python main.py --list-groups
python -m unittest discover -v
```

首次计算先准备下文的原始数据，在 R 控制台执行 `install.packages(c("dplyr", "rmweather", "ranger", "ggplot2", "purrr"))`，确保终端能执行 `Rscript --version`。按需使用下列命令。

```sh
# 首次运行，从日表生成缺失配对表和 RF 结果，再汇总所有组合
python main.py --refit --jobs 2

# 本地已有完整逐站结果，直接复算全部双基线
python main.py

# 只看 2025 年湖北省与省内各城市的 O₃、PM₂.₅，两种省级权重均输出
python main.py --province 湖北 --year 2025 --pollutant O3 PM2.5

# 只看全部政策区域和监测分区，六年，四种污染物，城市等权
python main.py --level cluster --weight city --pollutant PM10 SO2 NO2 CO

# 2024 和 2025 年，所有省份，监测站等权，只算 PM₂.₅
python main.py --level province --weight station --year 2024 2025 --pollutant PM25

# 对比两版长三角名单，选全部拟合站和 5 点修尾
python main.py --group 2018-长三角地区 2023-长三角地区 --pollutant O3 --station-rule all_valid --trim-points 5

# 仅按名录原始省份和地名出城市表
python main.py --city-basis original
```

`config.yaml` 的 `analysis` 段控制默认组合，命令行选项优先。污染物、空间尺度、权重、年份、筛站方式、修尾点数均可多选，用空格或逗号分隔，也可写 `all`。默认输出两种筛站方式和两个修尾门槛组成的四组年度结果。筛选时同时指定这两列，避免重复计数。

| 参数 | 取值 | 说明 |
| --- | --- | --- |
| `--pollutant` | `O3 PM25 PM10 SO2 NO2 CO` | 接受 `PM2.5`、`O₃` 等写法。O₃ 用日最大 8 小时平均，其他用日均。CO 为 mg/m³，其余为 µg/m³ |
| `--level` | `city province cluster` | 城市、省级、城市群 |
| `--weight` | `station city` | 监测站等权、城市等权。单城内两种算法相同，城市表只出一份站均值结果 |
| `--year` | 2020 至 2025 | 默认六年，逐年识别拐点 |
| `--province` | 如 `湖北` | 仅筛选城市和省级。指定单省时自动跳过默认城市群，显式同时要求城市群时会报错 |
| `--station-rule` | `max_days all_valid` | 同省同年同污染物有效日数达到最多的拟合站，或全部有效日数 ≥ 100 的拟合站 |
| `--trim-points` | `5 10` | 累计 R² ≥ 0.95 的点数达到所选门槛后，移除末尾连续不达标的点。达标点不要求连续 |
| `--group` | 版本化区域全名 | 可用空格分隔多组，默认只输出区域结果。用 `--list-groups` 查看可用名称 |
| `--city-basis` | `merged original` 二选一 | 默认按别名表归并。选 original 时按原始地名输出，仅适用于城市 |
| `--group-file` | 自定义 CSV 路径 | 直接替换默认城市群表，可自行选择区域。支持跨省，一城可属多组 |
| `--refit`、`--jobs` | 开关、1 至 12 | 按需补齐缺失的逐站 RF 输出，默认 1 个 R 进程，每进程 2 个线程 |
| `--out` | 独立报告目录 | 只改变报告位置。默认全量与筛选运行分开，避免相互覆盖 |

## 数据格式

`code6.0/`、`data/` 与 `result/` 同级。配置中的相对路径从 `code6.0/` 解析。公开仓库提供汇总表、配置和源码，以下原始数据需另行准备。

| 路径 | 内容 |
| --- | --- |
| `data/StationList/StationList.csv` | 固定站点名录，含监测点编码、名称、城市、省份、经度和纬度 |
| `data/MeteorologicalData/<年>/<变量>/` | 每个目录一张 CSV。气象为 PRS、RHU、TEM、WIN。污染物目录名与上表英文代码一致，污染物日表首列为站号，其余列按日期展开 |
| `result/Matched_Data/<年>/<污染物>/<省份>/` | `matched_data_with_<污染物>.csv`，站点逐日浓度与气象的配对表 |
| `result/WeatherRemove_Data/<年>/<污染物>/<省份>/` | 逐站 `analysis_results.csv` 和 `model_statistics.csv`。新训练还生成 `completed.json` |
| `result/Convert_Data/City_Daily/` | 由配对表、逐站结果和城市映射校验后生成的本地缓存 |

已有配对表、逐站结果和站点名录时无需运行 R。O₃ 和 PM₂.₅ 旧归档若没有完成标记，需同时提供 `result/Convert_Data/RF省日缓存.json` 核实配对表。其他污染物需保留训练时生成的完成标记。换原始日表或站点名录时，在 `config.yaml` 中给 `Matched_Data` 和 `WeatherRemove_Data` 指定新的目录，避免复用旧配对表。改变权重或城市群成员无需重训。

## 计算方法

1. 沿用 6.0 的气象匹配与插值。每站逐年、逐污染物训练 RF，300 棵树、300 次重抽样，种子 42，归一化保留日期趋势。站点少于 100 个有效日跳过拟合。`max_days` 保留同省、同年、同污染物有效天数最多的所有拟合站，`all_valid` 保留全部合格拟合站。同一种筛站方式下，各尺度共用同一批入选站。
2. 以 6.0 配对表中的观测列和同站同日 RF 去气象值作为两路输入。监测站等权对区域当日有效站直接求均值。城市等权先在每城内求站均值，再对当日有值的各城市求均值。两路浓度使用相同分母，缺失不补零。城市群直接从成员城市汇总，不经过省均值。
3. 两条区域日序列使用相同的修尾点数，分别做 3 倍标准差筛选、相对累积频率与累计 R² 拐点识别，沿用 6.0 去气象基线函数的短段回退和 K-S 平局规则。两条基线入选的日期与日数可以不同。先汇总每日浓度再算基线，不能直接平均各城市的年度基线。
4. 去气象基线占比 = 100 × 去气象基线 ÷ 原始基线。归一化相对变化 = 100 − 该占比。正值表示归一化后基线降低，负值表示升高。气象归一化序列仍可能包含自然源、背景和区域传输，百分比不直接表示排放源贡献率。

### 城市与政策区域

[城市别名表](city_aliases.csv)按省份与原城市名归并历史地名、部分县级市等。固定名录有 368 个省份与地名组合，归并为 337 个统计单元。石河子、五家渠分别列出。

| 计算名单 | 成员、来源和口径 |
| --- | --- |
| [policy_groups.csv](policy_groups.csv) | [三轮行动计划、特别排放限值适用范围和传输通道](policy_groups.md) |
| [monitoring_groups.csv](monitoring_groups.csv) | [生态环境部月报六个分区的两版范围](monitoring_groups.md) |
| [historic_groups.csv](historic_groups.csv) | [2012 年规划的三区十群](historic_groups.md) |

默认把每个版本固定用于全部研究年份。按 `--group` 选择区域即可比较同一范围的六年结果。旧版三组示例保留在 [city_groups.csv](city_groups.csv)，可用 `--group-file city_groups.csv` 复算。

自定义 UTF-8 CSV 需要三列 `城市群,省份,城市`。城市可以填原名或归并名，同一分组按归并单元去重。可附加 `地级单元` 校验归并关系。需要在特定分组内细分站点时，使用 `组内单元` 和空格分隔的 `限定站号` 两列，见 2012 年新疆乌鲁木齐城市群示例。

## 输出与核查

全量输出在 `result/dual_baselines/`，筛选运行的默认输出在 `result/runs/<所选参数>/`。公开年度表为 UTF-8 CSV，可下载后用 Excel 打开。

| 文件 | 内容 |
| --- | --- |
| `<city 或 province 或 cluster>/annual.csv` | 年度双基线、相对变化、拐点、基线日数、站点数、覆盖城市数和核查提示 |
| `run.json` | 参数、覆盖情况、输入名录与年度表的 SHA-256 |
| `<尺度>/daily/`、`<尺度>/daily_all_valid/` | 两种筛站规则的日表，按年和污染物保存，仅本地 |
| `reference_check.csv` | 省级监测站等权的现场原始基线与历史表对照，按筛站与修尾参数分列差值，仅本地 |
| `audit.csv` | 各省配对、拟合、入选站数、站点平均测试 R² 和输入文件校验值，仅本地 |

默认程序从两条日序列现场求基线。若本地有下述历史原表，程序自动对照共有的省级 O₃、PM₂.₅ 监测站等权结果。历史值只用于比较，未提供时仍可计算。修尾达标点数决定累计回归的截尾操作，和最终基线采用的天数是不同的字段。

## 原版 01 复算

```sh
python main.py --legacy
python main.py --legacy --year 2025 --province 湖北 --pollutant O3
```

旧版使用 `result/Province_Baseline_Data/原始基线_年均值_1587站.csv` 中的 372 个独立原始基线值和 `result/Convert_Data/RF省日缓存.json`，同时校验配对表。无缓存时读取逐站 RF 输出。结果仍写入 `result/Province_Baseline_Data_With_WeatherRemove/`。旧版只适用于省级监测站等权 O₃、PM₂.₅。

## 可选的批量预测加速

默认走 `rmweather::rmw_do_all`。本批新增 PM₁₀、SO₂、NO₂、CO 使用 R 4.6.2、rmweather 0.2.63、ranger 0.18.0 的批量路径，O₃ 和 PM₂.₅ 复用已归档的逐站结果。批量路径沿用原 RF 训练，预计算目标日期与重抽样供体日的预测组合，再按原顺序抽样。仅支持上述两个 R 包版本。可在 Windows 下用 Zig 0.13 编译，生成的库仅保存在本地。

```sh
zig cc -O3 -shared rf_predict.c -o ../result/rf_predict.dll
python main.py --refit --jobs 2 --fast-lib ../result/rf_predict.dll
```

仅使用自己编译的动态库。中断后再次运行会校验已完成的组。发现不完整或校验失败的组时，应先核对相应目录及日志。
