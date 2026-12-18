# 最小示例（示例数据，不是真实实验结果）

`example_case.csv` 是人为构造的示例：3 组 × 3 个重复，列名带单位。`example_case.json` 是同一份数据的最小 case 描述：`data_path` 指向同目录 `example_case.csv`，并声明 `output_contract`（覆盖 `result.json` 必备字段 `case_id`、`status`、`figure`、`checks`、`anomalies`、`uncertainty`、`sources`、`change_records`，与 `scripts/contract_guard.py` 的内置字段集一致）。

```
group,value (mg/L)
control,10.2
control,11.1
control,9.8
treated,15.4
treated,16.2
treated,14.9
rescue,11.8
rescue,12.4
rescue,11.1
```

## 调用

```bash
python scripts/run_case.py --data examples/example_case.csv --outdir /tmp/demo
```

按 case JSON 运行（推荐，会读出 `output_contract` 并在输出目录写 `guard_report.json`）：

```bash
python scripts/run_case.py --case examples/example_case.json --outdir /tmp/demo-case
python scripts/contract_guard.py --case examples/example_case.json \
    --result /tmp/demo-case/result.json --out /tmp/demo-case/guard_report.json
```

预期：`run_case.py` 退出码 0、`result.json#status=ok`，图件写进 `/tmp/demo-case/figures/`；`guard_report.json` 的 `ok=true`、`failures=[]`（退出码 0）。`--data` 与 `--case` 两条调用等价，后者额外把 `examples/example_case.json` 传给契约校验。

## 实际输出（本机 2026-12-14）

控制台：

```json
{"ok": true, "status": "ok",
 "figure": {"vector": ["/tmp/demo/figures/example_case_bar_error.pdf", "/tmp/demo/figures/example_case_bar_error.svg"],
            "raster": "/tmp/demo/figures/example_case_bar_error.png",
            "dpi": 300, "size_mm": [89, 60]},
 "checks": {"chart": "bar_error", "checks_total": 23, "checks_passed": 18, "checks_na": 5, "checks_failed": [], "checks_summary": "18 pass / 5 na / 0 fail", "verdict": "pass"},
 "anomalies": 0}
```

选型理由（写进 `figure_spec.json` 的 `chart` 段）：

```json
{"type": "bar_error", "rule": "bar_error",
 "reason": "one nominal factor with replicates: bars of the mean plus a dispersion whisker"}
```

图注（`figure_notes.md` 首行）：

> bar error of value (mg/L) by group. Marks show mean ± SEM. Differences vs control tested with
> BH-adjusted pairwise tests (alpha=0.05). n per level is given in the source table.

产物清单：

| 文件 | 说明 |
| --- | --- |
| `figures/example_case_bar_error.pdf` / `.svg` | 矢量图，文字可检索，字体已嵌入 |
| `figures/example_case_bar_error.png` | 1051 × 709 px，300 dpi |
| `work/figure_spec.json` | 选型轨迹、轴范围、误差线定义、显著性 |
| `work/qc.json` | 23 项核对，失败 0 |
| `figure_notes.md` | 图注 + 元素映射表 |
| `result.json` | 核对结论、verification 摘要与可复跑命令 |
| `verification.json` | 独立图稿核验 14 项（示例应为 pass） |
| `guard_report.json` | `result.json` 与 `output_contract` 的逐字段比对 |

独立核验可单独重跑：

```bash
python scripts/verify_figure.py --outdir /tmp/demo-case --strict
```

## 更换数据时只需改一处

把 `--data` 指向自己的表即可。列名不是 `group` / `value` 也能用：`role_synonyms` 覆盖常见中英文列名，也可以按 `references/field-conventions.md` 加自己的同义词。