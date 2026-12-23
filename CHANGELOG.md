# CHANGELOG

## v0.9.6 — 2026-12-22（显式轴绑定、字段一致性与自测耗时收口，代码 0.1.21）

- `scripts/figure_spec.py`：重写字段意图与散点轴绑定逻辑，`apply_scatter_axis_intent` 去除无默认值的 `next(...)`，当数据仅两列数值或 task/encoding 显式给出 x/y 时直接从解析字段生成编码；缺失字段、非数值 y 或 x=y 冲突返回结构化 `axis_field_invalid` 失败，不抛未捕获异常。最终 `encoding.x/y` 由 `resolved_fields` 派生，优先级为 task 显式列名 > case/encoding/字段别名 > case.chart > 自动推断；显式 encoding.x 与 task x 为绑定字段，不再被 `chart.group` 覆盖，存在 nominal group 时编码为颜色/系列并在选型理由中说明；`unused_columns` 与最终编码一致并写入规格及 `structure.roles`。
- `scripts/run_case.py`：显式 `--case` 且省略 `--task` 时按“显式 `--task` > case 同目录 `task.md` > case 所在 `input` 根目录 `task.md` > 默认根目录”顺序自动发现；文件不存在、不可读或为空时按无 task 继续并写入 `warnings`（`task_empty`/`task_unreadable`）。结果补充 `resolved_fields`、`unused_columns`、`warnings`；spec 结构化失败写入失败详情。
- `scripts/verify_figure.py`：新增硬门禁 `declared_field_consistency`，当最终 encoding 的 x/y 相同、task/encoding 声明字段未被最终编码使用、或显式 group 在存在显式 x 时未进入颜色/行列等角色时判失败并写明原因与字段清单。
- `scripts/qc.py`、`scripts/theme.py`：字体可用族与字体配置按规则缓存；确定性复跑改为同进程两次独立渲染并比较 PNG 哈希，保留真实渲染与逐字节核验。
- `selftest/run_selftest.py`：新增 `check_round9_regressions` 回归（两列显式散点、encoding x/y 别名、字段别名与 task 优先级、case 同目录 task.md 自动发现、显式 x 与 chart.group 共存、空 task 文件 warning、篡改 encoding x=y 被严格核验拒绝）；输入校验、边界套件与四案例系列使用受控并发加速，断言与覆盖不删减；完整自测在 1200 秒内完成。
- `README.md`、`SUBMISSION.md`、`RUBRIC.md`、`LIMITS.md`、`USAGE.md`、`SKILL.md`、`defect_log.md`：同步 v0.9.6 版本、轴绑定优先级、`task.md` 自动发现与验证门禁说明；`gain_report.json` 保持 `comparison_kind=non-agent`、`agent_gain_verified=false`、使用增益 0/N/A，不作为端到端使用增益证据。
- 保持 50 个文件、无新增包内文件；旧图型、误差线、QC 阈值与既有输出契约保持兼容。

## v0.9.5 — 2026-12-21（输入发现、默认入口与字段别名兼容，代码 0.1.20）

- `scripts/run_case.py`：扩展数据发现，支持 `dataset`、`dataset_path`、`csv`、`data_file`、`source`、`table_path` 等键，`inputs`/`files` 支持字符串、对象、字典（取路径值）；相对路径按 `case.json` 所在目录解析；显式数据键缺失时递归扫描 case 目录的 `.csv/.tsv/.txt/.xlsx`，跳过 `task.md`、字典、契约、报告类文件，优先文件名含 `data/measure/observation/raw` 的表，多个候选取数值列数与行数最多且非全文本者，找不到才报 `data_not_found`。
- `scripts/run_case.py`：默认入口 `--outdir` 为 `/app/output`；省略 `--case`/`--task` 时自动读取 `/input/case.json`、`/input/task.md`，并兼容 `/input/input/case.json` 与同目录 `task.md`；显式参数保持最高优先级。
- `scripts/run_case.py`、`scripts/figure_spec.py`：字段别名归一（`x/y/group/facet/value` 及 `xvar/yvar/time_field/outcome/factor/color/hue/category/panel/value(s)/count` 等），读取顶层与 `case.chart`/`case.encoding`/`case.fields` 内的同义映射；`task.md` 显式列名优先于 case 映射，case 映射优先于自动推断；新增 `--facet-field` 传递。
- `selftest/run_selftest.py`：新增 `check_input_discovery` 回归，覆盖 `dataset` 键且不传 `--data`、`inputs` 嵌套对象、递归扫描跳过非数据文件、零参数默认入口、`/input/input` 兼容、`x/y` 编码别名、`group` 图表别名与 `task.md` 字段优先级；原有 4 案例×3 轮、9 类边界×3 轮、确定性、篡改拒绝、误差线与导出/字体回归全部保留。
- `README.md`、`SUBMISSION.md`、`RUBRIC.md`、`LIMITS.md`、`USAGE.md`、`SKILL.md`、`CHANGELOG.md`、`gain_report.json`：同步 v0.9.5 版本与中性产品口径；`gain_report.json` 保持脚本基线真实测量值、`comparison_kind=non-agent`、`agent_gain_verified=false`、使用增益 0/N/A，不作为端到端使用增益证据。
- 保持 50 个文件、无新增包内文件；旧算法、误差线规则、图型选择、QC 阈值、独立核验逻辑与输出契约不变。

