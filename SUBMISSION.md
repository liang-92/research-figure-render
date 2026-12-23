# 交付说明

版本：v0.9.6（对应代码版本 0.1.21，2026-12-22）；50 个文件。

## 一、任务定位

科研配图的难点不是“画得好看”，是“画得可核验”。读者会问：柱高是均值还是中位数、误差线是 SEM 还是 SD、轴为什么从 0 开始、星号是什么检验、换个机器重跑是否还是这张图。通用 Agent 的答案通常留在对话里，没有留在文件中。

目标要求把整条链做成技能包，并在固定案例上真实出图，判据是“图上每个视觉元素与源数据一一对应”和“过程能按记录重跑”。这样结果可以被机器检查，而不依赖主观印象。

## 二、实现与证据

**状态与阻断边界（v0.9.6）。** 无法生成图件（输入缺失/不可解析、空表、纯文本、无数值列、明确要求的示意图/流程图/插画、显式请求但表中缺失的字段）为 `status=failed` 且 `failures` 非空；已出图但 QC fail、`figure_mapping.json` 或 `annotation_sources.json` 重算 mismatch、缺 CJK 字体回退或导出不完整一律降级 `partial` 并写 `limits/failures`，不静默 `ok`。合法小表、单列分布与汇总表继续出图，由 QC 判定。

**规则外置。** 图型选择在 `rules/chart_selection.yaml`：13 条带优先级的规则、7 条硬禁用（无序分类不饼图、时间序列不并列柱、多变量不塞单轴、柱图不截断基线、截断 y 轴不标注、双 y 轴无说明、连续量彩虹色阶）。字号、栏宽、dpi、正态性阈值、显著性校正都在 yaml 中。

**规格是契约。** `figure_spec.json` 同时保存结果和理由：规则 id、每条子句的实际值、轴范围算法、误差线定义、检验方法、字母分配。渲染器只读规格，不重算。

**核对是产物。** `qc.json` 有 23 项检查，每项带 expected / actual / evidence。矢量文本一项以 PDF 为阻断面：PDF 不得有 `/Type3`、必须有嵌入字体；SVG 的 `<text>` 与 `font-family` 扫描只作为非阻断诊断写入 `warnings` / `audit`，不改变 QC verdict 与顶层 `status`。色差判定只有 CIEDE2000 dE00 ≥ 10.0 一个口径，CIE76 仅打印参考；`#878787` dE00 9.82 判 fail、`#888888` dE00 10.189 判 pass。实现按 Sharma/Wu/Dalal 2005 公式，自证 34/34 测试对，最大偏差 4.95e-5。

**溯源证据保留。** `out/figure_mapping.json` 逐系列记录 x / y / colour 列、聚合方式、样本数、中心与区间，并从原始表重算比对；`out/annotation_sources.json` 逐条记录误差线、样本量、显著性字母、分箱、缺失格、轴范围的来源路径与重算值。任一 mismatch 写 `traceability_mismatch` 结构化失败并将主状态降级为 `partial`；`heatmap`/`heatmap_time` 以轴绑定的行、列字段重算逐格均值，不再出现空 series 假失败。独立 `verify_figure.py` 从源数据重算序列值、n 与类别集合，篡改单点或类别即拒绝。`reports/traceability-sample.json` 是 iris 案例的完整样例，3 个系列、8 条标注全部 `matches=true`。

**独立图稿核验。** `scripts/verify_figure.py` 只读输出目录中的 `result.json`、`figure_spec.json`、`qc.json`、`figure_mapping.json`、`annotation_sources.json` 与 PDF/SVG/PNG 重新推导 14 项核验（文件齐全、PNG 哈希、PDF 无 `/Type3` 且字体嵌入、SVG 文本诊断非阻断、DPI/像素、QC 对齐、映射表与图内标注表、字体/配色/标签、notes、源数据哈希），写 `out/verification.json` 并在 `result.json#verification` 回填 verdict；正常示例 14/14 pass，`contract_guard` 与 QC 仍独立运行。

配套：`contract_guard.py` 保证 `result.json` 字段齐全；`compliance_check.py` 保证打包不踩线；`baseline_compare.py` 用同一检查表评两条路径，对照产物除 basename 外记录字节、SHA256、像素与 DPI 指纹，临时目录不成为唯一凭据。`examples/example_case.json` 是包内可直接复跑的 case JSON：`data_path` 指向同目录 `example_case.csv`，`output_contract` 覆盖 `result.json` 必备字段，运行后 `guard_report.json` 全部 `ok`。交付质量对照（已有证据/缺失证据/对应文件/result.json 字段）见 `RUBRIC.md`。

## 三、实测结果

