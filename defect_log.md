# defect_log

自查发现并修复的缺陷。编号、级别、现象、证据、修复、复测逐项记录。P0 = 阻断或毁图，P1 = 影响结论或可信度，P2 = 体验。交付前 P0/P1 必须清零。

| 编号 | 级别 | 现象 | 证据 | 修复 | 复测 |
| --- | --- | --- | --- | --- | --- |
| D01 | P0 | 规格阶段崩溃：`KeyError: 'vector'` | `figure_spec.py` 读 `export_spec["vector"]`，实际 yaml 把 `vector/raster` 嵌在 `formats:` 下 | 改为 `export_spec["formats"]["vector"]`，`raster_dpi_min` 同步改路径 | 三案例 spec 阶段退出码 0 |
| D02 | P0 | 误差线从 0 拉到约 2×均值，柱顶被一条黑线贯穿 | 首版 `_dispersion` 返回 `(centre, sem, sem)`，被当成上下界直接画 | 返回真实边界：正态分支 `centre±sem`，非正态分支 `q1/q3` | normal 案例目视正常；`error_bar` 检查 `lower ≤ upper` 通过 |
| D03 | P0 | 中文全变成方框，stderr 刷 `Glyph missing from font(s) Arial` | `font.family` 设为字符串 `"sans-serif"`，逐字形回退不生效 | 设为字体列表 `["Arial","Microsoft YaHei","DejaVu Sans"]`，并在 `cjk` 候选里补 `Noto Sans SC` | edge / fault 案例零 glyph 警告 |
| D04 | P0 | 边界案例 `UnboundLocalError: axes` | 热图的坐标轴赋值块被插到 `axes = _axes_spec(...)` 之前 | 把该块移到 `axes` 构造之后、`legend` 之前 | edge 案例 spec + render 通过 |
| D05 | P1 | n=1 的组被标成 `a`（读作"与对照无差异"），实际根本没做检验 | `significance()` 对跳过的比较把 `p_adj` 置 1.0，字母循环照常分配 | 跳过项标 `untested: True`，字母循环跳过；图例文字加"无字母 = 未检验" | fault 案例 B 组无字母，anomalies 记 `groups_not_tested` |
| D06 | P1 | 11 组 × 44 个日期被画成 4×3 分面，每格 44 个重叠刻度，日期糊成一团 | 首版选型把 11 组当分组叠加，分面后仍不可读 | 新增规则 `heatmap_time_many_levels`（时间 × 组矩阵），并把夹具改成 4 个公共时间点 | edge 案例选型为 `heatmap_time`，刻度清晰 |
| D07 | P1 | 对照报告里本包在折线图上被误判未通过"零基线"和"显著性"两项，结果偏低 | `audit_skill` 对非柱图也强制判零基线与显著性 | 引入 `None`（不适用）语义，只在适用项上计算 | multiline 案例 80 → 100 |
| D08 | P1 | 对照脚本在 GBK 夹具上抛 `UnicodeDecodeError`，整份 gain_report 没生成 | `naive_render` 直接 `pd.read_csv`，无编码回退 | 捕获后如实记为基线 `ok: false`（这正是基线真实表现），不再中断报告 | fault 案例基线记为未通过，报告完整 |
| D09 | P2 | 图注检查误 fail：文案写 "n per level is given in the source table"，检查关键字却是 "n per group" | `qc.py#caption` 的 `needs` 与 `_caption()` 不一致 | 统一为 "n per level"，并把热图的缺测说明纳入检查 | 四案例 `caption` 全 pass |
| D10 | P1 | 8 色色板判 fail：最小亮度差 0.011，黄色与浅蓝在白纸上无法区分 | `palette_audit` 对 8 色实测 `grayscale_ok: false` | 分类上限 6；`colour_safety` 承认标记形状为冗余通道并同时报告两个数值 | multiline 四系列：CIEDE2000 dE00 12.067（判定通过，≥10.0）、CIE76 16.477（参考值，不判定）、亮度差 0.0354（低于 0.08，靠 `shape_distinct: true` 兜底），判定通过与依据同时可见 |
| D11 | P2 | 时间轴出现 `Feb / 15 / Mar / 2026-Mar` 混排 | matplotlib `ConciseDateFormatter` 在跨月短序列上自动换层级 | 固定 `DateFormatter("%m-%d")`，跨年才用 `%Y-%m`，并隐藏 offset text | 四案例时间轴均单行 |
| D12 | P2 | 热图缺测格渲染成白色，与低值几乎同色 | 首版未设 `cmap.set_bad` | `set_bad("#D9D9D9")`，图内加 "grey = no observation"，图注写缺测格数 | edge 案例 9/44 格灰底并计入 anomalies |
| D13 | P1 | 带 `task.md` 跑正规案例时 `status=partial`，`qc export_resolution` 报 200 dpi | `_flags_from_task` 对 `slide` 做子串匹配，任务文本里的 `Office/slide/diagram` 误触发 `slide` profile（200 dpi） | 只认显式 `profile:` 或“单栏/双栏/通栏”；`Office/slide/diagram` 不再改 profile | 三个公开数据集案例带 task：300 dpi、`status=ok`；selftest `task_profile=true` |
| D14 | P1 | `result.json` 缺 `sources`、`change_records`，结果契约字段不全 | 旧结果只有 `case_id/status/uncertainty`，没有输入 hash 和清洗记录 | 新增 `sources`（data/case/task 的路径、字节、SHA256）与 `change_records`（读取行数、丢空列、缺失格）；失败路径同样保留 | `contract_guard.py` 默认 8 字段全 ok；iris 实跑 8/8 通过 |
| D15 | P0 | v0.8.4 输入校验一刀切：2 行、单列数值、重复 index 的合法表直接 `failed` | `_validate_input` 写死 `rows < 3 or cols < 2`、重复 index/idx 判 `case_input_invalid`；此前曾出现 P0 回退 | 只拦截空表/空白/纯文本/无数值列；合法小表、单列分布、汇总表继续出图 | 自测 3 负例 failed、3 正例均 `status=ok` 并出图 |
| D16 | P1 | v0.8.0 起 `traceability_mismatch` 把 `status` 强制降 `partial`，QC 通过的正常图件也被降级 | `run_case.py` 写 `ok if qc.verdict == "pass" and trace_ok else "partial"` | 主状态只看 QC；mismatch 保留 anomaly + uncertainty；`traceability` 证据字段不删 | 示例/自测/真实案例均 `status=ok`，mapping/annotation all_match=true |

