# 创新点

三条，每条写清楚"基础 Agent 怎么做 / 本包怎么做 / 证据在哪"。没有证据的条目不放进来。

## 1. 图型选择从提示词变成可审计的决策表

**基础 Agent 的做法。** 在提示词里写"根据数据选择合适的图表"，然后由模型当场生成一段绘图代码。同一份数据问两次可能得到柱状图和饼图两种结果，事后无法解释为什么。类别到 12 个时会硬画，标签叠在一起；时间序列会被画成并列柱。

**本包的做法。** 先把数据压成 13 个结构描述量（`n_nominal`、`cardinality`、`cell_count`、`has_time`、`has_replicates`、`y_span_ratio`……），再按 `rules/chart_selection.yaml` 的优先级逐条匹配，第一条全部子句成立的规则胜出。规格里留下 `chart.trace`，记录每个尝试过的规则、每个子句的期望值与实际值。另有四条硬禁用，即使规则表被改坏也会在 qc 阶段拦下。

**证据位置。** `rules/chart_selection.yaml`（13 条规则 + `prohibitions`）、`scripts/figure_spec.py:select_chart`、`figure_spec.json#chart.trace`、`scripts/qc.py` 的 `chart_rule` 与 `prohibitions` 两项检查。实测：`selftest/cases/case_edge.csv`（11 组 × 4 个时间点）没有落进 `line`，规格里的 `rule` 是 `heatmap_time_many_levels`，理由一栏写明"11 条叠加折线不可读，改成水平组 × 时间列的颜色矩阵"。

## 2. 图上每个元素都能回算：核对是产物，不是承诺

**基础 Agent 的做法。** 出图后自己"看一眼"，说"看起来没问题"。误差线被写成 `yerr=sem` 但语义不清，轴被截断也看不出来，PDF 里文字被转成轮廓（不可检索）也发现不了。要复核只能重问一遍，得到的又是另一张图。

**本包的做法。** `qc.py` 的 23 项检查直接从原始表重算并比对：柱高对 `mean`/`median` 逐柱回算（容差 1e-6 相对误差）、轴范围是否包含极值、误差线是否 `lower ≤ centre ≤ upper`、显著性 p 值与字母用同一检验与 BH 校正重跑一遍、色标两端是否等于数据极值、PDF 字节里是否残留 `/Type3`、两次独立渲染的 PNG 哈希是否相同。每项写 expected / actual / evidence / severity，fail 即退出码非零。

**证据位置。** `scripts/qc.py`（23 个 `_check` 调用）、`out_*/work/qc.json`、`scripts/render_figure.py:_render_bar` 用 `spec.summary` 而非重新 groupby（渲染器无权重算，才能被核对）、`selftest/run_selftest.py` 报告中的 `png_sha256` 三轮一致（报告默认写到包外临时目录）。

## 3. 色彩可用性从"挑个好看的配色"变成可计算的阈值

**基础 Agent 的做法。** 从 seaborn 默认调色板取一组颜色。红绿相邻、灰度打印后同亮度、色盲读者分不开——这三件事在屏幕上都不明显，在纸上和色觉障碍读者眼里是致命的。

**本包的做法。** 色板固定为 Okabe-Ito 前六色（设计上对三类色觉障碍友好），并**在渲染后重新审计**实际用到的颜色：转线性 sRGB 算相对亮度，要求任意两系列亮度差 ≥0.08（灰度可辨）；用 Machado 2009 严重度 1.0 矩阵模拟红色盲、绿色盲、蓝色盲，在 CIE Lab 里算 ΔE76，要求最小色差 ≥8。超过 6 个系列时不硬造新色，转"顺序色阶 + 标记形状"或分面。

这里有一个实测出来的硬事实，也是本包放弃"只靠颜色就能灰度安全"的原因：Okabe-Ito 六色的亮度值是 0.152 / 0.416 / 0.257 / 0.222 / 0.293 / 0.405，任取四色，最小亮度差只有 0.011–0.036，够不到 0.08；能过 0.08 的四色组合必然包含黄色（亮度 0.744），而黄色在白纸上几乎看不见。所以本包的做法是加一条冗余通道：每个系列同时有固定标记形状（圆/方/三角/菱形），`qc` 在灰度判定失败但形状互异时判 pass，并把两个数值都写进 `actual`，读者核对时看得见依据而不是看到一个被悄悄放过的阈值。

**证据位置。** `rules/palette.yaml`、`scripts/theme.py:palette_audit`（含 `CVD_MATRICES` 与 `delta_e`）、`scripts/qc.py` 的 `colour_safety` 检查。实测 `case_multiline` 四系列：最小亮度差 0.0354（低于 0.08）、最小 ΔE 16.477（高于 8）、`shape_distinct: true`，判定通过并写明依据；若把标记改成单一形状，同一张图立即 fail。

## 与已有工具的边界

matplotlib、seaborn、ggplot 是绘图库：给什么画什么，不判断该画什么，也不核对画出来的对不对。SciencePlots 之类只解决样式模板。图形语法工具（Vega-Lite 等）能做编码映射，但不针对投稿规格与逐元素核对。本包不做更漂亮的图，它保证图**可以被查**：选型有轨迹、数值可回算、导出可验证、重跑同结果。这也是它的代价——比一行 `df.plot()` 慢两个数量级，且对无列名的表会选错角色（见 `LIMITS.md`）。