## v0.9.4 — 2026-12-21（文档净化与版本冻结，代码 0.1.19）

- 文档与脚本注释/自测文案清理：去除与产品无关的评估性表述、过期发布时态和重复免责句，改为中性产品与证据表述；不改变图表算法、误差线规则、图型选择、QC 阈值、独立核验逻辑与输出契约。
- `SKILL.md`、`README.md`、`SUBMISSION.md`、`RUBRIC.md`、`LIMITS.md`、`USAGE.md`、`defect_log.md`、`reports/`、`references/`、`gain_report.json`：同步 v0.9.4 版本引用与中性口径；保留 `GITHUB_URL.txt` 与仓库地址，版本以本 `CHANGELOG.md` 为准。
- 重跑完整自测（4 案例×3 轮、9 类边界×3 轮、覆盖矩阵 15/15、篡改拒绝、误差线套件、输入校验与矢量策略）与只读副本合规检查，确认无回退；详细结果见证据与自测报告。
- 保持 50 个文件；`gain_report.json` 保留脚本基线实测值、`comparison_kind=non-agent`、`agent_gain_verified=false`、使用增益 0/N/A，不虚构端到端使用增益。

## v0.9.3 — 2026-12-21（分组柱误差棒遗漏修复与显式 SD 支持，代码 0.1.18）

- `scripts/figure_spec.py`：`grouped_bar` 在单元有重复观测时补建 `annotations.error_bar`（此前渲染器已写好 `yerr` 分支，但规格阶段只对 `bar_error/hbar/line/multiline/violin` 生成误差棒，导致带重复的两因素分组柱静默无误差线）；无重复组仍不画。
- `scripts/figure_spec.py`、`scripts/run_case.py`、`scripts/qc.py`、`scripts/verify_figure.py`：task 显式写明 SD/SEM/IQR 时按显式口径覆盖自动正态性选择（默认仍为 mean ± SEM 或 median + IQR）；`figure_mapping.json` 记录 `dispersion`，均值中心重算与独立核验兼容 `sem`/`sd`。
- `selftest/run_selftest.py`：新增 `check_error_bar_suite`，覆盖带重复分组柱默认 SEM、task 显式 SD、无重复不画 3 个变体，断言误差棒种类、图注定义与须线上下界逐项等于独立重算值。
- `README.md`、`SUBMISSION.md`、`SKILL.md`、`USAGE.md`、`LIMITS.md`、`references/chart-selection.md`、`rules/analysis.yaml`、`defect_log.md`：同步口径与版本。

## v0.9.2 — 2026-12-20（文档口径与证据声明修正，代码 0.1.17）

- `RUBRIC.md`、`SUBMISSION.md`：清理 v0.9.1 文档中过期的发布时态口径，改为中性发布说明；保留 `GITHUB_URL.txt` 与仓库地址，版本以本 `CHANGELOG.md` 为准。
- `RUBRIC.md`、`SUBMISSION.md`、`LIMITS.md`、`README.md`、`SKILL.md`：撤回性能优化/耗时下降主张，明确同输入墙钟记录中本包单次更慢、性能收益未证明；保留 heatmap_time、独立 verifier、篡改拒绝、coverage 15/15 与九类边界×3 正确性证据。
- 算法与自测逻辑不改；保持 50 文件与 `comparison_kind=non-agent`、`agent_gain_verified=false`、使用增益 0/N/A。

## v0.9.1 — 2026-12-19（残余问题修复，代码 0.1.16）

