# 双基线计算程序

计算 2020—2025 年 1,587 个固定空气站、六种污染物的两套基线：原始基线和去气象基线。两套基线的函数沿用 GitHub 版本 [129408f](https://github.com/danqingxian/air-quality-baselines/tree/129408f86d8254431c715bb57e82e66876238245/01-rf-dual-baseline/code6.0)。

## 目录约定

程序按自身位置找数据和输出目录，不依赖任何绝对路径：

```text
人工复核/
├── code/      本程序
├── data/      输入数据，结构见 data/README.md
└── result/    输出，运行时自动创建
```

数据放在别处时，用 `--data-root <数据目录>` 指定。输出想放在别处时，用 `--output-root <输出目录>` 指定。

## 运行

以下命令都在 `code/` 目录下运行，推荐 Python 3.11。

安装依赖，并运行单元测试：

```powershell
python -m pip install -r requirements.txt
```

```powershell
python -m unittest discover -v
```

先做输入检查。这一步只做质控、配对和筛站，不训练模型：

```powershell
python main.py --audit-only
```

正式计算：

```powershell
python main.py --jobs 4
```

- 正式计算需要能在命令行运行 `Rscript`。
- 本机验证过的版本：R 4.6.2、rmweather 0.2.63、ranger 0.18.0。另需 dplyr、ggplot2、purrr。

可选的加速方式：

- 批量预测阶段可以改用编译好的动态库，逐站建模的脚本不变。动态库要求 rmweather、ranger 是上面两个版本。
- 动态库需要先在装有 R 编译工具链的环境中编译：在本目录执行 `R CMD SHLIB rf_predict.c`。
- 编译后运行：

```powershell
python main.py --jobs 8 --fast-library <rf_predict 动态库的路径>
```

## 输入与处理顺序

1. `init.py` 读取两张站点表：`data/stations/air_stations.csv` 和 `data/stations/met_stations.csv`。
   - 污染物日值读 `data/pollutants/<年>/`，气象日值读 `data/meteorology/<年>/`。
   - 空气站 6 年统一使用 2025 年坐标。气象站按起止年闭区间取当年站址。
2. `wmoMatching.py` 按区站号和日期对齐五个气象要素：气压、湿度、温度、风速、风向。
   - 气象站当年至少要有 100 个五项齐全的实测日，才能作为候选。
   - 只在同省内选，按球面距离取最近站。距离相同时按区站号选。
   - 超过 100 km 只标记。省内没有合格站时直接报错。
   - 气压、湿度、温度、风速只补同一气象站同年内的单日缺失，用前后两天实测的均值。
   - 风向、连续多日缺失、首尾缺失都不补。
3. `quality.py` 读取 `data/hourly/china_sites_<年>.zip`，核查固定名单内的 PM₂.₅ 和 PM₁₀ 小时记录。
   - ≥100,000 µg/m³ 的小时剔除。
   - ≥10,000 且 <100,000 µg/m³ 的只列入复核表，以免误删多站同步出现的沙尘高值。
   - 这两个阈值是本项目的保守处理参数，不能当作所有仪器的量程。
   - 剔除后仍按有效小时的算术平均重算日均。没有剩余小时的日子记为缺失。
   - 原日表没有的日期不会补出来。
   - 六种污染物的负值和非有限日值都不参与拟合。
   - O₃ 用日最大 8 小时平均（`O3_MDA8.csv`），CO 单位为 mg/m³。
4. `dataMatching.py` 按站、年、污染物统计质控后的实测天数。
   - 一个站在当年某种污染物上实测为零天或不足 100 天，就不参与这一项的拟合。
   - 只保留当天既有实测浓度、又配齐了气象的记录。这样的天数也要达到 100 天。
   - 缺失一律保留，不沿时间或站号填补污染物浓度，缺失日也不写零。
5. `weather_analysis.R` 在每个站随机划分数据（`rmw_prepare_data`）之前，单独执行一次 `set.seed(42)`。
   - 沿用 300 棵树、300 次重抽样，以及原有的变量和抽样方式。
   - 测试集 R² 为负的站不额外剔除。
   - 观测序列和去气象序列来自同一批站日。
6. `dataConvert.py` 和 `spatialBaseline.py` 按当天有结果的站汇总。
   - 城市一级按站等权。
   - 省份和城市群一级，给出按站等权、按城市等权两种结果。
   - 没有有效站的日期保留缺失。
   - 两条基线各自寻找基线日。

| 序列 | 对应脚本 | 拟合终点 | 修尾阈值 | 第二拐点偏移 |
| --- | --- | --- | --- | --- |
| 原始 | `baselineCaculator.py` | N | 10 | +2 |
| 去气象 | `weatherRemovalBaselineCaculator.py` | N−1 | 5 | +1 |

K-S 双拐点比较和短段规则保持原样。进入 K-S 比较后，距离相等时选第二个拐点。

## 输出

- `config.yaml` 默认启用：
  - 污染物：O3、PM25、PM10、SO2、NO2、CO；
  - 汇总层级：城市、省份，以及《空气质量持续改善行动计划》的 8 个区域（京津冀及周边、长三角、汾渭、成渝、长江中游、东北、天山北坡、珠三角）。分组见 `city_aliases.csv` 和 `city_groups.csv`，与 `zoning/policy_regions.csv` 的名单一致，`python -m zoning` 运行时会核对。
- 结果写入 `result/final/<摘要>/`。
  - 摘要由站点表、日表、小时包、源程序和配置的哈希算出。任何一项变了，结果就写进新目录，不会和旧实验混在一起。
  - 程序不改写输入数据。
- `station_audit/summary.csv` 汇总各项筛选的结果。各年目录下有 `matching.csv`、`pm_hourly_qc.csv` 和各污染物的逐站筛选表。`--audit-only` 运行到这里就结束，不调用 R。
- 正式运行还会写入 `Matched_Data`、`WeatherRemove_Data` 和 `dual_baselines`。
  - `dual_baselines/run.json` 记录实际参数、拟合数量和年度表的摘要。
  - 如果在配置里缩小了污染物、层级或权重的范围，汇总文件在 `runs/` 下对应的子目录里。

## 检验 RF 设置

```powershell
python verify_rf.py
```

用合成数据实际调用 R，检查三项：单站随机种子、缺测处理、100 天边界。不需要研究数据。追加 `--fast-library <路径>` 可以同时核对批量预测。

## 重点管控区识别（`zoning/`）

在双基线结果的基础上，按 GB 3095-2026 识别重点管控城市和省份，与国家重点区域对照，做稳健性检验和区域差异化管控分析，并出图。方法和结果解读见 `人工复核/重点管控区识别方案.md`。

```powershell
python -m zoning
```

- 在 `code/` 目录下运行。默认读取 `result/final/` 下唯一一份完整的双基线结果；有多份时用 `--run <结果目录>` 指定。
- 运行前会核对：读到的日表、小时包和站点表，必须与该次双基线运行在 `inputs.json` 里记录的一致。
- 观测评价值（年度和逐月）需要逐日读小时包，约 1 分钟。输入和相关代码不变时，会直接复用上次的结果，加上出图整个流程约 35 秒。
- 结果写入 `<结果目录>/control_zones/`，图在其中的 `figures/`，不改动双基线结果。
- 出图用 R 画（`zoning/figures.R`），配色取 Nature 系期刊常用的 NPG 色板，尺寸按 Nature 版面：单栏 89 mm、双栏 183 mm。每张图出 600 dpi 的 PNG 和矢量 PDF，PDF 里的中文字体是微软雅黑。
- 出图需要的 R 包：ggplot2、sf、ggrepel、patchwork、ragg、jsonlite。没装的话在 R 里运行一次：

  ```r
  install.packages(c("ggplot2", "sf", "ggrepel", "patchwork", "ragg", "jsonlite"))
  ```

  本机验证过的版本：ggplot2 4.0.4、sf 1.1.4、ggrepel 0.9.8、patchwork 1.3.2、ragg 1.6.0。
- 分布图的底图读 `data/basemap/china_basemap.gpkg`。它由 `zoning/basemap.R` 从 1:100 万公众版基础地理信息数据生成，已经生成好；缺这个文件时程序在开始计算前就会报错，按提示运行 `Rscript zoning/basemap.R` 即可。底图的来源和处理见 `data/README.md`。
- 地图上的城市按其监测站所在的地级面着色：同省内多数站落在哪个面就用哪个面。大兴安岭地区的站在加格达奇，地理上位于内蒙古境内，单独指定为大兴安岭地区的面。

| 文件 | 作用 |
| --- | --- |
| `zoning/__main__.py` | 入口，串起下面各步并写出结果 |
| `zoning/observed.py` | 按国标判定站日有效，汇总城市、省、城市群日均，计算年均和评价百分位 |
| `zoning/classify.py` | 三年平均、排放档、底子档、O3/CO 达标状态、PM2.5–O3 协同分区 |
| `zoning/policy.py` | 政策区域名单校验、逐城市对照结论、汇总表 |
| `zoning/robustness.py` | 稳健性检验：换档界、换去气象口径、换观测口径，以及单年和前期的时段对比 |
| `zoning/performance.py` | 汇总随机森林去气象模型的表现：逐站逐年模型的测试集 R²、RMSE 和袋外 R²，模型总数须与双基线运行记录一致 |
| `zoning/regional.py` | 区域差异化管控分析：按 2023 年计划和"十五五"分区分组，汇总区域三值、区内城市构成、逐月超标和超标集中时段，生成各区域的管控重点 |
| `zoning/figures.py` | 出图的 Python 端：整理站点表和参数，调用 `figures.R`，检查九张图都画出来了 |
| `zoning/figures.R` | 画图：技术路线、城市双基线散点、省级三值点图、排放档 / 协同分区 / 对照结论分布图、区域画像、区域逐月超标热图 |
| `zoning/plotkit.R` | 出图的公用部分：配色、字体、版式、底图读取和地图部件（指北针、比例尺、南海诸岛小图）。`paper_stats/figures.R` 也用它 |
| `zoning/basemap.R` | 由 1:100 万图幅生成 `data/basemap/china_basemap.gpkg`，只需运行一次 |
| `zoning/config.yaml` | 主时段、最少年数、各污染物限值和评价百分位 |
| `zoning/policy_regions.csv` | 2023 年行动计划的政策区域城市名单：重点区域、指导区域、先行示范区 |
| `zoning/regions_2026.csv` | "十五五"分区名单：重点区域、对标重点区域、先行区。与 2023 年同名的区域，名单必须和 `policy_regions.csv` 一致，运行时会核对 |
| `zoning/test_zoning.py` | 单元测试，随 `python -m unittest discover` 一起运行 |

输出（`control_zones/`）：

| 文件 | 内容 |
| --- | --- |
| `observed_annual.csv` | 2020—2025 年逐年观测评价值：年均、评价百分位值、有效天数、年度有效性 |
| `observed_monthly.csv` | 2020—2025 年逐城市逐月：有效天数、月均、日均超过渡值和最终值的天数；`PM25+O3` 行是两者同日超标的天数 |
| `pm_tiers.csv` | PM2.5、PM10、NO2、SO2 的三年平均、排放档、底子档、管控类型、需降比例、是否达过渡值或最终值 |
| `percentile_status.csv` | O3、CO 的三年平均评价值和状态（超标、波动超标、达标）；O3 另给峰值增量 |
| `synergy.csv` | PM2.5 排放档 × O3 状态 → 协同分区，含城市、省、城市群 |
| `policy_cities.csv` | 逐城市：所属政策区域、区域类型、分档、协同分区、对照结论及依据 |
| `policy_summary.csv` | 区域类型、政策区域与分档、协同分区、对照结论的交叉计数 |
| `robustness_summary.csv` | 每个检验方案一行：各档城市数、与主方案相同的比例、主方案名单保留了多少 |
| `robustness_cities.csv` | 逐城市：各方案下的 PM2.5 排放档和对照结论，四项口径检验的结论一致次数，稳健 / 敏感 |
| `region_profile.csv` | 12 个分组各一行：区域三值与分类、双基线差、区内各排放档和协同分区的城市数、超标率、秋冬季占比、超标集中时段、复合超标率、管控重点。协同分区的计数列以 `协同_` 开头 |
| `region_monthly.csv` | 分组 × 污染物 × 月：有效城市日、超标城市日、超标率（按过渡值和最终值）、城市等权月均 |
| `region_members.csv` | 各分组的城市名单 |
| `rf_performance.csv` | 随机森林模型表现：污染物 × 年份（另有各污染物全部年份和全部模型两类汇总行）的模型数、测试集 R² 的中位数和四分位数、R² 为负的比例、测试集 RMSE 中位数、袋外 R² 中位数。测试集是 rmweather 随机留出的 20% 天数 |
| `figures/` | 九张图，每张一个 600 dpi PNG 和一个 PDF：`fig0_workflow` 技术路线，`fig1_dual_baseline_scatter` 城市双基线散点，`fig2_province_pm25` 省级三值点图，`fig3_pm25_tier_map` 排放档分布，`fig4_synergy_map` 协同分区分布，`fig34_tier_synergy_map` 排放档和协同分区左右并排（论文正文用），`fig5_policy_map` 对照结论与国家政策区域，`fig6_region_profile` 区域三值与城市构成，`fig7_region_monthly` 区域逐月超标率 |
| `run.json` | 参数、观测评价值签名、代码、输出文件、底图和图的 SHA256 |

规则要点：

- 排放档看去气象基线，界线是旧标准、过渡值、最终值（PM2.5 为 35 / 30 / 25）。
- 底子档看原始基线，界线是过渡值、最终值。
- 观测评价值的口径：
  - 站日：日均至少 20 个有效小时；O3 要求 08—23 时至少 14 个 8 小时值，不足但最大值超过 160 时仍有效；
  - 年度：全年至少 324 天，且每月至少 27 天（二月至少 25 天）。
- 主时段默认 2023—2025 年。基线和观测各自至少要有两年可用；不满足年度有效性的年份不用。
- 区域分析：8 个区域用区域级双基线，海峡西岸、海南、其他城市、全国用城市均值。季节统计中，PM2.5 日均超 60、O3 日最大 8 小时超 160 记为超标；秋冬季为 10—3 月；超标集中时段是覆盖八成超标城市日的最短连续月份。
- 改时段或限值只需改 `zoning/config.yaml`，再重新运行。

## 论文结果 ①②③ 的统计（`paper_stats/`）

在双基线和管控分区结果的基础上，计算论文结果部分的去气象效果、两种基线对比和对标国内外标准，并画论文的图 2—5，供 `人工复核/论文骨架稿.md` 引用。只读已有结果表，不改动其他输出。

```powershell
python -m paper_stats
```

- 在 `code/` 目录下运行，需要先跑完 `python -m zoning`。约 1 分钟，结果写入 `<结果目录>/paper_stats/`，图在其中的 `figures/`。
- 出图和 `zoning` 一样需要 R，底图和公用部件也相同。数据目录不在默认位置时用 `--data-root` 指定。
- 计算口径、标准限值和输出表见 `paper_stats/README.md`。
