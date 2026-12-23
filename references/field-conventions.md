# 字段约定（数据字典）

`rules/field_conventions.yaml` 决定"这一列是什么"。它是本包唯一解释表结构的地方，冲突时以它为准。

## 表头归一

1. 去掉 BOM 与首尾空白。
2. 折叠连续空格。
3. 若表头以括号结尾，括号内视为单位：`浓度(mg/L)` → 键 `浓度`，单位 `mg/L`。中英文括号都识别，长度上限 20 字符。
4. 归一后重名的列追加 `_2`、`_3`，不丢列。
5. 全部转小写用于匹配同义词；原始标签仍保留用于出图标注。

## 空值

视为缺失的写法：空串、`NA`、`N/A`、`NaN`、`null`、`none`、`-`、`--`、`无`、`缺失`、`未测`（大小写不敏感）。

缺失处理原则：**不插补**。数值列缺失的行不参与该列的统计；整列为空则丢弃该列并写进 `empty_columns_dropped` 异常；矩阵图里缺的格灰底渲染并在图注计数。

## 类型推断

按顺序判定，先命中先定：

| 顺序 | 规则 | 结果 |
| --- | --- | --- |
| 1 | 非空值占比为 0 | `empty`（丢弃） |
| 2 | 数值可解析比例 ≥ 0.9（先去掉千分位逗号与空格） | `numeric` |
| 3 | 已是 datetime 类型 | `time` |
| 4 | 可解析为日期比例 ≥ 0.85 且唯一值 >2 | `time` |
| 5 | 唯一值数 / 非空行数 > 0.5 且唯一值 >12 | `id`（不当分类用） |
| 6 | 其余 | `nominal` |

`nominal` 还要满足 2 ≤ 唯一值 ≤ 40 才可能被选为 x 或分组；超过上限的列只作为 id 或文本。

## 角色同义词

命中即定角色，优先级：`time` > `id_key` > `nominal` > `measure`。

- time：`date datetime time timestamp day week month 日期 时间 天 周 月`
- id_key：`id sample_id subject_id patient_id 编号 样本号 受试者`
- nominal：`group treatment condition genotype strain arm site batch sex gender 分组 处理 基因型 性别 批次`
- measure：`value score expression concentration level rate ratio yield intensity abundance weight 数值 浓度 表达量 含量 速率 产率 强度`

多个数值列竞争 y 时，先比同义词命中长度（`measure_priority` 列表），再比相对离散度（标准差/均值绝对值），最后按列名排序保证确定性。

## 单位

只有写在表头括号里的单位会被识别，不会从数值里猜。没有单位时，轴标题就是裸列名，`qc#axis_labels` 会 fail 并提示补单位或声明无量纲——这是故意的，读者第一眼就会问"这个数是什么单位"。

## 加到自己的领域

```yaml
role_synonyms:
  nominal:
    - 品系
    - 水温
  measure:
    - 荧光强度
```

改完不需要动任何 Python 文件。新增同义词后用 `selftest/run_selftest.py` 确认选型没有漂移到别的图型。