- `scripts/figure_spec.py`：`heatmap_time` 纳入 summary；summary 键按 `axes.y → axes.x` 的（行、时间）顺序生成；两向 `heatmap` 的轴语义与渲染器行/列对齐；矩阵单元固定按均值汇总并写入 `structure.role_inference` 依据。
- `scripts/run_case.py`、`scripts/verify_figure.py`：修复 `_summary_series`/`_mapping_document`/独立重算对 `heatmap`/`heatmap_time` 的键顺序与旧规格 CELL 回退；保留 traceability 重算硬门禁与篡改检测；`annotation_sources.json` 对 n 标签按系列号精确匹配。
- `rules/chart_selection.yaml`、`scripts/figure_spec.py`：修复 `cov_scatter_colour`（含数值时间单位 h + 两个连续测量）被误判为单轴 `line_time` 的旧回归：`n_numeric` 计入数值型时间列、`scatter_colour_third` 规则前移到 `line_time` 之前；三条列均在图中编码（x/y/colour），覆盖矩阵按实际路由重跑而非沿用旧记录。
- `scripts/theme.py`：新增受控测试 failpoint `FIGURE_EXPORT_FAIL_FORMAT`，导出失败降级路径可复跑。
- `selftest/run_selftest.py`：新增 `check_boundary_suite`（9 类边界 × 3 轮，保留结构化 result/failures/limits）与 `check_tamper_rejection`（单点值、单类别篡改均被 strict verifier 拒绝）。
- `selftest/fixtures/coverage_fixtures.json`、`selftest/run_coverage.py`：新增 `cov_c1c2c3`、`cov_datetime`、`cov_heatmap_time_sites`（10 站点 time/site/value）并重跑 15 夹具矩阵。
- `LIMITS.md`、`SUBMISSION.md`、`RUBRIC.md`、`README.md`：区分 facet_wrap（已支持）与整页混合图型拼版（不支持）；清理旧 GitHub 表述；不把未验证项写成已通过。

## v0.9.0 — 2026-12-19（交叉复核增强）

- SKILL.md 压缩至 ≤7500 B，详情留在 references/USAGE；保留合法 frontmatter。
- `scripts/figure_spec.py`：新增 `structure.role_inference`，逐字段记录角色、类型、单位、规则/显式覆盖依据；保留 time+nominal 多系列 line 与散点轴绑定修复。
- `scripts/run_case.py`：不支持请求（示意图/流程图/插画）显式 failed；显式请求字段缺失 failed；失败出口输出 `figure={}`、`failures/limits` 非空结构化错误；CJK 字体缺失显式 partial；导出失败记录失败格式；映射/标注 mismatch 从仅 anomaly 升级为阻断并降级 partial。
- `scripts/verify_figure.py`：新增 `independent_traceability_recompute`，不信任存储的 matches 布尔，直接读源数据重算均值/中位数/区间/n/类别集合；单点或类别篡改在 strict 模式被拒绝。
- `scripts/theme.py`：保留字体回退链并支持测试注入 `FIGURE_FONT_DISABLE_CJK` 验证缺字降级。
- `gain_report.json`：显式标记 `comparison_kind=non-agent`，端到端使用增益未单独验证，按 0/N/A 记录。

## 0.1.14 — 2026-12-18

v0.8.9：复核缺陷修复；50 个文件。

- `scripts/figure_spec.py`、`rules/field_conventions.yaml`：整数 time 列先识别时间语义，命中 time+numeric 输出 line（保留 multiline 多系列行为）；名义 group 保留为颜色/series；新增 `data_dictionary` 与 `axis_mapping`，按 case/task 与数据字典绑定散点 x=剂量(mg, linear)、y=响应(%, linear)，连续轴不再标 categorical。
- `scripts/run_case.py`、`scripts/render_figure.py`、`scripts/qc.py`：失败出口经契约骨架输出 `figure={}`、全部必填字段与明确 failure code；支持 numeric time 折线渲染；`figure_notes.md` 明示源单位保留与不换算策略。
- `rules/chart_selection.yaml`：同步散点轴语义说明；既有 PDF-only 阻断与 SVG 非阻断诊断保持不变。

## 0.1.13 — 2026-12-17

v0.8.8：补齐独立图稿核验、边界覆盖与交付质量对照；50 个文件。

