# research-figure-render

从原始数据表到可投稿图件的技能包。核心主张只有一句：**图上的每个像素都由表里的数字和一份外置规则算出来，不靠模型临场判断。**

## 为什么不是"让模型画一张图"

通用 Agent 拿到表格会写一段 `df.plot()`，然后凭感觉加标题、调字号、反复截图确认。问题不在代码，在于三个环节没有留证据：

- 图型为什么是这个（无序分类画饼图、时间序列画并列柱，图上看着像样，评审一眼就废）；
- 轴范围、误差线、显著性标记到底代表什么（均值±SEM 还是中位数+IQR，图上分不出来）；
- 换台机器重跑，得到的是不是同一张图（浮点格式、排序、字体回退任何一处不确定都会变形）。

本包把这三件事拆成可检查的步骤：规则外置成 yaml，决策写进 `figure_spec.json` 的轨迹，产物由 `qc.json` 逐元素回对源数据。

## 文件树

```
research-figure-render/
├── SKILL.md                      # 入口：适用/不适用/输入/步骤/输出/失败降级/自查
├── README.md  USAGE.md  LIMITS.md  CHANGELOG.md  SUBMISSION.md
├── innovation.md                 # 三条创新点：基础做法 / 本包做法 / 证据位置
├── defect_log.md                 # 本轮自查发现并修掉的缺陷
├── scripts/
│   ├── run_case.py               # 单一入口：case → spec → render → qc → result.json → guard
│   ├── figure_spec.py            # 读表、推断类型、选图型、算标注，产出规格
│   ├── render_figure.py          # 只按规格绘制，不重算不放纵
│   ├── theme.py                  # 字体链、色板、灰度与色觉审计、导出
│   ├── qc.py                     # 23 项逐元素核对
│   ├── contract_guard.py         # result.json ↔ output_contract
│   ├── compliance_check.py       # 文件数/体积/二进制/符号链接/凭证/frontmatter
│   └── baseline_compare.py       # 朴素基线与本包同输入对照
├── rules/
│   ├── chart_selection.yaml      # 图型决策表 + 四条硬禁用
│   ├── export_spec.yaml          # 栏宽、dpi、字体链、可读性下限
│   ├── type_scale.yaml           # 字号阶梯与面板标签位置
│   ├── palette.yaml              # Okabe-Ito 色板、标记、显著性字形
│   ├── field_conventions.yaml    # 列名同义词、单位正则、类型推断阈值
│   └── analysis.yaml             # 正态性/方差/离散度/显著性/对数轴阈值
├── references/                   # 图型选择、导出规格、字段约定三份说明
├── examples/                     # 一组最小调用示例（标明是示例）
└── selftest/
    ├── run_selftest.py           # 四案例 × 三轮
    ├── SELFTEST.md               # 包外报告与包内清单断言说明
    └── cases/                    # normal / multiline / edge / fault 四份夹具
```

## 快速开始

```bash
python scripts/run_case.py --data selftest/cases/case_normal.csv --outdir out/
cat out/result.json          # figure / checks / anomalies / reproduce
```

单步执行也支持：

```bash
python scripts/figure_spec.py --data data.csv --case-id c1 --out out/work/figure_spec.json
python scripts/render_figure.py --spec out/work/figure_spec.json --data data.csv --outdir out/figures/
python scripts/qc.py --spec out/work/figure_spec.json --data data.csv \
    --figure out/figures/c1_bar_error.png --out out/work/qc.json --determinism --strict
```

## 实测结果（本机，2026-12-14）

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 自测 | 4 案例 × 3 轮全部通过，PNG 哈希三轮一致，包内仍 50 文件 | `python selftest/run_selftest.py`（报告默认写到包外临时目录） |
| 逐元素核对 | normal 18、multiline 17、edge 13、fault 18 项通过，`checks_failed` 全为 0 | `result.json#checks` |
| 同输入对照（逐项） | `gain_report.json#cases[].baseline.items` 与 `.skill.items` 是十项布尔，可直接逐项复算；不写手工汇总的四项计数 | `gain_report.json`；复跑 `python scripts/baseline_compare.py --cases selftest/cases --out "%TEMP%/a-gain/gain_report.json" --workdir "%TEMP%/a-gain/work"` |
| 图型覆盖 | 12 种图型 12/12 有 case 且 QC pass | `selftest/coverage_matrix.json` |
| 硬禁用 | 7 条各触发 1 次，诚实规格 0 误报 | `selftest/prohibitions_report.json` |
| 打包合规 | 见 `compliance.json`，P0/P1 清零才提交 | `compliance.json` |

数字来自脚本输出，未手写。

## 依赖

Python 3.10+，`matplotlib numpy pandas scipy pyyaml pillow openpyxl`。字体：任一 CJK 字体（Source Han Sans SC / Microsoft YaHei / SimHei / Noto Sans SC）。详见 `USAGE.md` 与 `LIMITS.md`。