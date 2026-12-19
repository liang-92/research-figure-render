"""Chart-type coverage: every supported type gets one minimal case and one QC run.

The renderer supports twelve chart types, and each type has its own draw branch,
its own QC expectations (which axis carries the unit, whether a colourbar exists,
whether cells are categorical) and its own selection rule. A type with no case is
code that has never been executed, so this runner renders one case per type,
checks that the selection rule picked the type the case was written for, and
writes the matrix it observed.

    python selftest/run_coverage.py            # render all, write the matrix
    python selftest/run_coverage.py --check    # verify an existing matrix only

Exit code 0 means every type rendered, every QC verdict passed, and every case
was routed to the type it targets.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "selftest" / "fixtures" / "coverage_fixtures.json"
OUT_DIR = Path(tempfile.mkdtemp(prefix="bohrium-a-coverage-"))
MATRIX_JSON = ROOT / "selftest" / "coverage_matrix.json"
MATRIX_MD = OUT_DIR / "COVERAGE.md"


def materialise() -> Path:
    """Write the fixtures out of the JSON bundle, so the package ships one file not twelve."""
    data = json.loads(FIXTURES.read_text(encoding="utf-8"))["fixtures"]
    target = OUT_DIR / "cov_fixtures"
    target.mkdir(parents=True, exist_ok=True)
    for stem, text in data.items():
        (target / f"{stem}.csv").write_text(text, encoding="utf-8")
    return target

# chart type -> (case file stem, what the case is meant to exercise)
CASES = [
    ("bar", "cov_bar", "one nominal factor, 4 levels, no replicates"),
    ("bar_error", "cov_bar_error", "one nominal factor with 8 replicates per level"),
    ("hbar", "cov_hbar", "one nominal factor with 9 levels, includes a negative value"),
    ("grouped_bar", "cov_grouped", "two nominal factors, 6 cells"),
    ("heatmap", "cov_heatmap", "two nominal factors, 24 cells"),
    ("heatmap_time", "cov_heatmap_time", "7 treatments x 10 time points"),
    ("line", "cov_line", "one time series, no grouping"),
    ("multiline", "cov_multiline", "3 series over 5 time points"),
    ("scatter", "cov_scatter", "two continuous measures"),
    ("scatter_colour", "cov_scatter_colour", "two continuous measures plus a third continuous colour field"),
    ("violin", "cov_violin", "one measure, 56 observations, no grouping"),
    ("histogram", "cov_histogram", "one measure, Freedman-Diaconis bins"),
]

# Additional fixtures named in the residual review: semantic-free headers, an
# ISO datetime column with hours, and the literal time/site/value ten-site case.
EXTRA_CASES = [
    ("scatter", "cov_c1c2c3", "semantic-free headers c1/c2/c3"),
    ("multiline", "cov_datetime", "ISO datetime with hours, 3 groups"),
    ("heatmap_time", "cov_heatmap_time_sites", "literal time + 10 sites + value"),
]


def run_case(stem: str, cases_dir: Path) -> dict:
    outdir = OUT_DIR / f"cov_{stem}"
    cmd = [sys.executable, str(ROOT / "scripts" / "run_case.py"),
           "--data", str(cases_dir / f"{stem}.csv"), "--outdir", str(outdir)]
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    line = [ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")]
    if not line:
        return {"ok": False, "error": (proc.stderr or proc.stdout)[-400:]}
    payload = json.loads(line[-1])
    payload["_exit"] = proc.returncode
    payload["_outdir"] = str(outdir)
    return payload


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="only verify the recorded matrix")
    args = ap.parse_args(argv)

    if args.check:
        if not MATRIX_JSON.exists():
            print(json.dumps({"ok": False, "error": "coverage_matrix.json missing"}))
            return 1
        matrix = json.loads(MATRIX_JSON.read_text(encoding="utf-8"))
        bad = [r["chart"] for r in matrix["rows"] if not (r["routed"] and r["qc_verdict"] == "pass")]
        expected_cases = len(CASES) + len(EXTRA_CASES)
        print(json.dumps({"ok": not bad and len(matrix["rows"]) == expected_cases,
                          "cases": len(matrix["rows"]), "failing": bad}))
        return 0 if not bad and len(matrix["rows"]) == expected_cases else 1

    rows, failures = [], []
    cases_dir = materialise()
    for chart, stem, purpose in CASES + EXTRA_CASES:
        payload = run_case(stem, cases_dir)
        qc_path = Path(payload.get("_outdir", "")) / "work" / "qc.json"
        qc = json.loads(qc_path.read_text(encoding="utf-8")) if qc_path.exists() else {}
        routed = payload.get("checks", {}).get("chart") == chart
        verdict = payload.get("checks", {}).get("verdict") or qc.get("verdict") or "not_run"
        row = {
            "chart": chart,
            "case": f"selftest/fixtures/coverage_fixtures.json#{stem}",
            "purpose": purpose,
            "fixture_set": "core" if (chart, stem, purpose) in CASES else "extra",
            "routed_chart": payload.get("checks", {}).get("chart"),
            "routed": routed,
            "qc_verdict": verdict,
            "checks_total": payload.get("checks", {}).get("checks_total"),
            "checks_passed": payload.get("checks", {}).get("checks_passed"),
            "checks_failed": payload.get("checks", {}).get("checks_failed", []),
            "status": payload.get("status"),
            "sha256_png": (payload.get("figure") or {}).get("sha256_png"),
            "size_mm": (payload.get("figure") or {}).get("size_mm"),
            "dpi": (payload.get("figure") or {}).get("dpi"),
        }
        if not (routed and verdict == "pass"):
            failures.append(row)
        rows.append(row)

    core_rows = [r for r in rows if r.get("fixture_set") == "core"]
    covered = {r["chart"] for r in core_rows if r["routed"] and r["qc_verdict"] == "pass"}
    expected = {c for c, _, _ in CASES}
    matrix = {
        "ok": not failures and covered == expected and len(rows) == len(CASES) + len(EXTRA_CASES),
        "charts_supported": len(CASES),
        "charts_covered": len(covered),
        "extra_cases": len(EXTRA_CASES),
        "cases_total": len(rows),
        "missing": sorted(expected - covered),
        "failing": [r["chart"] for r in failures],
        "rows": rows,
    }
    MATRIX_JSON.write_text(json.dumps(matrix, ensure_ascii=False, indent=2), encoding="utf-8")

    md = ["# Chart-type coverage matrix", "",
          f"Generated by `selftest/run_coverage.py`. {matrix['charts_covered']} of "
          f"{matrix['charts_supported']} chart types rendered and passed QC on their own case; "
          f"{matrix['cases_total']} fixtures total including {matrix['extra_cases']} extra regression cases.", "",
          "| chart type | case | case exercises | routed | QC | checks passed | PNG sha256 (first 12) |",
          "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        md.append("| {chart} | {case} | {purpose} | {routed} | {qc} | {p}/{t} | `{sha}` |".format(
            chart=r["chart"], case=Path(r["case"]).name, purpose=r["purpose"],
            routed="yes" if r["routed"] else "NO", qc=r["qc_verdict"],
            p=r["checks_passed"], t=r["checks_total"], sha=(r["sha256_png"] or "")[:12]))
    md += ["", "A row is only counted as covered when the selection rule routed the case to that "
               "chart type *and* the 23-item QC passed on the rendered output; a case that fell "
               "through to a different type proves nothing about the intended branch.", ""]
    MATRIX_MD.write_text("\n".join(md), encoding="utf-8")

    print(json.dumps({k: v for k, v in matrix.items() if k != "rows"}, ensure_ascii=False))
    return 0 if matrix["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())