# LIMITS

本包能做什么、明确不做什么、以及在什么条件下结论会不可靠。读者读这一页的时间可能比读 README 长，所以写实。

## 能力边界

| 能做 | 不能做 |
| --- | --- |
| 单表静态图件（分类、时间、相关、分布、矩阵）与单图型 `facet_wrap` 分面（按站点/批次等单因子自动分面） | 整页混合图型拼版（Figure 1a–1f 中不同图型混排的期刊整版排版） |
| 均值/中位数 + SEM/IQR 的误差线；task 显式要求 SD 时为 mean ± SD | 置信带、核密度脊线、混合模型区间带 |
| 与单一对照的 BH 校正两两检验、字母标注 | 双因素交互作用的方差分析与事后对比 |
| 中文列名、GBK/UTF-8、xlsx、宽长表 | DICOM、FITS、HDF5、NetCDF 等专用科学格式 |
| 300 dpi 位图 + 矢量双份导出 | 期刊投稿系统的在线校验（尺寸/字体合规的最终裁定在期刊侧） |

## 已知限制

1. **角色分配是启发式的**。x 取"基数 2–8、最均衡"的名义列，y 取同义词命中最多、相对离散最大的数值列；列名毫无语义（`c1,c2,c3`）时按类型、基数与离散度回退，并把每个字段的角色、类型、依据写入 `figure_spec.json#structure.role_inference`。存在多个同类型候选时仍可能不是用户心里的那一个；补救：在 case JSON 显式写 `x_field`/`y_field`/`value_field`/`group_field`。
2. **显著性只做对照比较**。控制组默认取自然排序第一档，可用 `--part-of-whole` 之外的配置改为 `name:<level>`。字母标注是"与对照是否不同"的简写，不是完整 compact letter display，因此三个显著组会各得一个字母，不能读成"彼此都不同"。
3. **自动对数轴是粗规则**。跨度 ≥1000 倍才触发，且只在全为正时。生物学里跨 3 个数量级的量常用对数轴，但也常故意用线性轴展示绝对差，所以规格里保留 `log_reason`，`qc` 会要求线性轴在极端跨度下给出说明。
4. **矩阵图的聚合固定为均值**。`heatmap` / `heatmap_time` 的单元格、`figure_spec.summary`、`figure_mapping.json` 与独立核验重算都按均值，不是中位数，也不做加权。缺测格灰底并在图注计数，但不会被插补。
5. **字体回退依赖本机**。`export_spec.yaml` 的候选链全部缺失时中文会缺字，`qc#fonts` 会 fail。容器里请预装 Source Han Sans SC 或 Noto Sans SC。
6. **时间轴刻度交给 matplotlib 的 AutoDateLocator**，刻度数量上限 4。极密或极疏的时间点可能需要手工改 `export` 与刻度参数后重跑。
7. **确定性验证只覆盖 PNG**。PDF 内含创建时间戳，跨进程字节不一定相同；要逐字节比对请用 PNG 或 SVG。
8. **`compliance_check` 的二进制判定看前 4 KB** 是否含 NUL 字节。极小概率把含 NUL 的纯文本误判为二进制。
9. **显式轴与分组并存时的编码边界**。显式 x/y 或 task x/y 一旦给出即为绑定字段，`chart.group` 只作为颜色/系列，不再改写 x；数据只有两列数值且未声明 y 时会按数值/列序自动补出 x/y，若字段缺失、y 非数值或 x 与 y 相同则返回结构化 `axis_field_invalid` 失败。`task.md` 自动发现只认 case 同目录、case 所在 `input` 根目录与默认输入根下的文件；文件为空或不可读时继续但写入 warning，需显式提供非空 task 才能生效。
10. **自动数据发现是启发式的**。`case.json` 未声明数据路径时，递归扫描 case 目录的 `.csv/.tsv/.txt/.xlsx`，跳过 `task.md`、字典、契约、报告类文件，优先 `data/measure/observation/raw` 命名并取数值列数与行数最多的表；目录里存在多张同等级数据表时可能选错主表，建议在 case 中显式声明 `dataset`/`data_path`/`inputs` 或用 `--data` 指定。字段别名覆盖 `x/y/group/facet/value` 及其常见同义键，但不解析任意自由文本字段描述。
11. **测试钩子只在显式环境变量下生效**：`FIGURE_FONT_DISABLE_CJK=1`（禁用 CJK 字体链）、`FIGURE_EXPORT_FAIL_FORMAT=svg|pdf|png`（受控导出失败）、`FIGURE_TEST_TRACE_MISMATCH=1`（触发阻断降级）；正常调用不设置这些变量。

## 性能

- 本包不主张性能优化或耗时下降，性能收益未证明；未完成可复核的同输入前后耗时下降对比。同输入脚本对照中本包因生成三格式并自查而单次更慢，原始墙钟记录见 `gain_report.json#efficiency` 与 `RUBRIC.md`，不构成优化证据。
- 单案例全链（规格 + 渲染 + 核对 + 契约）本机约 6–8 秒，其中 `--determinism` 占一半；该值为原状记录，不作优化证据。
- 行数在 10 万以内无需特别处理；超过 100 万行时 `group_summary` 的 pandas 分组会成为瓶颈，建议先聚合再入包。
- 单图 300 dpi PNG 约 60–150 KB，PDF 约 25–40 KB。

## 不适用的场景与建议替代

- 要出整页混合图型拼版（例如 1a 柱图 + 1b 折线 + 1c 热图同页）：先用本包逐面板出图，再用排版工具拼版；本包已支持同一图型按一个因子自动 `facet_wrap`（如按站点分面折线，`panel.mode=facet_wrap`），但不做跨图型的整页拼版。
- 要做交互探索：用 notebook 或 BI 工具，本包不做交互。
- 要画示意图/流程图：用矢量绘图或图像生成，数据编码工具画不出示意结构。

## 数据规模与形态的实测覆盖

`selftest/cases` 里的四份夹具覆盖：单因素三水平八重复（normal）、中文表头 + 日期 + 11 组 + 千分位 + 缺测 + 空列（edge）、GB18030 转码 + 单观测组 + 负值（fault）、4 条时间序列 × 5 个时间点（multiline）。夹具本身以 UTF-8 提交，fault 案例在自测时转成 GB18030 再读，用来证明编码回退链真的生效。未覆盖：超过 8 个数值列、嵌套 JSON 字段、多层表头、合并单元格。遇到这些先转成首行表头的平面表再用。

图型覆盖与数据形态是两件事：`selftest/fixtures/coverage_fixtures.json` 里的 12 份图型夹具加 3 份回归夹具（无语义列名 `c1/c2/c3`、带小时 ISO 日期时间、字面 `time/site/value` 10 站点 `heatmap_time`）证明图型分支、键映射与 QC 分支都被执行过（`coverage_matrix.json` 的 12/12 + 15/15 夹具），但它们刻意做得很小，不构成对大数据量、极端分布、多层索引的覆盖。真实案例只有三个（UCI Concrete / Iris / Wine），规模 150–1030 行，所以「在真实科研数据上的稳健性」目前只有三点证据，不能外推。