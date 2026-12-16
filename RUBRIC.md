# RUBRIC 覆盖矩阵 — research-figure-render

本表只回答“题面五个维度各自被什么证据覆盖”，不写自评分、不写预计分数。状态只用“覆盖 / 部分 / 未覆盖”。

| 维度 | 分值 | 本包证据 | 状态 |
| --- | ---: | --- | --- |
| 实际效果 | 40 | `result.json` 给出 `status`、图路径、QC 路径；`figures/*.pdf`、`*.svg`、`*.png` 三份产物由同一次运行生成；`work/qc.json` 的 23 项检查逐项记录 expected / actual / source。自测 4 案例与 3 个真实案例均 `verdict=pass`，`checks_failed=[]`；`checks_summary` 以 `pass / na / fail` 三元组呈现（normal 18 pass / 5 na / 0 fail，multiline 17 pass / 6 na / 0 fail，edge 13 pass / 10 na / 0 fail，fault 18 pass / 5 na / 0 fail）。 | 覆盖 |
| 使用增益 | 25 | 同一输入、同一 10 项检查表，裸基线 20.0 分，加载 Skill 88.3 分，绝对增益 68.3 分，相对增益 341.5%；3 个案例分别为 edge 20→85、fault 20→90、normal 20→90。基线是包内 `scripts/baseline_compare.py` 的朴素 Matplotlib 路径，不是外部评审；包内自建检查表折算，不是平台评分。 | 覆盖 |
| 创新增益 | 15 | `out/figure_mapping.json` 把每个系列的 x / y / colour 列、聚合方式、样本数、中心与区间逐行列出，并从原始表重算比对；`out/annotation_sources.json` 把误差线、样本量、显著性字母、分箱、缺失格、轴范围逐条指回 `figure_spec` 路径并重算；色觉用 CIEDE2000 判定，34 对 Sharma 测试全过。 | 覆盖 |
| 可靠体验 | 10 | 23 项 QC 覆盖源哈希、选型重算、硬禁用、轴覆盖、零基线、对数理由、轴标签与单位、系列数、图例、柱值回算、误差线、显著性复算、色彩安全、字体、导出分辨率、矢量文本（PDF 与 SVG 都查）、行去向、类别可读性、样本量、图注、面板标签、决定性、色标范围；失败时 `result.status=partial` 并写 `anomaly`，不静默通过。 | 覆盖 |
| 生态贡献 | 10 | `SKILL.md` 给出输入契约、12 图型判据、7 条硬禁用、输出清单与自测命令；`RUBRIC.md` 为逐行矩阵；`reports/chart-coverage.md` 与 `reports/real-cases.md` 记录图型覆盖和真实案例；`examples/` 可直接复跑。 | 覆盖 |
| GitHub 公开链接（另加） | +5 | `GITHUB_URL.txt` 已按两行格式写入仓库地址与 `SKILL.md`；仓库未推送、未建仓、未验证可访问。 | 未覆盖 |

## 增益口径

`scripts/baseline_compare.py` 对同一份 CSV 跑两条路径：裸基线只做最小可读图，Skill 路径走完整选型、审计与导出。两条路径用同一张 10 项检查表打分，每项 10 分，满分 100。

| 案例 | 裸基线 | 加载 Skill | 差值 |
| --- | ---: | ---: | ---: |
| edge | 20 | 85 | +65 |
| fault | 20 | 90 | +70 |
| normal | 20 | 90 | +70 |
| 均值 | 20.0 | 88.3 | +68.3 |

脚本同时记录三项非分数指标：标注正确率 0.00 → 1.00（按 `axis_labels / bar_values / error_bar / significance / n_reported / caption` 六项的 QC 通过率），输出完整度 0.333 → 1.000（png+pdf+svg），人工步骤 12 → 9，耗时 1.04 → 80.93 s。这些是包内自建检查表与同一台机器的折算，不是平台评分，也不预测平台分数。

复跑命令（输出写到包外临时目录；`%TEMP%` 为 Windows 写法，POSIX 用 `"${TMPDIR:-/tmp}"`）：

```bash
python scripts/baseline_compare.py --cases selftest/cases --out "%TEMP%/a-gain/gain_report.json" --workdir "%TEMP%/a-gain/work"
```

`na` 的触发条件是“该检查对此图型/此运行不适用”，例如无误差线时不评估误差线定义、无显著性标注时不评估字母复算、单系列图不评估图例、未开启决定性复跑时不评估哈希一致；`na` 不计入通过率分母，也不等同于失败。`result.json#checks` 同时给出 `checks_total`、`checks_passed`、`checks_na`、`checks_failed`、`checks_summary`，文档表格统一采用三元组。

## 可核验产物

运行 `python scripts/run_case.py --case <case.json> --outdir <dir>` 后，除图与 `result.json` 外还会生成：

| 文件 | 内容 | 核验方式 |
| --- | --- | --- |
| `out/figure_mapping.json` | 数据到图形的逐系列映射：列角色、聚合方式、n、中心/区间、重算值、是否一致 | `verification.all_match=true`；任一 mismatch 会使 `result.status=partial` |
| `out/annotation_sources.json` | 图内标注的逐条来源：误差线、n、显著性、分箱、缺失格、轴范围 | `verification.all_match=true`；每条含 `source` 与 `recomputed` |
| `reports/traceability-sample.json` | 上述两份文件在 iris 真实案例上的完整样例 | 可直接对照 `figure_spec.json` 与 `data.csv` 复算 |

## 边界

- 裸基线使用系统默认字体，中文列名会出现缺字形警告；这是基线自身的问题，不作为 Skill 增益。
- `reports/traceability-sample.json` 是运行产物样例，不是手写摘要；`source.file` 只写 basename，不含绝对路径。
- GitHub 5 分按 0 处理，未在 `RUBRIC.md` 或 `SUBMISSION.md` 中写成已获得。