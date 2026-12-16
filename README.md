# Air Quality Baselines

研究省级 O₃ 与 PM₂.₅ 的年度浓度基线，比较气象归一化前后的变化。当前随机森林任务覆盖 2020—2025 年、31 个省级地区，使用固定的 1,587 站名录。

## 研究任务

| 目录 | 研究内容 | 进度 |
| --- | --- | --- |
| [01-rf-dual-baseline](01-rf-dual-baseline/code6.0/README.md) | 逐站随机森林去气象，分别识别两条基线并比较相对变化 | 已支持全国复算和指定省份重训 |
| [02-plan-a](02-plan-a/) | 方案 A | 预留目录，方法待定 |
| [03-plan-b](03-plan-b/) | 方案 B | 预留目录，方法待定 |

每项任务沿用相同的目录结构，独立管理输入和输出。

```text
<task>/
├── code6.0/    源码、配置和依赖清单
├── data/       本地输入数据
└── result/     本地中间文件和计算结果
```

## 运行随机森林任务

使用 Python 3.11，在仓库根目录运行以下命令检查入口。

```sh
cd 01-rf-dual-baseline/code6.0
python -m pip install -r requirements.txt
python main.py --help
```

按 [RF 数据格式与运行说明](01-rf-dual-baseline/code6.0/README.md#数据格式) 准备独立原始基线表、配对数据和已有 RF 结果后，执行 `python main.py` 复算全国双基线。需要从配对数据重新训练时，先安装 R 和所需包，再使用 `--refit`。

## 数据管理

各任务的 `data/` 和 `result/` 仅跟踪空目录占位文件。原始观测、模型输出、缓存和统计表保存在本地。克隆仓库后可以直接查看参数，正式计算需要另行准备数据。