- 新增 `scripts/verify_figure.py`：只读输出目录的 `result.json`、`figure_spec.json`、`qc.json`、`figure_mapping.json`、`annotation_sources.json` 与 PDF/SVG/PNG，独立复核 14 项并写 `out/verification.json`；`run_case.py` 在 `contract_guard` 后自动调用，把 verdict/失败项回填 `result.json#verification`。
- 合并腾位：删除自动生成的 `selftest/COVERAGE.md`，`scripts/run_coverage.py` 改为把 `COVERAGE.md` 写到包外 `OUT_DIR`；保持 50 文件上限。
- `selftest/run_selftest.py`：`check_input_validation` 扩展为 3 个负例 + 6 个正例（新增单位差异、20 列宽表、长标签），正例要求 `status=ok`、QC pass 且 `verification=pass`；`check_vector_text_policy` 同时断言 verification verdict，SVG 变体 pass、PDF `/Type3` fail。
- `scripts/baseline_compare.py`：对照产物记录 `artifact_fingerprints`（文件名/字节/SHA256/像素/DPI）并把 `raw_output` 收敛为 basename，避免临时绝对路径成为唯一凭据；重跑 `gain_report.json`。
- `RUBRIC.md`：改为交付质量对照（已有证据/缺失证据/对应文件/`result.json` 字段 + 公开仓库链接），并列出边界覆盖表；`README.md`、`SUBMISSION.md`、`SKILL.md`、`examples/README.md` 同步。

### 实测

- 示例 case：`run_case.py` rc=0、`status=ok`、QC `18 pass / 5 na / 0 fail`、verification 14/14 pass。
- 6 个合法边界（two_rows、one_column、duplicate_index、unit_difference、wide_table、long_labels）均 `status=ok` 且 verification pass；3 个无效输入均 `status=failed`。

## 0.1.12 — 2026-12-17

v0.8.7：矢量文本检查恢复 PDF-only 阻断，SVG 文本扫描降为非阻断诊断；50 个文件 / 397339 字节。

- `scripts/qc.py#vector_text`：检查状态只由 PDF 决定（无 `/Type3`、有 `/Font` 且嵌入字体子类型）；SVG 的 `<text>` 与 `font-family` 扫描写入顶层 `warnings`（`svg_text_missing` / `svg_font_family_missing`，`blocking=false`）与 `audit.vector_text`，不进入 `checks_failed`，不改变 `verdict` 与 `run_case` 顶层 `status`；PDF 真异常仍按原规则 fail。
- `selftest/run_selftest.py#check_vector_text_policy`：新增 4 个定向变体（正常、SVG 无 `<text>`、SVG 无 `font-family`、PDF 注入 `/Type3`）；前两者要求 `status=ok`、QC pass、`--strict` rc=0 且 warnings 记录对应诊断；PDF 异常要求 QC fail、`status=partial`、`--strict` rc=1。
- `SKILL.md`、`SUBMISSION.md`、`RUBRIC.md`、`references/export-spec.md`、`README.md` 同步 PDF 阻断 / SVG 诊断非阻断口径与版本；`compliance.json` 按最终文件重算。

### 实测

- 自测：4 案例 × 3 轮通过，`vector_text_policy=true`，`package_unchanged=true`，包内 50 文件。
- 定向用例：`normal_control`、`svg_no_text`、`svg_no_font_family` 均 `status=ok`、QC `verdict=pass`、`--strict` rc=0；`pdf_type3` 为 `status=partial`、QC `verdict=fail`、`--strict` rc=1、`checks_failed=[vector_text]`。

## 0.1.11 — 2026-12-17

v0.8.6：恢复主状态语义并保留证据补充；50 个文件 / 389344 字节。

- `scripts/run_case.py#_validate_input`：只拦截空表、空白/不可解析文件、纯文本（无数值列）与缺少数值度的输入，写 `empty_table` / `case_input_invalid` 并 `status=failed`；不再因少于 3 行、少于 2 列、重复 index/idx 判死，合法小表、单列分布与汇总表继续出图。
- `scripts/run_case.py`：主状态恢复为 `ok if qc.verdict == "pass" else "partial"`，移除 `trace_ok` 对 status 的强制降级；`traceability_mismatch` 保留 `figure_mapping.json` / `annotation_sources.json` 重算比对，并写入 anomaly（含失败 series/annotation 列表）与 uncertainty，不强制 partial。只有无法产出图件才 failed。
- `selftest/run_selftest.py#check_input_validation`：改为 3 个负例（empty_table、blank_file、non_numeric）+ 3 个正例（two_rows、one_column、duplicate_index）；正例断言 `status in (ok, partial)`、已产出矢量/位图、且不含输入拦截 anomaly。
- `SKILL.md`、`RUBRIC.md`、`USAGE.md`、`SUBMISSION.md`、`README.md`、`defect_log.md` 同步主状态/输入校验/溯源语义与版本；`compliance.json` 按最终文件重算。
- 与 v0.7.2 基线包对比：恢复 `status` 只由出图与 QC 决定；保留 v0.8.x 新增的 mapping/annotation/contract/示例 case 等低风险证据，不改图型规则与输出三格式。

