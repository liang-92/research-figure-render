---
name: research-figure-render
description: 把原始数据表变成可投稿图件：按数据结构选图型、生成 figure_spec.json、渲染矢量与 300dpi 位图、逐元素核对源数据并输出 qc.json 与图注。适用于科研论文配图、期刊图件规范适配、图表可复现与审计；不适用于交互式看板与纯示意插画。
---

# research-figure-render

面向科研论文的可审计静态图件流水线：原始表 → 规则驱动的规格 → PDF/SVG/300dpi PNG → QC 与独立核验。详细规则与样例见 `references/`、`reports/` 与 `USAGE.md`。

## 输入与边界

按顺序读 `case.json`、`task.md`、`rules/field_conventions.yaml`；省略参数时自动读取 `/input/case.json`（兼容 `/input/input/case.json`），`task.md` 按“显式 `--task` > case 同目录 > case 所在 `input` 根目录 > 默认输入根”发现，默认输出 `/app/output`，显式 `--case/--task/--data/--outdir` 优先；空或不可读的 task 按无 task 继续并留 warning。字段优先级为 task 显式列名 > case/encoding/字段别名 > case.chart > 自动推断；最终 `encoding.x/y` 从解析字段派生，x/y 不得相同，显式 x 不被 `chart.group` 覆盖（group 作为颜色/系列），声明字段未使用或 x=y 由独立核验硬拒绝。数据表可按 `dataset`、`dataset_path`、`csv`、`data_file`、`source`、`table_path`、`inputs`、`files` 发现（相对 case 目录解析），全缺时递归扫描 case 目录的 `.csv/.tsv/.txt/.xlsx`（跳过 `task.md`、字典、契约、报告；优先 `data/measure/observation/raw` 命名，再取数值列数与行数最多且非全文本的表）。数据表首行表头、一列一变量，单位写在括号内；缺失值识别空、NA、NaN、`-`、`无`、`缺失`。CSV 会依次尝试 utf-8-sig、utf-8、gb18030、latin-1，支持中文列名与 GBK。不处理交互看板、示意图/流程图/插画、建模外推或 DICOM/FITS；task 明确要求示意图/流程图/插画时显式失败并写 `failures/limits`，不静默出图。case 或 task 显式指定的字段在表中不存在时显式失败，写明缺失字段。

一条命令跑完整链（无法出图写 failed，已出图但 QC/溯源/导出未过写 partial）：

```bash
python scripts/run_case.py --case case.json --task task.md --data data.csv --outdir out/
```

分段命令：

1. `figure_spec.py --data data.csv --case-id c1 --out out/work/figure_spec.json`：推断表头、单位、类型与字段角色，按 `rules/chart_selection.yaml` 选图，写规格、角色推断依据与决策轨迹。
2. `render_figure.py --spec out/work/figure_spec.json --data data.csv --outdir out/figures/`：只读规格，输出 PDF/SVG/300dpi PNG。字体按候选链回退；中文标签缺 CJK 字体时显式 partial 并写 limits；导出失败逐格式记录。
3. `qc.py --spec out/work/figure_spec.json --data data.csv --figure out/figures/c1_*.png --out out/work/qc.json --determinism`：逐元素核对，有 fail 则 verdict 非 pass。
4. 写图注与溯源表，再跑 `contract_guard.py` 与 `verify_figure.py --outdir out --out out/verification.json --strict`；独立核验会从源数据重算映射与标注，篡改任一数据点或类别会阻断。
5. 自测与合规：`python selftest/run_selftest.py --out <包外>/report.json`；`python scripts/compliance_check.py --root . --out compliance.json`；`baseline_compare.py` 输出到包外。

## 输出与状态

产物包括 `figure_spec.json`（图型、编码、轴、面板、角色推断依据、汇总与导出）、`figures/*.pdf|svg|png`、`qc.json`、`figure_mapping.json`、`annotation_sources.json`、`figure_notes.md`、`result.json`（含 status、figure、checks、anomalies、uncertainty、sources、change_records、traceability、limits、failures）、`verification.json`、`guard_report.json`。

状态语义：均通过为 `ok`；QC fail、溯源重算不一致、导出缺格式、字体缺失降级等为 `partial` 并把原因写入 `limits/failures/anomalies`；无法读入、空表、纯文本、无请求字段或明确不支持请求为 `failed` 且 `failures` 非空、结构化成错误码。失败出口同样输出契约骨架：`figure={}`、全部必填字段、合法类型枚举。

关键判据：色差用 CIEDE2000 dE00 ≤ 10.0（`rules/export_spec.yaml`）；文字不转曲（PDF 嵌入字体、SVG 保留 `<text>`）；`figure_mapping.json` 与 `annotation_sources.json` 任一 mismatch 必须阻断或降级为 `partial` 并写 limits，不允许仅记 anomaly 仍输出 `ok`；多面板/facet 通过 `panel.mode=facet_wrap` 记录。误差线默认按正态性选 mean ± SEM 或 median + IQR；task 显式写明 SD｜SEM｜IQR 时按显式口径（支持 mean ± SD），带重复的两因素分组柱同样绘制并在图注写明定义。字段角色、图型覆盖与示例见 `references/chart-selection.md`、`references/field-conventions.md`、`references/export-spec.md`、`reports/chart-coverage.md`、`reports/real-cases.md`。

证据口径：只主张可核验的正确性与溯源，不主张性能优化或耗时下降；性能收益未证明。打包红线：UTF-8 文本 ≤50 个、单文件 ≤500 KB、总计 ≤2 MB、无二进制/符号链接/凭证；`SKILL.md` 保持精简，长表放 `references/` 与 `USAGE.md`。
