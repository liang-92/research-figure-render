# research-figure-render

版本：v0.9.6（代码 0.1.21，2026-12-22）；50 个文件。

从原始数据表到可投稿图件的技能包。核心主张只有一句：**图上的每个像素都由表里的数字和一份外置规则算出来，不靠模型临场判断。**

## 为什么不是"让模型画一张图"

通用 Agent 拿到表格会写一段 `df.plot()`，然后凭感觉加标题、调字号、反复截图确认。问题不在代码，在于三个环节没有留证据：

- 图型为什么是这个（无序分类画饼图、时间序列画并列柱，图上看着像样，读者一眼就废）；
- 轴范围、误差线、显著性标记到底代表什么（均值±SEM 还是中位数+IQR，图上分不出来）；
- 换台机器重跑，得到的是不是同一张图（浮点格式、排序、字体回退任何一处不确定都会变形）。

本包把这三件事拆成可检查的步骤：规则外置成 yaml，决策写进 `figure_spec.json` 的轨迹，产物由 `qc.json` 逐元素回对源数据。

## 文件树

```
research-figure-render/
├── SKILL.md                      # 入口：适用/不适用/输入/步骤/输出/失败降级/自查
├── README.md  USAGE.md  LIMITS.md  CHANGELOG.md  SUBMISSION.md
├── innovation.md                 # 三条创新点：基础做法 / 本包做法 / 证据位置
├── defect_log.md                 # 自查发现并修掉的缺陷
├── scripts/
│   ├── run_case.py               # 单一入口：case → spec → render → qc → result.json → guard → verify
│   ├── verify_figure.py          # 独立图稿核验：只读产物，写 verification.json（14 项）
│   ├── figure_spec.py            # 读表、推断类型、选图型、算标注，产出规格
│   ├── render_figure.py          # 只按规格绘制，不重算不放纵
│   ├── theme.py                  # 字体链、色板、灰度与色觉审计、导出
│   ├── qc.py                     # 23 项逐元素核对
│   ├── contract_guard.py         # result.json ↔ output_contract
│   ├── compliance_check.py       # 文件数/体积/二进制/符号链接/凭证/frontmatter
│   └── baseline_compare.py       # 朴素基线与本包同输入对照
├── rules/
│   ├── chart_selection.yaml      # 图型决策表 + 七条硬禁用
│   ├── export_spec.yaml          # 栏宽、dpi、字体链、可读性下限
│   ├── type_scale.yaml           # 字号阶梯与面板标签位置
│   ├── palette.yaml              # Okabe-Ito 色板、标记、显著性字形
│   ├── field_conventions.yaml    # 列名同义词、单位正则、类型推断阈值
│   └── analysis.yaml             # 正态性/方差/离散度/显著性/对数轴阈值
├── references/                   # 图型选择、导出规格、字段约定三份说明
├── examples/                     # example_case.json / example_case.csv 与说明
└── selftest/
    ├── run_selftest.py           # 四案例 × 三轮（说明见本文件「自测」节）
    └── cases/                    # normal / multiline / edge / fault 四份夹具
```

## 快速开始

```bash
python scripts/run_case.py --data selftest/cases/case_normal.csv --outdir out/
cat out/result.json          # figure / checks / anomalies / reproduce
```

最小示例（含 `output_contract` 的 case JSON）：

```bash
python scripts/run_case.py --case examples/example_case.json --outdir /tmp/demo-case
```

零参数默认入口：`python scripts/run_case.py` 在 `/input/case.json` 或 `/input/input/case.json` 存在时自动读取 case，默认输出到 `/app/output`；显式 `--case`/`--task`/`--data`/`--outdir` 优先。`task.md` 的发现顺序为显式 `--task` > case 同目录 `task.md` > case 所在 `input` 根目录 `task.md` > 默认根目录，文件不存在、不可读或为空时按无 task 继续并留 warning。数据路径可从 `dataset`、`dataset_path`、`csv`、`data_file`、`source`、`table_path`、`inputs`、`files` 等键发现（相对路径按 case 目录解析），都未提供时递归扫描 case 目录的数据表；字段映射可用 `x/y/group/facet/value` 及常见别名，亦可写在 `chart`/`encoding`/`fields` 块中。字段优先级为 task 显式列名 > case/encoding/字段别名 > case.chart > 自动推断；冻结字段的最终 `encoding.x/y` 必须与解析字段一致，x/y 相同或声明字段未编码会在独立核验中硬失败。显式 x 为数值且存在 group 时保留 x 并把 group 编码为颜色/系列，不再被 `chart.group` 覆盖。

单步执行也支持：

```bash
python scripts/figure_spec.py --data data.csv --case-id c1 --out out/work/figure_spec.json
python scripts/render_figure.py --spec out/work/figure_spec.json --data data.csv --outdir out/figures/
python scripts/qc.py --spec out/work/figure_spec.json --data data.csv \
    --figure out/figures/c1_bar_error.png --out out/work/qc.json --determinism --strict
```

## 自测

自测报告默认写到包外临时目录，不写进技能包目录。运行前后会统计包内文件数与总字节，要求仍为 50 个文件且字节不变；不一致时 `verdict=fail`。

Windows PowerShell：

```powershell
python selftest/run_selftest.py --out "$env:TEMP\a-selftest\report.json"
```

