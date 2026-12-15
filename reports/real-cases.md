# 真实案例：题包没有数据，所以按题面点名的数据集自建快照

## 为什么是这三个集

`playground task download` 取回的题包里 `datasets: []`：真实输入只有 `task.md`（13,450 B）与 `challenge.json`，没有任何数据文件。题面点名了三套 UCI 数据集（混凝土抗压强度、鸢尾花、葡萄酒），于是按点名自建快照，逐列记录字段名、单位、类型、空值数与去重数。可视化题的选型规则全靠字段名与单位，**字段名对不上，选型规则就全部落空**，所以这份清单是本包的第一份证据，不是附表。

原始归档留在工作区（不随包，不可作为包内证据）：concrete 走 `.xls` + xlrd，iris 用 `bezdekIris.data`，wine 用 `wine.data`。行数与题面一致：1030 / 150 / 178。

## concrete — 1030 行（UCI Concrete Compressive Strength，id 165，Concrete_Data.xls）

| # | field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `cement` | Cement (kg/m^3) | kg/m^3 | numeric | 0 | 280 |
| 2 | `slag` | Blast Furnace Slag (kg/m^3) | kg/m^3 | numeric | 0 | 187 |
| 3 | `fly_ash` | Fly Ash (kg/m^3) | kg/m^3 | numeric | 0 | 163 |
| 4 | `water` | Water (kg/m^3) | kg/m^3 | numeric | 0 | 205 |
| 5 | `superplasticizer` | Superplasticizer (kg/m^3) | kg/m^3 | numeric | 0 | 155 |
| 6 | `coarse_agg` | Coarse Aggregate (kg/m^3) | kg/m^3 | numeric | 0 | 284 |
| 7 | `fine_agg` | Fine Aggregate (kg/m^3) | kg/m^3 | numeric | 0 | 304 |
| 8 | `age` | Age (day) | day | numeric | 0 | 14 |
| 9 | `strength` | Concrete compressive strength (MPa) | MPa | numeric | 0 | 938 |

该集的结局列 `strength`（MPa），案例声明的分组列 `age`（day）。`age` 只有 14 个取值但类型是数值，本包不把它硬转成类别轴，最终按"两个连续量"出 scatter（x=age、y=strength 的联动分布），而不是 14 根柱子——14 个重复测量水平画成柱状图会把连续关系压平。这条判定对应 `coded group 是数值时按连续轴处理`，写在 `scripts/figure_spec.py#_apply_field_intent`。

## iris — 150 行（UCI Iris，id 53，bezdekIris.data）

| # | field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `sepal_length` | Sepal length (cm) | cm | numeric | 0 | 35 |
| 2 | `sepal_width` | Sepal width (cm) | cm | numeric | 0 | 23 |
| 3 | `petal_length` | Petal length (cm) | cm | numeric | 0 | 43 |
| 4 | `petal_width` | Petal width (cm) | cm | numeric | 0 | 22 |
| 5 | `species` | Species | — | nominal | 0 | 3 |

`Petal width` 这一列是本轮最贵的一课：用 `in` 判列名时，`id` 是 `width` 的子串，带 width 的列会被当成主键。改成整词匹配后才恢复正确角色，回归用例见下节。

## wine — 178 行（UCI Wine，id 109，wine.data）

| # | field | label | unit | dtype | nulls | distinct |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `class` | Cultivar | — | numeric | 0 | 3 |
| 2 | `alcohol` | Alcohol (vol%) | vol% | numeric | 0 | 126 |
| 3 | `malic_acid` | Malic acid (g/L) | g/L | numeric | 0 | 133 |
| 4 | `ash` | Ash (g/L) | g/L | numeric | 0 | 79 |
| 5 | `alcalinity` | Alcalinity of ash (mEq/L) | mEq/L | numeric | 0 | 63 |
| 6 | `magnesium` | Magnesium (mg/L) | mg/L | numeric | 0 | 53 |
| 7 | `total_phenols` | Total phenols (a.u.) | a.u. | numeric | 0 | 97 |
| 8 | `flavanoids` | Flavanoids (a.u.) | a.u. | numeric | 0 | 132 |
| 9 | `nonflavanoid_phenols` | Nonflavanoid phenols (a.u.) | a.u. | numeric | 0 | 39 |
| 10 | `proanthocyanins` | Proanthocyanins (a.u.) | a.u. | numeric | 0 | 101 |
| 11 | `color_intensity` | Color intensity (a.u.) | a.u. | numeric | 0 | 132 |
| 12 | `hue` | Hue (a.u.) | a.u. | numeric | 0 | 78 |
| 13 | `od280_od315` | OD280/OD315 (a.u.) | a.u. | numeric | 0 | 122 |
| 14 | `proline` | Proline (mg/L) | mg/L | numeric | 0 | 121 |

`class` 是数值编码的分组（1/2/3），不是连续量；按编码组处理，出 bar_error，三组字母 a/b/c。

## 字段名敏感性的回归用例

`Petal width` 与 `petal_width` 同时存在时，主键必须选 `sample_id`，不能选任何带 width 的列。本包的对应断言在 `selftest/run_selftest.py` 的 `alias_collision` 段（B 包同款），A 包的角色判定在 `scripts/figure_spec.py#_alias_hit`：拉丁别名整词匹配，CJK 别名才用子串（中文表头没有分隔符）。

## 运行结果（2026-12-15）

三套数据各跑一次 `scripts/run_case.py`，图、`result.json`、`qc.json`、`figure_mapping.json`、`annotation_sources.json` 均在同一次运行中生成。

| 案例 | 图型 | QC | `status` | 映射 / 标注 |
| --- | --- | ---: | --- | --- |
| concrete | scatter | 13 pass / 10 na / 0 fail | ok | 1 个系列、1 条标注，`all_match=true` |
| iris | bar_error | 18 pass / 5 na / 0 fail | ok | 3 个系列、8 条标注，`all_match=true` |
| wine | bar_error | 18 pass / 5 na / 0 fail | ok | 3 个系列、8 条标注，`all_match=true` |

`na` 表示该检查对此图型不适用（例如无误差线、无显著性字母、单系列无图例），不计入通过率分母。复跑（输出写到包外临时目录，不写入包内）：

```bash
python scripts/run_case.py --case <case.json> --outdir "%TEMP%/a-real/iris"
```

`<case.json>` 由工作区构建脚本从 UCI 快照重建（脚本不随包，不可作为包内证据）；包内固定样例见 `reports/traceability-sample.json`，不依赖运行目录。