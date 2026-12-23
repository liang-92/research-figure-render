# 交付质量对照 — research-figure-render

本表逐条列出当前版本的已有证据、缺失证据、对应文件与 `result.json` 字段，用于自查和后续维护。状态用“有证据 / 部分 / 缺失”。

| 维度 | 已有证据 | 缺失证据 | 对应文件 | `result.json` 字段 |
| --- | --- | --- | --- | --- |
| 功能与核验 | `scripts/run_case.py` 一条命令串起 `figure_spec -> render_figure -> qc --determinism -> mapping/annotation/notes -> result.json -> contract_guard -> verify_figure`；`verification.json` 独立复核 14 项（结果契约、规格、PDF/SVG/PNG、PNG 哈希、PDF 矢量字体、SVG 文本诊断、DPI/像素、QC 对齐、映射表、字体/配色/标签、notes、源哈希）；示例 case `status=ok`、QC `18 pass / 5 na / 0 fail`、verification `pass`；PDF 字体嵌入与 300 dpi 像素核对通过。自测 4 案例×3 轮哈希一致；新增 9 类边界×3 轮（facet_wrap、12 类别不倒挂、日期时间、中文+GBK、缺失列、CJK 字体缺失、受控导出失败、溯源 mismatch、权限不足）与篡改单点/类别拒绝负例；另覆盖 6 个合法输入边界与 3 个无效输入。 | 未做真实期刊投稿模板/排版系统端到端测试；整页混合图型拼版不在范围内（单图型 facet_wrap 已支持）；真实案例仅包内样本，样本量有限。 | `scripts/run_case.py`、`scripts/verify_figure.py`、`scripts/figure_spec.py`、`scripts/render_figure.py`、`scripts/qc.py`、`selftest/run_selftest.py`、`examples/example_case.json` | `status`、`figure`、`checks`、`verification`、`spec`、`mapping`、`annotation_sources`、`traceability`、`anomalies`、`uncertainty` |
| 同输入对照 | `scripts/baseline_compare.py` 对同一 3 个 CSV 跑 naive 与 Skill 两条路径：检查表折算 20.0 → 88.3（+68.3，相对 +341.5%），逐案 edge 20→85、fault 20→90、normal 20→90；标注正确率 0.00→1.00，输出完整度 0.333→1.000，人工步骤 12→9，同机墙钟 0.6→45.27 s 为原始对照记录，本包单次更慢，不构成耗时下降或性能优化证据；对照产物记录文件名、字节、SHA256、像素与 DPI 指纹，临时绝对路径不再作为唯一凭据。 | 未做独立第三方人工对照实验；naive 路径是包内脚本化基线，不是完整人类工作流；案例数只有 3 个，耗时受机器负载影响；性能优化与耗时下降未证明。 | `scripts/baseline_compare.py`、`gain_report.json`、`selftest/cases/`、`RUBRIC.md` | `status`、`checks`、`mapping`、`annotation_sources`、`traceability`、`elapsed_seconds`、`verification` |
| 溯源与创新 | `figure_mapping.json` 逐系列给出 x / y / colour 列、聚合、n、中心/区间与原始表重算；`annotation_sources.json` 逐条记录误差线、n、显著性、分箱、缺失格、轴范围来源与重算；`figure_mapping.json`/`annotation_sources.json` mismatch 升级为阻断：主结果降级 `partial` 并写结构化 `failures/limits`，独立 verifier 从源数据复算拒绝任何单点或类别篡改；CIEDE2000 本地实现通过 Sharma 34/34；矢量文字 PDF-only 阻断、SVG 文本诊断非阻断；新增独立 verifier 与便携化对照指纹。 | 未做任意期刊样式自动适配；没有图像语义/视觉审稿模型对照；标注覆盖依赖规格内已声明元素。 | `scripts/qc.py`、`scripts/theme.py`、`scripts/verify_figure.py`、`scripts/run_case.py`、`selftest/run_colour_audit.py`、`reports/traceability-sample.json` | `mapping`、`annotation_sources`、`traceability`、`checks`、`verification`、`audit`（位于 `work/qc.json`，result 以 `checks` 摘要引用） |
| 输入边界与稳定 | v0.9.6 轴绑定：两列数值显式 task/encoding x/y 直接生成散点；最终 encoding 从 resolved_fields 派生且 x≠y；显式 encoding.x 不被 chart.group 覆盖，group 编码为颜色/系列；`verify_figure.py` 的 declared_field_consistency 对声明字段未使用或 x=y 硬失败；显式 --case 且无 --task 自动读取同目录/input 根 task.md，空或不可读按无 task 并留 warning。v0.9.5 输入发现兼容 `dataset`/`dataset_path`/`csv`/`data_file`/`source`/`table_path` 与 `inputs`/`files` 字符串/对象/字典，缺失时递归扫描 case 目录并跳过非数据文件；零参数默认入口支持 `/input/case.json`、`/input/input/case.json` 与 `/app/output`，显式参数优先；`x/y/group/facet/value` 别名及 `chart`/`encoding`/`fields` 内映射生效，`task.md` 显式列名最优先。输入校验只拦截空表、纯文本、无任何数值列；少量数据、单列、重复索引、单位差异、20 列宽表、长标签均 `rc=0`、`status=ok`、verification `pass`（自测内实测）；PDF `/Type3`/缺字体仍阻断；SVG 无 `<text>` 或缺 `font-family` 只写 `warnings`/`audit`，不改 `qc.verdict` 与顶层 `status`；正常出图且 QC `pass` 才 `ok`，QC 有 fail 才 `partial`；`contract_guard` 与 source hash 校验；`--determinism` 复跑。 | 仅在 Windows 本机验证，跨操作系统 CI 未跑；输出目录搬走后源数据哈希检查会转为非阻断 warning；XLSX 依赖本机 pandas/openpyxl 环境。 | `selftest/run_selftest.py`、`scripts/qc.py`、`scripts/verify_figure.py`、`scripts/run_case.py`、`examples/example_case.json` | `status`、`anomalies`、`uncertainty`、`checks`、`contract`、`verification` |
| 文档与复用 | `SKILL.md` 给输入契约、12 图型判据、7 条硬禁用、输出清单和自测命令；`README.md`、`USAGE.md`、`SUBMISSION.md`、`LIMITS.md`、`defect_log.md`、`CHANGELOG.md`、`reports/chart-coverage.md`、`reports/real-cases.md`、`references/task-profile.md`、`examples/`、`selftest/` 可独立复跑；`compliance.json` 声明文件数与总字节。 | 仓库地址见 `GITHUB_URL.txt`（https://github.com/liang-92/research-figure-render），版本记录见 `CHANGELOG.md`；issue/PR 或第三方采用证据尚未收集；无公开 CI 徽章。 | `SKILL.md`、`README.md`、`USAGE.md`、`SUBMISSION.md`、`reports/`、`examples/`、`compliance.json` | `rules`、`reproduce`、`sources`、`contract`、`verification` |
| 仓库地址与版本 | `GITHUB_URL.txt` 保留约定两行格式；`SUBMISSION.md` 记录仓库地址字段；版本以 `CHANGELOG.md` 为准。 | issue/PR、第三方采用与星标证据未收集。 | `GITHUB_URL.txt`、`SUBMISSION.md` | 无（不写入 `result.json`） |