### 实测

- 示例 case：`python scripts/run_case.py --case examples/example_case.json --outdir <包外>` rc=0、`status=ok`、`checks_summary=18 pass / 5 na / 0 fail`；`contract_guard.py` rc=0、8 字段全过。
- 4 案例 × 3 轮自测 rc=0，`package_unchanged=true`，包内 50 文件；输入校验正例 `two_rows`/`one_column`/`duplicate_index` 均 `status=ok` 且出图，负例 `empty_table`/`blank_file`/`non_numeric` 均 `status=failed`。

## 0.1.10 — 2026-12-16

v0.8.5：示例目录补可复跑的 case JSON 与输出契约；包仍 50 个文件。

- 新增 `examples/example_case.json`：`case_id=example_case`、`data_path=example_case.csv`、`output_contract` 覆盖 `case_id / status / figure / checks / anomalies / uncertainty / sources / change_records` 八个字段。
- `examples/README.md`：补按 case JSON 运行与 `scripts/contract_guard.py` 的命令，保留原 `--data` 调用。
- 合并腾位：`selftest/SELFTEST.md` 的说明并入 `README.md`「自测」节并删除该文件，仍 50 个文件。
- `README.md`、`SUBMISSION.md`：同步版本、文件数与总计 382827 字节；`compliance.json` 按最终文件重算。

### 实测

- `python scripts/run_case.py --case examples/example_case.json --outdir "%TEMP%/a-v085-example"`：rc=0，`status=ok`，`checks_summary=18 pass / 5 na / 0 fail`，`guard_report.json` `ok=true`、8 字段全过。
- `python scripts/contract_guard.py --case examples/example_case.json --result "%TEMP%/a-v085-example/result.json" --out "%TEMP%/a-v085-example/guard_report.json"`：rc=0，`failures=[]`。
- 4 案例 × 3 轮自测 rc=0，`package_unchanged=true`，包内 50 文件 / 382827 字节。

## 0.1.9 — 2026-12-16

v0.8.4：坏输入先判失败，再谈出图；自测补四类负例与独立 baseline 指标。

- `scripts/run_case.py#_validate_input`：CSV 少于 3 行、少于 2 列、没有可用数值列、`index`/`idx` 列重复时，在选图前写 `status=failed`、`stage=input`、`anomalies[].code=insufficient_data|case_input_invalid`，不再画出一张“好看的”图。
- `scripts/figure_spec.py`：单独调用时复用同一校验，坏表写 `{"ok": false, "error": ...}` 并返回 2，避免绕过 `run_case`。
- `selftest/run_selftest.py#check_input_validation`：2 行、单列、非数值、重复索引四类负例均断言 `failed/partial` 与预期错误码；完整自测必须四项全过。
- `scripts/baseline_compare.py`：同 3 个 case 的 naive pandas/matplotlib 第二实现记录 steps、耗时、错误数、输出完整度，`gain_report.json` 只引用可复算的逐项 items。
- 保持 SVG/PDF/300dpi PNG、`qc.json`、`figure_mapping.json`、`annotation_sources.json` 输出不退化。

## 0.1.8 — 2026-12-15

v0.8.3：修图件 profile 误判与 result 字段缺口。

- `scripts/run_case.py#_flags_from_task`：不再把运行时契约里的 `Office/slide/diagram` 当成 `slide` profile；只有显式 `profile:` 或“单栏/双栏/通栏”才切换版面。iris/concrete/wine 公开数据集在带 `task.md` 时恢复 300 dpi、`status=ok`。
- `result.json` 新增 `sources`（数据、case、task 的路径、字节与 SHA256）与 `change_records`（读取行数、丢空列、缺失格）；失败路径同样保留这两个字段。
- `scripts/contract_guard.py` 的内置字段集加入 `sources`、`change_records`。

## 0.1.7 — 2026-12-15

v0.8.2 文档口径修订：只改文档，不新增文件，仍 50 个。

- `README.md`：删除无包内来源的主观四项 1.75 / 5.00；同输入对照改为指向 `gain_report.json#cases[].baseline.items` / `.skill.items` 的逐项布尔，不再写工作区归档的四项汇总计数。
- `CHANGELOG.md`：历史 `objective_gain.py` 记录标明“出包工作区脚本，不随包、不可作为包内证据”；包内证据以 `gain_report.json` 的逐项 items 为准。
- `reports/real-cases.md`：移除工作区归档路径与 `cd` 构建命令，复跑命令改为从包根调用 `python scripts/run_case.py`，`case.json` 由工作区提供并明确不随包、不可作为包内证据。
- `RUBRIC.md`：20.0 → 88.2 保留，注明为包内自建检查表折算。

