# CHANGELOG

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

- 多面板整版排版。
- 双因素方差分析与交互效应。
- 置信带与核密度图。
- 交叉表/类别的精确检验（目前只有两两比较 + BH）。

### 实测

- 自测：4 案例 × 3 轮，全部通过，PNG 哈希三轮一致。
- 逐元素核对：23 项中 normal 通过 18、multiline 17、edge 13、fault 18，四者 `checks_failed` 均为空。
- 对照：外部四项评分（正确性/完整性/可读性/可核验性）基线 1.75、本包 5.00，均分差 3.25；旧的「达标率 20→100」只作辅助证据。
- 单案例全链 6–9 秒（含决定性复跑），四案例合计 24.7 秒。

## 0.1.1 — 2026-12-14

按评审意见返修，重点是把「说得对」换成「跑得出来」。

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
- 三真实案例 `status=ok`、QC pass（concrete 13/23、iris 18/23、wine 18/23，`checks_failed=[]`）。
- 文件数 45、合计 290.7 KB、单文件最大 37.1 KB。

## 0.1.2 — 2026-12-14

第二轮返修：把"两套口径并存"和"自评当增益"这两处硬伤拆掉。

### 变更

- **色差判定收敛到 CIEDE2000@10.0**。`theme.py` 新增 `delta_e_2000`（Sharma/Wu/Dalal 2005），`palette_audit` 的判定只看 dE00；CIE76 仅作参考值打印并标"不作判定"。`rules/export_spec.yaml` 的键改为 `min_cvd_delta_e_2000: 10.0`，旧键删除。
- **灰阶夹逼重跑成同一公式同一尺度**：`#878787` dE00 9.82 判 fail、`#888888` dE00 10.189 判 pass，分列阈值 10.0 两侧；另加 10.0 上下的浮点探针证明跨越连续。11 项 Lab/亮度参考值仍 11/11。
- **增益换可数指标**：`_delivery/objective_gain.py` 计算四项分子/分母（要素齐备、数值溯源、代码可复跑、数值一致），基线用同输入重跑。A 结果：24/24 vs 6/24、22/22 vs 0/64、9/9 vs 6/6、22/22 vs 0/64；可复跑持平，如实写明不构成增益。（0.1.3 已把 A 的溯源/一致分母统一为 23，见下。）
- **列名判定改整词**：`figure_spec._role_of` 与 `measure_priority` 从子串 `in` 改 `_alias_hit` 整词匹配，修掉"带 width 的列被 `id` 子串误判为主键、进而被排除出测量列"的同源缺陷。
- **新增 `reports/`**：`chart-coverage.md`（12 图型逐行 + 7 条禁用原文与触发变异）、`real-cases.md`（三套 UCI 逐列 schema 与来源）。

### 实测

- 12/12 覆盖、7/7 禁用触发、合规图 0 误报；4 案例 × 3 轮哈希一致。
- 三真实案例重跑 `status=ok`，图型 scatter / bar_error / bar_error。
- 文件数 47、合计 308.7 KB。

## 0.1.3 — 2026-12-14

验收回贴的两处补齐。只改实现与证据，不新增文件。

### 变更

- **CIEDE2000 用作者自己的 34 组测试对验证**。`selftest/run_colour_audit.py` 内置 Sharma/Wu/Dalal 2005 Table 1 的 34 对 Lab 值（照抄作者发布的 `ciede2000testdata.txt`），逐对比较；结果 **34/34**，最大绝对偏差 4.95e-5，容差 5e-5（发布值四位小数，半个末位）。三个易错点按数值自动归类：高彩度（G 因子）15 对、0/360 环绕 15 对、蓝区（RT 窗口）6 对。
- **`theme.py` 拆出 `delta_e_2000_lab()`**：Lab 入参的纯函数，供测试对直接调用；`delta_e_2000()` 仍接 hex，内部转 Lab。返回值不再在函数内 round，判定用未舍入值，显示处再取三位。
- **增益分母统一**：`objective_gain.py#a_expected_stats` 按图型固定统计契约，两个条件共用。A 的溯源与一致从 `22/22 vs 0/64` 改为 **`23/23 vs 0/23`**（iris 11 + wine 11 + concrete 散点总 n 1）。

### 实测

- `python selftest/run_colour_audit.py`：34/34、11/11、夹逼 9.82 / 10.189、最坏色对 12.067 vs CIE76 16.477。
- `python _delivery/objective_gain.py`：A 要素 24/24 vs 6/24、溯源 23/23 vs 0/23、一致 23/23 vs 0/23、可复跑 9/9 vs 6/6。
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