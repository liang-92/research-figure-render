# USAGE

## 0. 环境

```bash
python --version            # 3.10+
pip install matplotlib numpy pandas scipy pyyaml pillow openpyxl
```

字体检查（缺 CJK 字体时图上中文会变成方块，qc 的 `fonts` 项会 fail）：

```bash
python -c "from matplotlib import font_manager as fm; print(sorted({f.name for f in fm.fontManager.ttflist}))"
```

## 1. 一次完整出图（推荐）

```bash
python scripts/run_case.py \
    --case /input/case.json \
    --task /input/task.md \
    --data /input/data.csv \
    --outdir /app/output
```

参数说明：

| 参数 | 必需 | 说明 |
| --- | --- | --- |
| `--case` | 否 | `case.json`，可提供 `case_id`、`data_path`/`dataset`/`dataset_path`/`csv`/`data_file`/`source`/`table_path`、`inputs`/`files`、`profile`、`output_contract`；缺省时若 `/input/case.json` 或 `/input/input/case.json` 存在则自动使用 |
| `--task` | 否 | `task.md`，识别单栏/双栏、构成比与显式 SD/SEM/IQR 口径，也可显式写 `x: 列名`/`y: 列名`/`group: 列名`/`facet: 列名`/`value: 列名`（优先于 case 映射）；缺省时按 case 同目录 `task.md` → case 所在 `input` 根目录 `task.md` → 默认输入根顺序自动发现；文件为空或不可读时按无 task 继续并记录 warning |
| `--data` | 否 | 直接指定数据文件，优先于 `case.json` 里的路径；未提供时按 `dataset*`/`csv`/`data_file`/`source`/`table_path`/`inputs`/`files` 顺序发现（相对路径按 case 目录解析），全缺时递归扫描 case 目录的数据表（跳过 task/字典/契约/报告） |
| `--outdir` | 否 | 结果目录，默认 `/app/output`，内部会建 `work/` 与 `figures/`；显式传入优先 |

返回结构（写到 `<outdir>/result.json`）：

```json
{
  "case_id": "case_normal",
  "status": "ok",
  "figure": {"vector": ["...pdf", "...svg"], "raster": "...png", "dpi": 300, "size_mm": [89, 60]},
  "checks": {"qc": "...qc.json", "charts": null, "checks_total": 23, "checks_passed": 18, "checks_na": 5, "checks_failed": [], "checks_summary": "18 pass / 5 na / 0 fail", "verdict": "pass"},
  "anomalies": [],
  "uncertainty": [],
  "reproduce": "python scripts/run_case.py --data ... --outdir ..."
}
```

字段解析优先级：`task.md` 显式列名 > `case.json`/`encoding`/字段别名 > `case.chart` > 自动推断。最终 `result.json#resolved_fields` 与 `work/figure_spec.json#encoding` 必须一致；显式 x 不被 `chart.group` 覆盖，而作为颜色/系列编码，x 与 y 相同或声明字段未使用会在 `verification.json` 的 `declared_field_consistency` 硬失败。

`status` 三档：`ok`（已出图且 QC、溯源独立重算与导出全过）、`partial`（已出图但 QC fail、映射/标注 mismatch、CJK 字体缺失回退或导出缺格式，原因写入 `failures/limits`）、`failed`（无法出图、不支持示意图/流程图/插画、输入不可解析或显式请求字段缺失，`stage` 指出在哪，且 `failures` 非空）。

## 2. 分步执行

### 2.1 生成规格

```bash
python scripts/figure_spec.py --data data.csv --case-id c1 --out out/work/figure_spec.json \
    [--profile single_column|one_half_column|double_column|slide] [--part-of-whole] [--log-y] [--rules rules/]
```

- `--part-of-whole`：声明这组数是一个整体的构成，只有这时才允许饼图。
- `--log-y`：手工强制对数轴；不给则由 `analysis.yaml#axis.auto_log_span_ratio` 决定，并记录理由。
- 输出 `figure_spec.json`，关键段落：

```json
{
  "chart": {"type": "bar_error", "rule": "bar_error", "reason": "...", "trace": [{"clause": "n_nominal", "expected": "==1", "actual": 1, "pass": true}]},
  "axes": {"y": {"scale": "linear", "limits": [0.0, 14.6], "zero_baseline": true}},
  "annotations": {"error_bar": {"kind": "sem", "definition": "mean ± SEM"}, "significance": {"control": "KO", "letters": {"KO": "a", "Rescue": "c", "WT": "b"}}}
}
```

解析失败（找不到数值列）时退出码 3，规格里写 `{"ok": false, "error": ...}`。

### 2.2 渲染

```bash
python scripts/render_figure.py --spec out/work/figure_spec.json --data data.csv --outdir out/figures/
```

只读规格。图型不在支持列表里会抛 `unsupported chart type`，不会静默画成别的。

支持：`bar bar_error hbar grouped_bar heatmap heatmap_time line multiline scatter scatter_colour violin histogram`。

### 2.3 核对

```bash
python scripts/qc.py --spec out/work/figure_spec.json --data data.csv \
    --figure out/figures/c1_bar_error.png --out out/work/qc.json [--determinism] [--strict]
```

`--determinism` 会在临时目录里重渲染两次比对哈希，慢约一倍，交前必跑。`--strict` 让 fail 变成退出码 1。

### 2.4 契约校验

```bash
python scripts/contract_guard.py --case /input/case.json --result out/result.json --out out/guard_report.json
```

调用方没有提供 `output_contract` 时加 `--allow-default`，用内置字段集并在报告中注明来源。

### 2.5 打包合规

```bash
python scripts/compliance_check.py --root . --out compliance.json --strict
```

六项：文件数 ≤50、单文件 ≤500 KB、总 ≤2 MB、无二进制、无符号链接、无明文凭证；另查 UTF-8 可解码、无 base64 长行、`SKILL.md` frontmatter 与 8 KB 上限。

## 3. 自测与对照

```bash
python selftest/run_selftest.py --runs 3 --out "%TEMP%/a-selftest/report.json"   # 四案例 × 三轮，报告在包外
python scripts/baseline_compare.py --workdir "%TEMP%/a-gain/work" --out "%TEMP%/a-gain/gain_report.json"
```

`baseline_compare` 用同一份表、同一份权重检查单分别评朴素路径与本包路径；两组原始产物都写在包外临时目录，可逐张打开比对。自测与对照都不向包内写 `_t/` 或 `work/`。

## 4. 换成自己的规则

所有阈值都在 `rules/*.yaml`，改规则不需要改代码：

- 新增领域列名：在 `field_conventions.yaml#role_synonyms` 加同义词。
- 换期刊：在 `export_spec.yaml#profiles` 加一档栏宽，或改默认档。
- 收紧显著性：改 `analysis.yaml#significance.alpha` 与 `min_group_n`。
- 换色板：`palette.yaml#categorical` 保持顺序即可，`qc` 会自动重做灰度与色觉审计。

## 5. 返回码

| 码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1 | 核对未通过（`qc --strict` / `run_case` 的 partial） |
| 2 | 契约缺字段或 result.json 缺失 |
| 3 | 规格阶段失败（没找到可用数值列等） |