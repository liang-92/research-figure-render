---
name: research-figure-render
description: 把原始数据表变成可投稿图件：按数据结构选图型、生成 figure_spec.json、渲染矢量与 300dpi 位图、逐元素核对源数据并输出 qc.json 与图注。适用于科研论文配图、期刊图件规范适配、图表可复现与审计；不适用于交互式看板与纯示意插画。
---

# research-figure-render

## 适用场景

- 手上有一张原始数据表（CSV/XLSX），要出一张能直接放进论文或正式报告的图。
- 需要图件可复现：换机器、换日期重跑，得到同一张图、同一组数字。
- 需要图上的每个元素都能对回源数据：数值、坐标轴范围、系列数、误差线定义、显著性标记、色标。
- 需要中文列名、含缺失列、类型混杂、宽表长表都能出图。

## 不适用

- 交互式看板、网页图表、动态筛选。本包只出静态图件。
- 示意图、流程图、卡通插画。这些应该用绘图或生成式工具，不是数据编码。
- 需要原始数据之外的推断（预测曲线、趋势外推）。本包只画表里有的东西。
- 天文/医学影像等专业成像格式（DICOM、FITS）。

## 输入

运行前必须按顺序读三样东西，缺一样就先停下来问：

1. `case.json`：案例元信息，可能含 `case_id`、`data_path`、`output_contract`、`profile`。
2. `task.md`：任务说明，可能提到期刊栏宽（单栏/双栏）、是否属于构成比、要不要对数轴。
3. `rules/field_conventions.yaml`：字段约定与数据字典（列名同义词、单位识别、类型推断阈值）。它是"这张表怎么解释"的唯一依据。

数据文件要求：首行表头，一列一个变量；单位写在表头括号里（如 `浓度(mg/L)`）会被自动拆出；缺失值支持空、NA、NaN、`-`、`无`、`缺失` 等写法。

## 步骤

1. 读 `case.json`、`task.md`、`rules/field_conventions.yaml`，确认数据文件路径与案例 ID。
2. 一条命令跑完整链：
   `python scripts/run_case.py --case case.json --task task.md --data data.csv --outdir out/`
   它会依次调用下面三轮，任一环失败即停并写 partial 结果。
3. 生成规格：`python scripts/figure_spec.py --data data.csv --case-id c1 --out out/work/figure_spec.json`
   读表 → 归一表头与单位 → 推断类型 → 分配角色（x/y/分组/分面）→ 按 `rules/chart_selection.yaml` 决策表选图型 → 算分组统计与显著性 → 写规格。规格里带完整决策轨迹。
4. 渲染：`python scripts/render_figure.py --spec out/work/figure_spec.json --data data.csv --outdir out/figures/`
   只读规格里的数字与映射，不重算、不改轴、不加标注。输出 PDF + SVG + 300 dpi PNG。
5. 核对：`python scripts/qc.py --spec out/work/figure_spec.json --data data.csv --figure out/figures/c1_bar_error.png --out out/work/qc.json --determinism`
   23 项检查逐元素比对源数据，矢量文本一项同时扫 PDF 与 SVG；有 fail 就退出码非零。
6. 写图注与溯源：`out/figure_notes.md` 由规格自动生成，含 n、误差线定义、检验方法、导出规格，并附数据到图形的映射表与标注来源表。
7. 校验结果：`python scripts/contract_guard.py --case case.json --result out/result.json --out out/guard_report.json`
8. 打包自检：`python scripts/compliance_check.py --root . --out compliance.json`
9. 交前跑一遍：`python selftest/run_selftest.py --out "%TEMP%/a-selftest/report.json"` 与 `python scripts/baseline_compare.py --cases selftest/cases --out "%TEMP%/a-gain/gain_report.json" --workdir "%TEMP%/a-gain/work"`，两份报告一起交；不要把运行目录写进包内。

## 输出

