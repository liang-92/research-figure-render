# 12 种图型 × 12 个 case，7 条硬禁用 × 7 次触发

两张清单在这里合成可核对的一张表：图型名对到选型条件（`rules/chart_selection.yaml`）、对到走过它的 case、对到该 case 的 PNG 哈希前 12 位。数字来自 `selftest/coverage_matrix.json` 与 `selftest/prohibitions_report.json`，重跑命令在文末。

## 一、图型覆盖

12 种图型全部有 case 走过，无缺失、无失败（`charts_covered = 12/12`，`missing = []`，`failing = []`）。每个 case 都是一份独立的 JSON 夹具，运行期物化到临时目录，所以 12 个 case 只占 1 个文件（`selftest/fixtures/coverage_fixtures.json`）。

| # | 图型 | 选型条件（原文） | 覆盖 case | 夹具内容 | 路由 | QC（23 项） | PNG sha256 前 12 位 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | bar | `n_nominal == 1` 且 `cardinality <= 8` | `#cov_bar` | 1 个无序因子，4 水平，无重复 | bar | 17 pass / 6 na / 0 fail | 298f4f9ed8aa |
| 2 | bar_error | `n_nominal == 1` 且 `has_replicates` 且 `cardinality <= 8` | `#cov_bar_error` | 1 因子，每水平 8 次重复 | bar_error | 18 pass / 5 na / 0 fail | 500dfdf05b87 |
| 3 | hbar | `n_nominal == 1` 且水平数 > 8 | `#cov_hbar` | 9 水平，含一个负值 | hbar | 14 pass / 9 na / 0 fail | 49f6a671ccb2 |
| 4 | grouped_bar | `n_nominal >= 2` 且 `cell_count <= 23` | `#cov_grouped` | 2 因子，6 个格子 | grouped_bar | 19 pass / 4 na / 0 fail | 38d96aabafef |
| 5 | heatmap | `n_nominal >= 2` 且 `cell_count >= 24` | `#cov_heatmap` | 2 因子，24 个格子 | heatmap | 15 pass / 8 na / 0 fail | 22e9887dccb5 |
| 6 | heatmap_time | `has_time` 且 `cardinality >= 7` 且 `n_time_levels >= 3` | `#cov_heatmap_time` | 7 处理 × 10 时点 | heatmap_time | 13 pass / 10 na / 0 fail | 28f24742e9d4 |
| 7 | line | `has_time`，单测量 | `#cov_line` | 1 条时间序列，无分组 | line | 15 pass / 8 na / 0 fail | 9bc4ec90ccd5 |
| 8 | multiline | `has_time` 且 `n_nominal >= 1` 且 `cardinality <= 6` | `#cov_multiline` | 3 组 × 5 时点 | multiline | 17 pass / 6 na / 0 fail | 51bf5c3a3828 |
| 9 | scatter | `n_numeric == 2` | `#cov_scatter` | 两个连续量 | scatter | 13 pass / 10 na / 0 fail | 34842b05e359 |
| 10 | scatter_colour | `n_numeric >= 3` 且 `n_rows >= 8` | `#cov_scatter_colour` | 两个连续量 + 第三个连续量作颜色 | scatter_colour | 13 pass / 10 na / 0 fail | f91cab1ca068 |
| 11 | violin | `n_numeric >= 1` 且 `n_rows >= 20`，单组 | `#cov_violin` | 单测量 56 行，无分组 | violin | 15 pass / 8 na / 0 fail | 36c822d0e6a7 |
| 12 | histogram | `n_numeric >= 1`，单测量兜底 | `#cov_histogram` | 单测量，Freedman–Diaconis 分箱 | histogram | 13 pass / 10 na / 0 fail | daca2f0acf26 |

12 行全部 `routed = true`（选型选中的就是预期图型）且 `checks_failed = []`；`na` 是该图型不适用该项检查（无误差线、无显著性字母、单系列无图例等），不计入通过率分母。完整行（含全部 sha256、`size_mm`、`status`）在 `selftest/coverage_matrix.json#rows`。