POSIX：

```bash
python selftest/run_selftest.py --out "${TMPDIR:-/tmp}/a-selftest/report.json"
```

如果显式把 `--out` 指到包内，自测会检测到 `report_inside_package=true` 并判 fail，这是预期行为。

自测覆盖四案例 × 三轮：normal、multiline、edge、fault。每个案例检查 `status=ok`、图型与预期一致、QC 无失败项、三次 PNG 哈希一致；另读取 `coverage_matrix.json`（12/12 图型 + 3 个回归夹具 = 15/15）与 `prohibitions_report.json`（7/7 硬禁用触发），并运行 `check_vector_text_policy` 定向用例：SVG 缺 `<text>` 或缺 `font-family` 时 `status=ok`、QC verdict 仍 pass，PDF 注入 `/Type3` 异常时 QC fail、`status=partial`；四个变体都同时确认 `verification.json` 状态。`check_input_validation` 覆盖 3 个负例（空表/空白/非数值）和 6 个正例（2 行、单列、重复 index、单位差异、20 列宽表、长标签），正例必须 `status=ok` 且独立核验 `pass`。`check_boundary_suite` 覆盖 9 类边界 × 3 轮（facet_wrap、12 类别不倒挂不截断、日期时间、中文列名 + GBK、缺失列、CJK 字体缺失、受控导出失败、traceability mismatch、权限不足），每轮保留结构化 `result/failures/limits`；`check_tamper_rejection` 验证篡改 `figure_mapping.json` 单点值或单类别后 `verify_figure.py --strict` 返回 1 且含 `independent_traceability_recompute`。`check_input_discovery` 覆盖 8 项输入发现与别名回归；`check_round9_regressions` 覆盖两列显式散点、encoding 别名、字段别名/task 优先级、同目录 `task.md` 自动发现、显式 x 与 `chart.group` 共存、空 task warning 与 encoding x=y 篡改拒绝。

QC 的 23 项检查按 `pass / na / fail` 三元组记录：`na` 表示该检查对当前图型不适用（无误差线、无显著性字母、单系列无图例、未开启决定性复跑等），不计入通过率分母，也不等于失败。

## 实测结果（本机，2026-12-17）

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 自测 | 4 案例 × 3 轮全部通过，PNG 哈希三轮一致，包内仍 50 文件 | `python selftest/run_selftest.py --out "%TEMP%/a-selftest/report.json"`（报告写到包外） |
| 主状态语义 | 无法出图/不支持的示意图请求/显式字段缺失为 `failed`；已出图但 QC fail、溯源重算 mismatch、字体缺失回退或导出不完整一律降级 `partial` 并写 `failures/limits`；均过为 `ok` | `scripts/run_case.py`、`scripts/verify_figure.py`；回归样例 10 项×3 |
| 输入校验 | 空表/空白/非数值拦截；2 行、单列数值、重复 index、单位差异、20 列宽表、长标签均 `status=ok` 且独立核验 `pass` | `selftest/run_selftest.py#check_input_validation` |
| 独立图稿核验 | `run_case.py` 末尾自动调用 `verify_figure.py`，写 `out/verification.json` 并回填 `result.json#verification`；正常示例 14/14 pass | `scripts/verify_figure.py`；`examples/` 实测输出 |
| 矢量文本诊断 | PDF 异常仍阻断 QC；SVG 缺 `<text>` 或缺 `font-family` 只写 `warnings` / `audit`，`status=ok` 且 `verification=pass` | `selftest/run_selftest.py#check_vector_text_policy`；`scripts/qc.py#vector_text` |
| 示例 case | `examples/example_case.json` 运行 `status=ok` 并出图；`contract_guard.py` rc=0（8 字段全过） | `examples/README.md`；`examples/example_case.json#output_contract` |
| 逐元素核对 | normal 18、multiline 17、edge 13、fault 18 项通过，`checks_failed` 全为 0 | `result.json#checks` |
| 同输入对照（逐项） | `gain_report.json#cases[].baseline.items` 与 `.skill.items` 是十项布尔，可直接逐项复算；不写手工汇总的四项计数 | `gain_report.json`；复跑 `python scripts/baseline_compare.py --cases selftest/cases --out "%TEMP%/a-gain/gain_report.json" --workdir "%TEMP%/a-gain/work"` |
| 图型覆盖 | 12 种图型 12/12 有 case 且 QC pass，另 3 个回归夹具共 15/15 | `selftest/coverage_matrix.json` |
| 硬禁用 | 7 条各触发 1 次，诚实规格 0 误报 | `selftest/prohibitions_report.json` |
| 打包合规 | 50 个文件，文件数/总字节/P0/P1 以最终 `compliance.json` 为准 | `compliance.json` |

数字来自脚本输出，未手写。性能口径：本包不主张耗时下降或性能优化已证明；同输入朴素基线单次运行更快，本包已有证据集中在正确性、可追溯与人工返工指标，性能收益未证明。

## 依赖

Python 3.10+，`matplotlib numpy pandas scipy pyyaml pillow openpyxl`。字体：任一 CJK 字体（Source Han Sans SC / Microsoft YaHei / SimHei / Noto Sans SC）。详见 `USAGE.md` 与 `LIMITS.md`。