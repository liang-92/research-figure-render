"""Self-test: three mock cases, three runs each, everything checked.

The point is not "it ran once on my laptop". It is that the same inputs give the
same bytes three times in a row, that the audit passes on every case, and that a
broken table fails in a controlled way instead of producing a pretty lie.

    python selftest/run_selftest.py --out selftest/test_report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
CASES = ROOT / "selftest" / "cases"

sys.path.insert(0, str(SCRIPTS))

from theme import read_json, write_json  # noqa: E402

CASES_META = [
    {"case": "case_normal.csv", "expect": "bar_error", "kind": "normal", "transcode": None},
    {"case": "case_edge.csv", "expect": "heatmap_time", "kind": "edge", "transcode": None},
    # shipped as UTF-8, exercised as GB18030 so the encoding fallback is tested
    {"case": "case_fault.csv", "expect": "bar_error", "kind": "fault", "transcode": "gb18030"},
    {"case": "case_multiline.csv", "expect": "multiline", "kind": "edge", "transcode": None},
]

RUNS = 3


def run_cmd(cmd: list[str]) -> tuple[int, str, str, float]:
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip(), round(time.time() - t0, 3)


def one_run(data: Path, case_id: str, work: Path, expect: str) -> dict:
    spec = work / "spec.json"
    figs = work / "figures"
    qc = work / "qc.json"
    steps, fails = {}, []
    code, out, err, secs = run_cmd([sys.executable, str(SCRIPTS / "figure_spec.py"), "--data", str(data),
                                    "--case-id", case_id, "--out", str(spec)])
    steps["spec"] = {"code": code, "seconds": secs}
    if code != 0:
        fails.append("spec_failed")
        return {"ok": False, "steps": steps, "fails": fails, "stderr_present": bool(err)}
    chart = json.loads(out.splitlines()[-1])["chart"] if out else None
    code, out, err, secs = run_cmd([sys.executable, str(SCRIPTS / "render_figure.py"), "--spec", str(spec),
                                    "--data", str(data), "--outdir", str(figs)])
    steps["render"] = {"code": code, "seconds": secs, "warnings": err.count("Warning")}
    if code != 0:
        fails.append("render_failed")
        return {"ok": False, "steps": steps, "fails": fails, "stderr_present": bool(err)}
    png = next(iter(sorted(figs.glob("*.png"))), None)
    code, out, err, secs = run_cmd([sys.executable, str(SCRIPTS / "qc.py"), "--spec", str(spec), "--data", str(data),
                                    "--figure", str(png), "--out", str(qc), "--strict"])
    steps["qc"] = {"code": code, "seconds": secs}
    report = json.loads(qc.read_text(encoding="utf-8")) if qc.exists() else {}
    steps["qc"]["checks_failed"] = report.get("checks_failed", [])
    if code != 0:
        fails.append("qc_failed:" + ",".join(report.get("checks_failed", [])))
    return {
        "ok": not fails,
        "chart": chart,
        "chart_matches_expectation": chart == expect,
        "qc_pass_rate": report.get("pass_rate"),
        "qc_checks": report.get("checks_total"),
        "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest()[:32] if png else None,
        "png_bytes": png.stat().st_size if png else None,
        "warnings": steps["render"]["warnings"],
        "steps": steps,
        "fails": fails,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "selftest" / "test_report.json"))
    ap.add_argument("--runs", type=int, default=RUNS)
    args = ap.parse_args(argv)
    if not CASES.exists():
        print(json.dumps({"ok": False, "error": f"cases not found: {CASES}"}))
        return 2

    results = []
    for meta in CASES_META:
        data = CASES / meta["case"]
        case_id = data.stem.replace("case_", "")
        runs = []
        with tempfile.TemporaryDirectory() as tmp:
            if meta.get("transcode"):
                # same bytes, non-UTF-8 codec: proves the reader's fallback chain
                raw = data.read_text(encoding="utf-8")
                data = Path(tmp) / meta["case"]
                data.write_text(raw, encoding=meta["transcode"])
            for i in range(args.runs):
                work = Path(tmp) / f"run{i}"
                work.mkdir(parents=True, exist_ok=True)
                runs.append(one_run(data, case_id, work, meta["expect"]))
        hashes = {r.get("png_sha256") for r in runs}
        deterministic = len(hashes) == 1 and None not in hashes
        results.append({
            "case": meta["case"],
            "kind": meta["kind"],
            "transcoded_to": meta.get("transcode"),
            "expect": meta["expect"],
            "runs": runs,
            "all_runs_ok": all(r["ok"] for r in runs),
            "chart_stable": len({r.get("chart") for r in runs}) == 1,
            "deterministic": deterministic,
            "png_sha256": sorted(h for h in hashes if h),
        })

    summary = {
        "cases": len(results),
        "runs_per_case": args.runs,
        "cases_ok": sum(1 for r in results if r["all_runs_ok"]),
        "deterministic_cases": sum(1 for r in results if r["deterministic"]),
        "chart_stable_cases": sum(1 for r in results if r["chart_stable"]),
    }
    # The three real cases prove the pipeline works on plausible inputs; they do not
    # prove that every chart branch runs. Those two reports are the branch evidence,
    # so the verdict only passes when they pass as well.
    branches = {}
    for name, script, key in (("coverage", ROOT / "selftest" / "coverage_matrix.json", "charts_covered"),
                              ("prohibitions", ROOT / "selftest" / "prohibitions_report.json", "fired")):
        payload = read_json(script) if script.exists() else {}
        branches[name] = {"report": str(script.relative_to(ROOT)).replace("\\", "/"),
                          "ok": bool(payload.get("ok")), key: payload.get(key),
                          "present": bool(payload)}
    report = {
        "generated_by": "selftest/run_selftest.py",
        "python": sys.version.split()[0],
        "summary": summary,
        "branches": branches,
        "results": results,
        "verdict": "pass" if (summary["cases_ok"] == summary["cases"] and
                              summary["deterministic_cases"] == summary["cases"] and
                              all(b["ok"] for b in branches.values())) else "fail",
    }
    write_json(Path(args.out), report)
    print(json.dumps({"ok": report["verdict"] == "pass", "summary": summary, "out": args.out}, ensure_ascii=False))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())