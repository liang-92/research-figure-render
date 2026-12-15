# 自测说明

自测报告默认写到包外临时目录，不写进提交包。运行前后会统计包内文件数与总字节，要求仍为 50 个文件且字节不变；不一致时 `verdict=fail`。

Windows PowerShell：

```powershell
python selftest/run_selftest.py --out "$env:TEMP\a-selftest\report.json"
```

POSIX：

```bash
python selftest/run_selftest.py --out "${TMPDIR:-/tmp}/a-selftest/report.json"
```

如果显式把 `--out` 指到包内，自测会检测到 `report_inside_package=true` 并判 fail，这是预期行为。

自测覆盖 four cases × three runs：normal、multiline、edge、fault。每个案例检查 `status=ok`、图型与预期一致、QC 无失败项、三次 PNG 哈希一致；另读取 `coverage_matrix.json`（12/12 图型）与 `prohibitions_report.json`（7/7 硬禁用触发）。

QC 的 23 项检查按 `pass / na / fail` 三元组记录：`na` 表示该检查对当前图型不适用（无误差线、无显著性字母、单系列无图例、未开启决定性复跑等），不计入通过率分母，也不等于失败。