| 产物 | 内容 |
| --- | --- |
| `figure_spec.json` | 图型、编码映射、坐标轴与范围、图例、标注、导出规格、选型决策轨迹 |
| `figures/*.pdf` `*.svg` `*.png` | 矢量 + 300 dpi 位图，物理尺寸按栏宽，文字保留为文本并嵌入字体 |
| `qc.json` | 23 项逐元素核对结果与证据；`vector_text` 同时检查 PDF 与 SVG 是否保留文本 |
| `figure_mapping.json` | 每个系列的 x / y / colour 列、聚合方式、n、中心与区间，附原始表重算值 |
| `annotation_sources.json` | 误差线、样本量、显著性、分箱、缺失格、轴范围的逐条来源与重算值 |
| `figure_notes.md` | 图注 + 元素映射表 + 标注来源表 |
| `result.json` | case_id、status、sources、uncertainty、change_records、图件路径、核对结论、异常与可复跑命令 |
| `guard_report.json` | result.json 与 output_contract 的逐字段比对 |

## 判据

- 色差只用一个口径：**CIEDE2000 dE00，阈值 10.0**（`rules/export_spec.yaml#legibility.min_cvd_delta_e_2000`）。CIE76 只打印作参考，不参与判定。灰阶另有一条：相邻灰阶的相对亮度差 ≥ 0.08。
- 该 CIEDE2000 是本地实现（`theme.py#delta_e_2000_lab`），正确性以 Sharma/Wu/Dalal 2005 的 34 组测试对为准：`selftest/run_colour_audit.py` 跑出 34/34，最大偏差 4.95e-5；11 项 Lab/亮度参考值只覆盖 sRGB→Lab 一段。
- 12 种图型与 7 条硬禁用的逐条原文、触发变异、覆盖 case 见 `reports/chart-coverage.md`。
- 文字不转曲：`pdf.fonttype=42`、`svg.fonttype=none`；QC 的 `vector_text` 同时要求 PDF 无 `/Type3`、有嵌入字体，SVG 有 `<text>` 与 `font-family`。
- `figure_mapping.json` 与 `annotation_sources.json` 的 `verification.all_match` 必须为 `true`；任一 mismatch 会把 `result.status` 置为 `partial` 并写 `traceability_mismatch`，不允许静默出图。
- `reports/traceability-sample.json` 是 iris 案例的完整运行样例，可直接与 `figure_spec.json`、`data.csv` 对照复算。
- 真实案例的字段名与单位清单见 `reports/real-cases.md`；字段名对不上，选型规则会整体失效。

## 失败与降级

| 情况 | 行为 |
| --- | --- |
| 数据文件缺失/不可解析 | 写 `status: failed, stage: input`，不生成图；平台路径退出码 0（判分看 `result.json`），CI 加 `--strict-exit` 才返回 1 |
| 少于 3 行、少于 2 列或无数值列 | 写 `status: failed, stage: input`，anomaly 为 `insufficient_data`，不生成图 |
| 非数值列占比 >20%，或 `index`/`idx` 列重复 | 写 `status: failed, stage: input`，anomaly 为 `case_input_invalid`，不生成图 |
| 编码不是 UTF-8 | 依次试 utf-8-sig / utf-8 / gb18030 / latin-1，成功的编码记入 `source.read_log` |
| 有整列为空 | 丢弃该列并写 `empty_columns_dropped` 异常，不影响出图 |
| 某组 n=1 或 n<3 | 该组不参与显著性检验，标记 `untested`，图上不给字母，记 `groups_not_tested` |
| 矩阵有空单元 | 灰底渲染并在图注注明缺测格数，不留白 |
| 类别超过 8 个 | 转横向条形、时间热图或分面，不硬塞进一个坐标轴 |
| 数据跨度超过 1000 倍 | 自动转对数轴并记录理由；线性轴遇到同样跨度会被 qc 判 fail |
| 缺中文字体 | 从 `rules/export_spec.yaml` 的候选链逐个回退，全部缺失时 qc 的 fonts 项 fail |
| 导出失败（磁盘/权限） | 其余格式照常写，失败项进 `figure_files.errors`，不静默吞掉 |
| output_contract 缺失 | 用内置字段集校验并在报告里注明 `builtin-default` |

## 自查方法

- `qc.json` 的 `verdict` 必须是 `pass`，`checks_failed` 必须为空。`na` 表示该检查不适用于此图型，不是通过。
- `--determinism` 会连跑两次比对 PNG 哈希；没有这一项就不算可复现。
- 随机看一眼图：误差线是否落在柱内、字母是否压在柱顶、色标两端是否等于数据极值。
- 打包：文件数 ≤50、单文件 ≤500 KB、总计 ≤2 MB、无二进制、无符号链接、无明文密钥、`SKILL.md` ≤8 KB。