## 0.1.6 — 2026-12-15

v0.8.1 修正：只改自测/合规/计数口径，不改图型规则与渲染逻辑。

- `selftest/run_selftest.py`：报告默认写到包外临时目录，运行前后统计包内文件数与总字节，要求仍为 50 文件且字节不变；子进程禁用字节码写入。自测不再向包内写 `selftest/test_report.json`。
- `scripts/compliance_check.py`：移除 `_t`、`_tmp`、`work`、`__pycache__` 的跳过；包内出现这些目录直接判 P0 `no_workdirs`。`compliance.json` 在 SKILL 定稿后按实际文件重算。
- `scripts/qc.py`、`scripts/run_case.py`：QC 结果增加 `checks_na` 与 `checks_summary`；`result.json#checks` 与 `figure_notes.md` 统一为 `pass / na / fail` 三元组。
- 文档与 RUBRIC 的复跑命令改为包外临时目录，不再在包内建 `_t`。

### 实测

- 自测退出后包内仍 50 文件，文件清单与字节同冻结值。
- 合规复跑 `frontmatter.bytes` 等于 `SKILL.md` 实际字节，verdict=pass。
- 真实案例 QC：concrete 13 pass / 10 na / 0 fail，iris 与 wine 各 18 pass / 5 na / 0 fail。

## 0.1.5 — 2026-12-15

本次打磨聚焦可核验产物与矢量文本检查，不改图型规则。

### 新增

- `scripts/run_case.py`：新增 `_mapping_document` 与 `_annotation_document`。每次运行写出 `out/figure_mapping.json` 与 `out/annotation_sources.json`；`result.json` 增加 `mapping`、`annotation_sources`、`traceability`。
- `scripts/run_case.py`：映射按系列记录 x / y / colour 列、聚合方式、n、中心、上下界，并从原始表重算；标注逐条记录误差线、n、显著性、分箱、缺失格、轴范围的来源与重算值。
- `scripts/run_case.py`：新增 `traceability_mismatch` 异常；任一 `matches=false` 时 `status=partial`，不静默通过。
- `reports/traceability-sample.json`：iris 案例完整样例，3 个系列、8 条标注全部 `matches=true`。
- `RUBRIC.md`：逐项证据矩阵，同输入对照写 20.0 / 88.2 / +68.2，公开仓库链接单独列示。

### 修改

- `scripts/qc.py#vector_text`：从只查 PDF 扩为同时查 SVG；PDF 仍要求无 `/Type3`、有嵌入字体，SVG 要求 `<text>` 与 `font-family`。检查总数仍为 23，不新增计数。
- `SKILL.md`：输出表增加两份溯源文件；判据节写明文字不转曲与 `all_match` 门槛；步骤 6 改为图注加映射表与标注来源表。
- `SUBMISSION.md`：更新到 v0.8，换成 20.0 → 88.2 的同输入对照，删除旧版自述式四项计数口径。

### 实测

- 自测四案例 4/4 `status=ok`，PNG 哈希三轮一致。
- 真实案例 concrete / iris / wine 均 `status=ok`，QC 13 pass / 10 na / 0 fail、18 pass / 5 na / 0 fail、18 pass / 5 na / 0 fail，`checks_failed=[]`。
- 自测与真实共 7 个案例的 mapping / annotation 均 `all_match=true`。
- `python scripts/baseline_compare.py --cases selftest/cases --out "%TEMP%/a-gain/gain_report.json" --workdir "%TEMP%/a-gain/work"`：baseline 20.0、skill 88.2、gain +68.2、relative +341.0%。

## 0.1.0 — 2026-12-14

首个完整版本。按"先保证 result.json 合法，再追求图更漂亮"的顺序搭出来。

### 新增