覆盖过程中真跑出来的缺陷（都在 `defect_log.md` 或 `CHANGELOG.md#0.1.1` 有记录，不是"补 case 时顺手写的"）：

1. 热图向 `cmap` 传了 `0.6` 当颜色，matplotlib 抛 `ValueError`；改为向 colormap 取色（CHANGELOG 0.1.1）。
2. `hbar` 负值被零基线裁掉，改为零基线包含负值时左移（CHANGELOG 0.1.1）。
3. 图注要求"n per level"字样属于自证式检查，改为核对图注里的 n 是否等于规格逐组 n（D09）。
4. 热图缺测格渲染成白色、与低值同色，改为 `set_bad` 灰底并在图注计数（D12）。
5. 8 色色板最小亮度差 0.011，黄与浅蓝在白纸上分不开，分类色板上限收到 6 并承认形状为冗余通道（D10）。

## 二、7 条硬禁用

判定在 `scripts/qc.py`，规则原文在 `rules/chart_selection.yaml#prohibitions`。每条都用"把一张合规图改成违规图"的方式触发一次：改完必须判 fail，且不许误伤合规图（`false_positive_on_honest_spec = []`）。

| # | id | 规则原文 | 为什么禁 | 触发变异 | 实测 |
| --- | --- | --- | --- | --- | --- |
| 1 | no_pie_for_unordered | `chart == 'pie' and not part_of_whole` | 无序类别的扇形靠角度比较，人眼读不准 | 把折线图改成无序水平饼图 | 触发，fail |
| 2 | no_parallel_bars_for_time | `chart in ('bar','bar_error','grouped_bar','hbar') and has_time` | 平行柱打断时间连续性，趋势读不出来 | 把时间序列画成平行柱 | 触发，fail |
| 3 | no_single_axis_multivariable | `n_numeric >= 3 and chart in ('bar','bar_error','line','histogram')` | 三个量共用一个 y 轴，等于伪造共同量纲 | 三个测量列画在同一 y 轴 | 触发，fail |
| 4 | no_truncated_bar_baseline | `chart in ('bar','bar_error','grouped_bar','hbar') and y_min > 0` | 柱长被截断后不再编码大小，比值被放大 | 柱状图基线抬到 0 以上 | 触发，fail |
| 5 | no_dual_axis_unexplained | `spec.axes.secondary present and annotations.dual_axis_note empty` | 双 y 轴能让任意两条曲线看起来相关；没有说明就是误导 | 加第二 y 轴且不写理由 | 触发，fail |
| 6 | no_rainbow_for_continuous | `encoding.color.type == 'continuous' and cmap in ('jet','rainbow','hsv','gist_rainbow','nipy_spectral')` | 彩虹色阶不保知觉均匀，等距数据得到不等距视觉差，亮度非单调 | 连续字段用 jet 上色 | 触发，fail |
| 7 | no_truncated_axis_unannotated | `chart in ('line','multiline','scatter','scatter_colour') and y_lower > data_min + 0.05*span and annotations.axis_cut_note empty` | 值轴从最低观测之上开始会放大差异；要么不截，要么写明截了 | 折线图 y 轴从数据最小值之上起，且不标注 | 触发，fail |

第 5、6、7 条是上一轮质疑"是否真补上"的三条：截断 y 轴不标注、双 y 轴无说明、连续量用彩虹色阶。三条现在都在规则文件里，都有触发变异，都判 fail。

## 三、复跑

```bash
cd research-figure-render
python selftest/run_coverage.py       # 12 个 case，输出 coverage_matrix.json
python selftest/run_prohibitions.py   # 7 次触发 + 合规图误报检查
python selftest/run_selftest.py       # 4 个真实/边界 case × 3 轮，另查两个报告 ok
```

`run_selftest.py` 的 verdict 要求 `coverage` 与 `prohibitions` 两份报告同时 ok，所以"12/12 覆盖、7/7 触发"不是另开的旁证，而是自测通过的必要条件。