## 边界覆盖（自测内实际案例）

| 案例 | 输入特征 | 预期 | 本次结果 |
| --- | --- | --- | --- |
| `two_rows` / `one_column` / `duplicate_index` | 2 行小表 / 单列 / 重复索引 | 出图且 `ok`，独立核验 `pass` | 全部 `rc=0`、`status=ok`、verification `pass` |
| `unit_difference` | 同一物理量同时有 `mass_kg` 与 `mass_g` 列 | 不硬门禁，出图并核验 | `status=ok`、verification `pass` |
| `wide_table` | 2 组重复 6 行 × 20 个数值列 | 不因宽表判死 | `status=ok`、verification `pass` |
| `long_labels` | 40+ 字符英文/中文类别标签 | 能换行、字体兼容 | `status=ok`、verification `pass` |
| `empty_table` / `blank_file` / `non_numeric` | 空表 / 纯空白 / 无数值列 | 无法绘图才 `failed` | `status=failed`，对应异常码命中 |
| `svg_no_text` / `svg_no_font_family` / `pdf_type3` | 定向矢量诊断 | SVG 变体 `ok`；PDF 异常阻断 | SVG `ok`+warnings；PDF `partial`+`vector_text` fail |
| `boundary_suite`（9 类×3 轮） | facet_wrap、12 类别、日期时间、中文+GBK、缺失列、CJK 缺字、导出失败、溯源 mismatch、权限不足 | 成功项 `ok`；无法出图 `failed`；已出图降级 `partial`，均有 failures/limits | 见 `selftest/run_selftest.py` 包外报告 `boundary_suite` |
| `tamper_rejection`（单点/类别） | 篡改 `figure_mapping.json` 数值或类别 | `verify_figure.py --strict` rc=1，含独立重算失败 | 见包外报告 `tamper_rejection` |