- `scripts/figure_spec.py`：读表 → 归一表头与单位 → 类型推断 → 角色分配 → 决策表选型 → 分组统计与显著性 → `figure_spec.json`（含逐条决策轨迹）。
- `scripts/render_figure.py`：12 种图型的确定性渲染，只读规格；PDF/SVG/PNG 三格式导出，`pdf.fonttype=42`，`svg.fonttype=none`。
- `scripts/theme.py`：字体链回退、Okabe-Ito 色板、Machado 2009 色觉模拟、灰度亮度差、色差审计（0.1.2 起判定口径为 CIEDE2000）、导出封装。
- `scripts/qc.py`：23 项逐元素核对（源哈希、选型重算、硬禁用、轴覆盖、零基线、对数理由、轴标签与单位、系列数、图例、柱值回算、误差线、显著性复算、色彩安全、字体、导出分辨率、矢量文本、行去向、类别可读性、样本量、图注、面板标签、决定性、色标范围）。
- `scripts/contract_guard.py`：兼容四种 output_contract 形态，缺字段退出码 2。
- `scripts/compliance_check.py`：六项打包审计 + UTF-8 / base64 长行 / frontmatter。
- `scripts/baseline_compare.py`：同一检查单、同一机器、两组原始产物并存的公平对照。
- `scripts/run_case.py`：单入口，失败保留中间产物并写 `status/stage`。
- `selftest/run_selftest.py` + 三份夹具（normal / edge / fault），三轮比对 PNG 哈希。
- 六份 yaml 规则外置，改规则不改代码。

### 本次自查修掉的缺陷

见 `defect_log.md`：D01–D08。其中 D02（误差线被当成边界值画成 0 到 SEM）、D03（CJK 字体链未生效导致中文缺字）、D04（热图坐标轴块早于 `axes` 构造触发 UnboundLocalError）属于会直接毁图或崩链的 P0。

### 已知未做

- 整页多面板拼版（混合图型）。
- 双因素方差分析与交互效应。
- 置信带与核密度图。
- 交叉表/类别的精确检验（目前只有两两比较 + BH）。

### 实测

- 自测：4 案例 × 3 轮，全部通过，PNG 哈希三轮一致。
- 逐元素核对：23 项中 normal 通过 18、multiline 17、edge 13、fault 18，四者 `checks_failed` 均为空。
- 对照：仅保留包内可复跑产物，临时工作区汇总不随包、不作为包内证据。
- 单案例全链 6–9 秒（含决定性复跑），四案例合计 24.7 秒。

## 0.1.1 — 2026-12-14

根据反馈修正，重点是把「说得对」换成「跑得出来」。

### 新增

- `selftest/run_coverage.py` + `selftest/fixtures/coverage_fixtures.json`：12 种图型各一个最小 case，逐个断言选型路由到目标图型且 QC pass，产出 `coverage_matrix.json` 与 `COVERAGE.md`（12/12 covered）。
- `selftest/run_prohibitions.py`：7 条硬禁用各一次最小变异触发 + 诚实规格零误报，产出 `prohibitions_report.json`（7/7 fired）。
- `selftest/run_colour_audit.py`：sRGB→Lab 与 WCAG 相对亮度的参考值核对（11/11）、阈值夹逼边界对，产出 `colour_audit.json`。
- `--value-field/--group-field`：案例声明的字段优先于自动推断，`roles.forced` 写进规格，QC 用同一意图重跑选型。
- 真实案例：UCI Concrete 1030 行 / Iris 150 行 / Wine 178 行，`_real/cases/*` 带原始单位表头。

### 修复

- 热图连续色标 `cmap(0.6)` 崩溃（`cmap` 被字符串覆盖）。
- 横向柱图负值被零基线裁掉。
- 图注自证式要求「n per level」字样，改为核对图注里出现的 n 是否等于规格里的逐组 n。
- p 值按六位小数截断成 0.0，改为六位有效数字。
- 重跑时不清空 `figures/`，旧图会被误当本次产物。

### 实测

- 覆盖 12/12、禁用 7/7、色觉审计全项通过、4 案例 × 3 轮决定性一致。
- 三真实案例 `status=ok`、QC pass（concrete 13 pass / 10 na / 0 fail、iris 18 pass / 5 na / 0 fail、wine 18 pass / 5 na / 0 fail，`checks_failed=[]`）。
- 文件数 45、合计 290.7 KB、单文件最大 37.1 KB。

## 0.1.2 — 2026-12-14

口径修正：把"两套口径并存"和"自评当增益"这两处硬伤拆掉。

### 变更

