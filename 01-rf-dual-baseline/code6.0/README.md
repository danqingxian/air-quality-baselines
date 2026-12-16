# 省级大气污染物气象归一化与双基线分析

基于固定的 1,587 站名录，使用随机森林估计气象归一化后的逐日浓度，并比较归一化前后的省级年度基线。研究期为 2020—2025 年，覆盖 31 个省级地区。O₃ 使用日最大 8 小时平均浓度，PM₂.₅ 使用日均浓度，单位均为 µg/m³。实际参与拟合的站点数量随年份和污染物变化。

## 项目结构

仓库只保存源码、配置和目录占位文件。原始观测、配对表、原始基线、RF 缓存及计算结果需在本地另行准备。下图展示准备好数据后的目录。

程序沿用 6.0 的相对路径约定。`code6.0`、`data`、`result` 位于同一父目录。配置文件中的相对路径以 `config.yaml` 所在目录为基准。

```text
├── code6.0/
│   ├── main.py
│   ├── config.yaml
│   ├── init.py
│   ├── dataMatching.py
│   ├── weatherRemove.py
│   ├── weather_analysis.R
│   ├── dataConvert.py
│   ├── weatherRemovalBaselineCaculator.py
│   ├── requirements.txt
│   └── README.md
├── data/
│   ├── StationList/
│   └── MeteorologicalData/
└── result/
    ├── Matched_Data/
    ├── WeatherRemove_Data/
    ├── Convert_Data/
    ├── Province_Baseline_Data/
    └── Province_Baseline_Data_With_WeatherRemove/
```

## 环境与运行

使用 Python 3.11。在仓库根目录依次执行以下命令，安装依赖并检查可用参数。查看帮助无需研究数据。

```sh
cd 01-rf-dual-baseline/code6.0
python -m pip install -r requirements.txt
python main.py --help
```

### 复算已有结果

先按[数据格式](#数据格式)准备完整的原始基线表，共 31 个省级地区 × 6 年 × 2 种污染物，合计 372 行。即使只选一个省份或使用 `--refit`，程序也会先校验整张表。

准备好配对表和 RF 省日缓存后，在 `code6.0` 目录运行以下命令复算全国年度结果。

```sh
python main.py
```

默认运行会核对配对表与缓存中的 SHA-256 值，使用已保存的省级逐日序列重新确定基线和百分比。没有省日缓存时，程序从 `result/WeatherRemove_Data/<年>/<污染物>/<省份>/` 读取 `analysis_results.csv` 和 `model_statistics.csv`。这两种复算方式均无需 R。

### 重新训练随机森林

重训时需能在终端执行 `Rscript --version`。在 R 控制台安装依赖。

```r
install.packages(c("dplyr", "rmweather", "ranger", "ggplot2", "purrr"))
```

按[数据格式](#数据格式)准备原始基线表和相应的配对表，或提供完整的原始日表与站点名录。第一条命令仅重训一组，第二条命令重训全国。

```sh
python main.py --refit --year 2024 --province 海南 --pollutant O3
python main.py --refit --jobs 2
```

复核环境为 Windows、R 4.6.2、rmweather 0.2.63、ranger 0.18.0。其他版本的重训结果可能略有差异。

`--jobs` 设置同时运行的省份、年份、污染物组合数，默认 1，每组使用 2 个 R 线程。全国共 372 组。中断后重复执行同一命令，程序核对输入、脚本和已完成文件后续跑。指定 `--out` 只改变报告保存位置。需要独立训练时，在配置中将 `WeatherRemove_Data` 指向新的目录。

## 数据格式

| 路径 | 内容 |
| --- | --- |
| `data/StationList/StationList.csv` | 固定站点名录，包含监测点编码、名称、城市、省份、经度和纬度 |
| `data/MeteorologicalData/<年>/<变量>/` | 每个目录一张 CSV。气象变量为 PRS、RHU、TEM、WIN，污染物为 O3、PM25 |
| `result/Province_Baseline_Data/原始基线_年均值_1587站.csv` | 已独立计算的原始基线。按年份、省份和污染物匹配，保留表内两位小数 |
| `result/Matched_Data/<年>/<污染物>/<省份>/` | 站点逐日浓度与气象配对表 |
| `result/Convert_Data/RF省日缓存.json` | 已有 RF 结果汇总的省日序列和配对表校验值，供快速复算使用 |

首次从原始日表运行时，准备 `data` 和独立原始基线表，使用 `--refit`。当指定年份和污染物没有配对表时，程序调用 `dataMatching.py` 生成全国配对表，再训练所选地区。重训会优先使用已有配对表。更换日表或站点名单时，请将 `Matched_Data` 和 `WeatherRemove_Data` 指向新目录，并核实原始基线表与新输入一致。当前输入校验针对 2020—2025 年全国两种污染物的完整基线表。

## 计算方法

1. 读取观测浓度的原始基线。逐站对原始日浓度进行气象归一化，使用 300 棵树、300 次重抽样和随机种子 42。归一化保留日期趋势。
2. 有效观测少于 100 天的站点跳过拟合。按原省均规则，在同一地区、年份和污染物内保留记录天数达到组内最大值的拟合站，按日等权平均。
3. 用归一化后的省日序列独立计算第二条基线。沿用 6.0 的 3 倍标准差筛选、累计 R² 和双拐点判别规则。两条基线允许采用不同日期和天数。仅计算这两条基线。
4. 人为基线占比为去气象基线除以原始基线再乘 100%。归一化相对变化为 100% 减去该占比。正值表示归一化后基线降低，负值表示升高。CSV 中以 `_pct` 结尾的列已乘以 100。

“人为驱动”是气象归一化浓度的相对表征，可能包含自然源、背景和区域传输等影响。两条基线的相对变化不能直接解释为排放源贡献率。原配对过程保留了跨站插值的历史处理，复核不同站点口径时应同时检查缺测与筛站记录。

## 输出

逐站拟合结果写入 `result/WeatherRemove_Data/<年>/<污染物>/<省份>/`，首次重训时创建。全国复算报告位于 `result/Province_Baseline_Data_With_WeatherRemove/`。指定地区时，报告按年份、污染物和省份分目录保存。全国重训报告另存于该目录的 `refit/` 下。

| 文件 | 内容 |
| --- | --- |
| `年度双基线.csv` | 两条基线、相对变化、样本量、拐点选择和各站测试集 R² 的平均值 |
| `省级逐日浓度.csv` | 日期、入选站数、观测均值和气象归一化浓度 |
| `站点与日期核查.csv` | 未拟合站、汇总时筛除的站和缺失日期 |
| `筛站影响核查.csv` | 受筛站影响的组，列出按每日有效站汇总的对照结果 |
| `运行记录.json` | 运行方式、样本数、输入基线表和输出文件的校验值 |

报告以 CSV 和 JSON 保存。仓库不包含 Excel 工作簿，程序也不会生成或更新 Excel。