## 同输入对照口径与指纹

`baseline_compare.py` 对同一份 CSV 跑两条路径：naive 只做最小可读图，Skill 走完整选型、审计与导出；两条路径用同一 10 项检查表逐项核对并折算为百分制（每项 10 分，共 10 项）。

| 案例 | 裸基线 | 加载 Skill | 差值 |
| --- | ---: | ---: | ---: |
| edge | 20 | 85 | +65 |
| fault | 20 | 90 | +70 |
| normal | 20 | 90 | +70 |
| 均值 | 20.0 | 88.3 | +68.3 |

其他对照指标：标注正确率 0.00 → 1.00（按 `axis_labels / bar_values / error_bar / significance / n_reported / caption` 六项 QC 通过率），输出完整度 0.333 → 1.000（png+pdf+svg），人工步骤 12 → 9，耗时 0.60 → 45.27 s（原始同机对照记录；本包单次更慢，不是耗时下降或性能优化证据，性能收益未证明；属包内对照）。`gain_report.json#fairness.raw_outputs_kept` 记录每组产物的 `file/bytes/sha256/pixel/dpi_meta`，`raw_output` 只保留 basename，便于在未保留临时目录时仍核验。

复跑命令（PowerShell 与 Python 通用参数；输出写到包外）：

```text
python scripts/run_case.py --case examples/example_case.json --outdir "%TEMP%/a-v088-example"
python scripts/verify_figure.py --outdir "%TEMP%/a-v088-example" --strict
python scripts/baseline_compare.py --cases selftest/cases --out gain_report.json --workdir "%TEMP%/a-v088-baseline-work"
python selftest/run_selftest.py --out "%TEMP%/a-v088-selftest/report.json"
python scripts/compliance_check.py --root . --out compliance.json --strict
```

`na` 表示该检查对此图型/此运行不适用（无误差线、无显著性、单系列、未开决定性等），不计入通过率分母，也不等于失败。`result.json#checks` 给出 `checks_total / checks_passed / checks_na / checks_failed / checks_summary`，一律采用 `pass / na / fail` 三元组。

## 可核验产物

| 文件 | 内容 | 核验方式 |
| --- | --- | --- |
| `out/verification.json` | 独立于渲染器的 14 项图稿核验：文件、哈希、PDF 矢量字体、SVG 文本诊断、DPI/像素、QC 对齐、映射表、字体/配色/标签、notes、源哈希 | `scripts/verify_figure.py --outdir out --strict` 返回 0；`result.json#verification.verdict=pass` |
| `out/figure_mapping.json` | 数据到图形逐系列映射：列角色、聚合、n、中心/区间、重算值与是否一致 | `verification.all_match=true` 为理想态；mismatch 写 `traceability_mismatch` 结构化失败并把 `status` 降级为 `partial`；独立 verifier 重算失败则拒绝通过 |
| `out/annotation_sources.json` | 图内标注逐条来源：误差线、n、显著性、分箱、缺失格、轴范围 | `verification.all_match=true`；每条含 `source` 与 `recomputed` |
| `reports/traceability-sample.json` | iris 真实案例上的完整运行样例 | 可直接对照 `figure_spec.json` 与源 CSV 复算 |

## 边界与口径说明

- naive 基线使用系统默认字体，中文列名会出现缺字形警告；这是基线自身问题，不作为 Skill 增益。
- SVG 的 `<text>` / `font-family` 缺失只作非阻断诊断写入 `qc.json#warnings` 与 `audit.vector_text`；不得把它重新接回顶层 `status`。
- `reports/traceability-sample.json` 是运行产物样例，不是手写摘要；其中源文件只写 basename。
- 仓库地址项只记录仓库地址（`GITHUB_URL.txt`）与 `CHANGELOG.md` 版本记录。