- **色差判定收敛到 CIEDE2000@10.0**。`theme.py` 新增 `delta_e_2000`（Sharma/Wu/Dalal 2005），`palette_audit` 的判定只看 dE00；CIE76 仅作参考值打印并标"不作判定"。`rules/export_spec.yaml` 的键改为 `min_cvd_delta_e_2000: 10.0`，旧键删除。
- **灰阶夹逼重跑成同一公式同一尺度**：`#878787` dE00 9.82 判 fail、`#888888` dE00 10.189 判 pass，分列阈值 10.0 两侧；增加 10.0 上下的浮点探针证明跨越连续。11 项 Lab/亮度参考值仍 11/11。
- **增益换可数指标**：出包工作区的 `objective_gain.py`（不随包、不可作为包内证据）计算四项分子/分母（要素齐备、数值溯源、代码可复跑、数值一致），基线用同输入重跑。工作区记录为 A 结果：24/24 vs 6/24、22/22 vs 0/64、9/9 vs 6/6、22/22 vs 0/64；可复跑持平，如实写明不构成增益。（0.1.3 已把 A 的溯源/一致分母统一为 23，见下。）
- **列名判定改整词**：`figure_spec._role_of` 与 `measure_priority` 从子串 `in` 改 `_alias_hit` 整词匹配，修掉"带 width 的列被 `id` 子串误判为主键、进而被排除出测量列"的同源缺陷。
- **新增 `reports/`**：`chart-coverage.md`（12 图型逐行 + 7 条禁用原文与触发变异）、`real-cases.md`（三套 UCI 逐列 schema 与来源）。

### 实测

- 12/12 覆盖、7/7 禁用触发、合规图 0 误报；4 案例 × 3 轮哈希一致。
- 三真实案例重跑 `status=ok`，图型 scatter / bar_error / bar_error。
- 文件数 47、合计 308.7 KB。

## 0.1.3 — 2026-12-14

补齐两处实现与证据，不新增文件。

### 变更

- **CIEDE2000 用作者自己的 34 组测试对验证**。`selftest/run_colour_audit.py` 内置 Sharma/Wu/Dalal 2005 Table 1 的 34 对 Lab 值（照抄作者发布的 `ciede2000testdata.txt`），逐对比较；结果 **34/34**，最大绝对偏差 4.95e-5，容差 5e-5（发布值四位小数，半个末位）。三个易错点按数值自动归类：高彩度（G 因子）15 对、0/360 环绕 15 对、蓝区（RT 窗口）6 对。
- **`theme.py` 拆出 `delta_e_2000_lab()`**：Lab 入参的纯函数，供测试对直接调用；`delta_e_2000()` 仍接 hex，内部转 Lab。返回值不再在函数内 round，判定用未舍入值，显示处再取三位。
- **增益分母统一**：出包工作区的 `objective_gain.py`（不随包、不可作为包内证据）按图型固定统计契约，两个条件共用；包内证据以 `gain_report.json` 的逐项 items 为准。

### 实测

- `python selftest/run_colour_audit.py`：34/34、11/11、夹逼 9.82 / 10.189、最坏色对 12.067 vs CIE76 16.477。
- 出包工作区的 `objective_gain.py`（不随包、不可作为包内证据）记录：A 要素 24/24 vs 6/24、溯源 23/23 vs 0/23、一致 23/23 vs 0/23、可复跑 9/9 vs 6/6；包内证据以 `gain_report.json` 的逐项 items 为准。
- 文件数仍 47。

## 0.1.4 — 2026-12-14

证据侧文件去机器路径，并把包大小改成按字节记账。

### 变更

- **`compliance.json` 不再写绝对根路径**：`root` 固定为 `"."`，新增 `total_bytes`（精确字节数），`total_kb` 保留一位小数仅作展示。上一版 `total_kb` 四舍五入到 332.0，与按字节换算的 332.18 差 0.18，属于展示口径而不是实测口径。
- **`gain_report.json` 的 `data` 改相对包根**：`scripts/baseline_compare.py` 新增 `_rel()`，四个案例写 `selftest/cases/case_*.csv`，换机器可直接读。
- **`test_report.json` 不再保留子进程原始 stdout**：自测只记 `code/seconds/checks_failed/stderr_present`，避免把临时目录绝对路径带进证据；原来的 `stdout` 尾部对判定没有贡献。

### 实测

- 打包范围内用户目录绝对路径命中 0（扫描排除 `_t`、`work`、`_tmp`）。
- `python scripts/compliance_check.py`：47 文件、0 P0 / 0 P1，精确总量以本次 `compliance.json#total_bytes` 为准。
- v0.7.1：加入 `GITHUB_URL.txt` 后按包内文本重算 `compliance.json` 的 `files` / `total_bytes` / `total_kb`；旧值 47 文件 / 337,490 B 是加文件前的状态。
- 自测 4 案例 × 3 轮通过，`test_report.json` 无绝对路径。