## 复测口径

- 每条缺陷修完后跑同一组命令：`selftest/run_selftest.py --runs 3`、`baseline_compare.py`、`compliance_check.py`。
- 只有"命令输出 + 报告文件"同时成立才算闭环，目视"看起来好了"不算。
- 当前状态：P0 4 条全部清零，P1 6 条全部清零，P2 3 条中两条（D11 时间轴、D12 缺测灰底）已修，D09 已修；v0.8.6 追加 D15（P0 输入校验回退）与 D16（P1 溯源差异误降级）并已清零。唯一未做的是图例位置在数据密集时的自动避让，列为已知体验问题，写进 `LIMITS.md`。
| D17 | P0 | v0.8.9 溯源 mismatch 只记 anomaly 仍可能 `status=ok`；角色推断无逐字段依据；不支持请求/显式缺列可能静默出图 | `run_case.py` 状态与校验；`figure_spec.py` 角色依据；`verify_figure.py` 独立重算 | mismatch 阻断降级并写 limits/failures；失败出口结构化非空；新增 role_inference 与单点/类别篡改拒绝负例 | 回归样例：10 项×3 + 新边界×3；strict contract 零违规；篡改负例 strict verify 非零 |
| D18 | P1 | 带重复观测的两因素分组柱（`grouped_bar`）不画误差棒：`summary` 已算出每格 `centre/lower/upper` 与 `dispersion=sem`，渲染器也已有 `yerr` 分支，但规格阶段只在 `bar_error/hbar/line/multiline/violin` 生成 `annotations.error_bar`，导致 `error_bar=null`、QC 记 `na`、图注无定义；task 显式要求 SD 时也无入口 | 自造 3 剂量×2 菌株×3 重复数据在上一版本上 `error_bar=None`、QC `error_bar=na` | `figure_spec.py` 对带重复的 `grouped_bar` 生成 `annotations.error_bar`；支持从 task 显式解析 SD/SEM/IQR 并传入 `_dispersion`；`run_case.py`/`qc.py`/`verify_figure.py` 兼容 `sd` 的均值中心与上下界重算；`run_selftest.py#check_error_bar_suite` 固化回归 | 当前版本：默认 SEM 与显式 SD 两案例各 6 格须线逐项等于独立重算的 mean±SEM / mean±SD，QC 20 pass/3 na/0 fail，verification pass；无重复组仍 `error_bar=null`；4 案例×3 轮、9 类边界×3、coverage 15/15 与合规全过 |

## v0.9.5 返修记录

- 修复 `_pick_data` 仅识别少量键与列表型 `inputs/files` 的问题：支持 `dataset/dataset_path/csv/data_file/source/table_path`、对象/字典形 `inputs/files`、相对路径按 case 目录解析、缺失时递归扫描并排除非数据文件。
- 修复 `--outdir` 必填及零参数不可运行的问题：默认 `/app/output`，`--case/--task` 自动读取 `/input` 与 `/input/input` 结构，显式参数保持优先。
- 修复字段映射只认少数顶层键的问题：`x/y/group/facet/value` 别名与 `chart/encoding/fields` 映射归一，`task.md` 显式列名优先，新增 `--facet-field` 传递。
- 新增 `check_input_discovery` 回归；未改图表算法、误差线规则、图型选择、QC 阈值与独立核验逻辑。

## v0.9.6 返修记录

- 修复两列数值显式 x/y 或 encoding x/y 在散点绑定阶段因无默认值的 `next(...)` 抛出 `StopIteration` 的问题：改为从解析字段直接绑定并返回结构化 `axis_field_invalid` 失败；缺字段、y 非数值或 x=y 不再产生未捕获异常。
- 修复最终 `encoding.x/y` 未从 `resolved_fields` 派生导致静默 x=y 与 `unused_columns` 错位的问题：按 task > case/encoding/字段别名 > case.chart > 自动推断冻结字段，显式 x 不被 `chart.group` 覆盖；独立核验新增 `declared_field_consistency` 硬门禁。
- 修复显式 `--case` 省略 `--task` 时未自动读取同目录 `task.md` 的问题：按显式参数、同目录、case 所在 input 根与默认根顺序发现；空或不可读 task 留 warning 并继续。
- 自测缓存字体族/字体配置、复用同进程确定性渲染并以受控并发运行案例和边界套件；新增 `check_round9_regressions` 8 项，既有断言与覆盖不删减。
- 保持 50 个文件；旧 zip 只读未改。
