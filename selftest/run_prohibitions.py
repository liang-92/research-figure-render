"""Every hard prohibition, fired on purpose.

A prohibition that has never been triggered is a comment, not a check. This
runner takes a spec that the pipeline produced for a normal case, applies one
minimal mutation per prohibition so the spec now violates exactly that rule,
runs qc.py on the mutated spec, and asserts three things:

1. the rule id appears in the prohibitions check,
2. the unmutated spec has no prohibition at all (so the rule does not fire on
   honest figures),
3. the qc verdict for the mutated spec is fail.

    python selftest/run_prohibitions.py

Writes selftest/prohibitions_report.json. Exit code 0 means all seven fired.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = Path(tempfile.mkdtemp(prefix="bohrium-a-prohibitions-"))
FIXTURES = ROOT / "selftest" / "fixtures" / "coverage_fixtures.json"


def _base_csv() -> Path:
    """The honest spec is built from the line-chart fixture, materialised from the bundle."""
    WORK.mkdir(parents=True, exist_ok=True)
    target = WORK / "cov_line.csv"
    if not target.exists():
        data = json.loads(FIXTURES.read_text(encoding="utf-8"))["fixtures"]
        target.write_text(data["cov_line"], encoding="utf-8")
    return target


def _load_base_spec() -> dict:
    """Produce one honest spec through the real pipeline, then reuse it."""
    WORK.mkdir(parents=True, exist_ok=True)
    outdir = WORK / "base"
    if not (outdir / "work" / "figure_spec.json").exists():
        cmd = [sys.executable, str(ROOT / "scripts" / "run_case.py"),
               "--data", str(_base_csv()), "--outdir", str(outdir)]
        subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    return json.loads((outdir / "work" / "figure_spec.json").read_text(encoding="utf-8"))


def _mutations(spec: dict) -> list[tuple[str, str, dict, Path]]:
    """(rule id, what the mutation does, the mutated spec, the data it is run on).

    qc.py rebuilds the data descriptors from the CSV instead of trusting the spec,
    so a rule that depends on the data (three measures, a time axis) has to be
    triggered by data that really has that shape.
    """
    values = []
    base = _base_csv()
    lo = spec["axes"]["y"]["limits"][0]
    hi = spec["axes"]["y"]["limits"][1]
    mid = (lo + hi) / 2.0
    three = ROOT / "selftest" / "cases" / "prohibitions" / "three_measures.csv"

    def mut(**changes) -> dict:
        s = copy.deepcopy(spec)
        for path, value in changes.items():
            node = s
            keys = path.split("__")
            for k in keys[:-1]:
                node = node[k]
            node[keys[-1]] = value
        return s

    values.append(("no_pie_for_unordered", "turn the chart into a pie for unordered levels",
                   mut(chart__type="pie", structure__descriptors__part_of_whole=False), base))
    values.append(("no_parallel_bars_for_time", "draw a time series as parallel bars",
                   mut(chart__type="bar", structure__descriptors__has_time=True), base))
    values.append(("no_single_axis_multivariable", "plot three measured columns on one y axis",
                   mut(chart__type="line", encoding__y__field="od600"), three))
    values.append(("no_truncated_bar_baseline", "start a bar chart above zero",
                   mut(chart__type="bar", axes__y__limits=[mid, hi]), base))
    values.append(("no_dual_axis_unexplained", "add a second y axis and state no reason",
                   mut(axes__secondary={"field": "group", "label": "second scale", "limits": [0, 1]},
                       annotations__dual_axis_note=""), base))
    values.append(("no_rainbow_for_continuous", "colour a continuous field with jet",
                   mut(encoding__color={"type": "continuous", "field": "y", "cmap": "jet",
                                        "levels": []}), base))
    values.append(("no_truncated_axis_unannotated", "cut a line chart's y axis above the data minimum",
                   mut(chart__type="line", axes__y__limits=[mid, hi],
                       annotations__axis_cut_note=""), base))
    return values


def _run_qc(spec: dict, data: Path, out_json: Path) -> dict:
    spec_path = out_json.with_suffix(".spec.json")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    cmd = [sys.executable, str(ROOT / "scripts" / "qc.py"), "--spec", str(spec_path),
           "--data", str(data), "--out", str(out_json)]
    subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
    return json.loads(out_json.read_text(encoding="utf-8"))


def main() -> int:
    base = _base_csv()
    spec = _load_base_spec()
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        baseline = _run_qc(spec, base, tmpdir / "baseline.json")
        base_check = next(c for c in baseline["checks"] if c["id"] == "prohibitions")
        base_rules = (base_check.get("actual") or {}).get("rules", [])

        rows = []
        for rule_id, what, mutated, data in _mutations(spec):
            report = _run_qc(mutated, data, tmpdir / f"{rule_id}.json")
            check = next(c for c in report["checks"] if c["id"] == "prohibitions")
            fired = (check.get("actual") or {}).get("rules", [])
            rows.append({
                "rule": rule_id,
                "mutation": what,
                "data": str(Path(data).relative_to(ROOT)).replace("\\", "/"),
                "fired": rule_id in fired,
                "fired_rules": fired,
                "verdict": report["verdict"],
                "check_status": check["status"],
            })

    ok = all(r["fired"] and r["verdict"] == "fail" for r in rows) and not base_rules
    payload = {
        "ok": ok,
        "rules": len(rows),
        "fired": sum(1 for r in rows if r["fired"]),
        "false_positive_on_honest_spec": base_rules,
        "baseline_verdict": baseline["verdict"],
        "rows": rows,
    }
    out = ROOT / "selftest" / "prohibitions_report.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in payload.items() if k != "rows"}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())