本机 2026-12-21 实测；命令在包内，运行输出写到包外临时目录，包内清单不因自测改变：

| 项目 | 结果 | 证据 |
| --- | --- | --- |
| 自测四案例与边界 | 4 案例 × 3 轮 `status=ok`、PNG 哈希一致；9 类边界 × 3 轮各保留结构化 `result/failures/limits`，包内仍 50 文件 | `python selftest/run_selftest.py --out "%TEMP%/a-selftest/report.json"`（报告在包外） |
| 轴绑定与字段一致性（v0.9.6） | 两列数值在 task 或 encoding 显式 x/y 下生成散点编码；字段别名与 task 覆盖 case 后，最终 `encoding.x/y` 与 `resolved_fields` 一致；显式 x 存在时 `chart.group` 作为颜色/系列而非覆盖 x；`unused_columns` 与编码一致；同目录 `task.md` 在显式 `--case` 且无 `--task` 时自动读取；encoding x=y 篡改由 `declared_field_consistency` 硬拒绝 | `selftest/run_selftest.py#check_round9_regressions` |
| 输入发现与别名（v0.9.5） | `dataset` 键与任意文件名、`inputs` 嵌套对象、递归扫描（跳过 task/字典/契约/报告）、零参数默认入口（`/input` 与 `/input/input` 兼容、默认 `/app/output`、显式参数优先）、`x/y/group` 别名与 `task.md` 优先级全部通过；原 4 案例×3、9 类边界×3、确定性、篡改拒绝、误差线回归无回退 | `selftest/run_selftest.py#check_input_discovery` |
| 分组柱误差棒（v0.9.4） | 带重复的两因素数据默认 `grouped_bar` + mean ± SEM；task 显式要求 SD 时为 mean ± SD；无重复组保持不画；3 个变体 QC 与独立核验均 pass，须线数值与重算一致 | `selftest/run_selftest.py#check_error_bar_suite` |
| 输入校验正/负例 | 空表/空白文件/非数值仍 `failed`；2 行、单列数值、重复 index、单位差异、20 列宽表、长标签均出图、`status=ok` 且独立核验 `pass` | `selftest/run_selftest.py#check_input_validation` |
| 独立图稿核验 | 示例 normal 14/14 pass；SVG 文本变体不降级；PDF `/Type3` 仍阻断；篡改单点值和单类别各被拒绝 | `scripts/verify_figure.py`；`selftest/run_selftest.py#check_vector_text_policy`、`#check_tamper_rejection` |
| 示例 case | `examples/example_case.json` 运行 `status=ok` 并出图；`contract_guard.py` rc=0（8 字段全过） | `examples/README.md`、`examples/example_case.json#output_contract` |
| 真实案例 | concrete / iris / wine 均 `status=ok`；QC 13 pass / 10 na / 0 fail、18 pass / 5 na / 0 fail、18 pass / 5 na / 0 fail | `reports/real-cases.md#运行结果2026-12-15` |
| 逐元素核对 | normal 18 pass / 5 na / 0 fail；multiline 17 pass / 6 na / 0 fail；edge 13 pass / 10 na / 0 fail；fault 18 pass / 5 na / 0 fail | `selftest/run_selftest.py` 输出 |
| 加载 / 不加载对照 | 裸基线 20.0，加载 Skill 88.3，绝对增益 +68.3，相对 +341.5% | `RUBRIC.md#增益口径` |
| 分案例增益 | edge 20→85、fault 20→90、normal 20→90 | 同上 |
| 图型与禁用 | 12 种图型 12/12 有 case 且 0 失败，另含 3 个回归夹具（c1/c2/c3、带小时日期、10 站点 heatmap_time）；7 条硬禁用 7/7 触发、合规图 0 误报 | `reports/chart-coverage.md` |
| 溯源 | iris 3 个系列、8 条标注全部 `matches=true`；自测 4 案例与真实 3 案例 `all_match=true` | `reports/traceability-sample.json` |

诚实标注：`na` 表示该检查对当前图型或当前运行不适用（如无误差线、无显著性字母、单系列无图例、未开启决定性复跑），不计入通过率分母，也不等于失败；计数统一为 pass / na / fail 三元组。裸基线是包内 `scripts/baseline_compare.py` 的朴素 Matplotlib 路径，属于包内脚本化对照；它使用系统默认字体，中文列名会出现缺字形警告，这是基线自身问题，不计入增益。本包单次运行比朴素路径慢，因为要出三种格式并自查；省的是人工返工，不是机器时间。本包不主张耗时下降或性能优化已证明，性能收益未证明。

仓库地址：`GITHUB_URL.txt` 按两行格式记录仓库地址（https://github.com/liang-92/research-figure-render）；版本记录以 `CHANGELOG.md` 为准。