# 导出规格

物理尺寸是权威，像素数由 dpi 反推。`rules/export_spec.yaml` 定义档位，`theme.save_all()` 执行。

## 栏宽档位

| 档位 | 宽 × 高 (mm) | dpi | 典型用途 |
| --- | --- | --- | --- |
| `single_column` | 89 × 60 | 300 | 单栏图，默认档 |
| `one_half_column` | 120 × 80 | 300 | 一栏半 |
| `double_column` | 183 × 90 | 300 | 双栏通栏 |
| `slide` | 254 × 143 | 200 | 汇报幻灯片 |

像素数 = 尺寸(mm) / 25.4 × dpi，四舍五入。89 mm @300 dpi → 1051 px；`qc#export_resolution` 允许 ±2 px 的取整误差。

## 格式

- 矢量：PDF + SVG，文字保留为文本（`pdf.fonttype=42`、`svg.fonttype=none`），字体嵌入。
- 位图：PNG @300 dpi，用于审阅与预览。
- 可选：TIFF（LZW 压缩），给坚持要 TIFF 的期刊。

`qc#vector_text` 以 PDF 为阻断面：检查 PDF 里没有 `/Type3`（文字未被转成轮廓）、存在 `/Font`、字体子类型是 `Type0 / CIDFontType2 / TrueType / Type42` 之一；SVG 的 `<text>` / `font-family` 扫描只写入 `qc.json` 的 `warnings` / `audit` 作为非阻断诊断，不改变 `verdict` 与顶层 `status`。

## 字体

按 `fonts.cjk` 与 `fonts.latin` 两条候选链，各取第一个已安装家族，拼成 `["Arial", "Microsoft YaHei", "DejaVu Sans"]` 这样的列表交给 `font.family`。**必须是列表**：只有列表才触发逐字形回退，否则中文字形缺失会直接变方框。

推荐预装：Source Han Sans SC（Linux/容器）、Microsoft YaHei（Windows）、Noto Sans SC（通用）。`qc#fonts` 在候选链全空时 fail。

## 字号阶梯

`rules/type_scale.yaml`，单位是最终尺寸下的 pt，导出不改字号：

| 位置 | pt |
| --- | --- |
| 面板标签 | 9（粗体） |
| 轴标题 | 8 |
| 刻度标签 | 7 |
| 图例 | 7 |
| 标注 | 7 |
| 脚注 | 6.5 |

最小可读字号 6 pt（`legibility.min_font_pt`）。刻度标签旋转上限 45°；超过 8 个水平时优先改横向柱或分面，而不是把标签竖起来。

## 线宽

轴框 0.75 pt、刻度 0.75 pt、数据线 1.25 pt、误差线 0.9 pt、柱边框 0.6 pt、网格 0.4 pt（alpha 0.35）。这些都写在 yaml 里，避免每张图各调一遍。

## 常见导出故障

| 症状 | 原因 | 处理 |
| --- | --- | --- |
| 中文变方框 | 字体列表被写成 `"sans-serif"` 单字符串 | 改回列表；确认候选家族已安装 |
| PDF 里搜不到文字 | 字体被转成 Type3 轮廓 | 确保 `pdf.fonttype=42` |
| 像素不足 | dpi 小于 300 | 改档位或 dpi，重新出图，别用图像放大 |
| 尺寸与栏宽不符 | 用了 `bbox_inches="tight"` 把白边裁掉 | 本包固定 `savefig.bbox=None`、`pad_inches=0.02`，尺寸即声明值 |
| SVG 打开后文字变成路径 | `svg.fonttype=path` | 保持 `none` |