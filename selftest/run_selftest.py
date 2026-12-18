"""Self-test: four mock cases, three runs each, everything checked.

The point is not "it ran once on my laptop". It is that the same inputs give the
same bytes three times in a row, that the audit passes on every case, and that a
broken table fails in a controlled way instead of producing a pretty lie.

    python selftest/run_selftest.py --out "%TEMP%/a-selftest/report.json"

The report path defaults to a fresh directory outside the package; writing it
inside the package makes the package-check fail by design.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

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
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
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
                                    "--figure", str(png), "--out", str(qc), "--determinism", "--strict"])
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
        "qc_checks_passed": report.get("checks_passed"),
        "qc_checks_na": report.get("checks_na"),
        "qc_checks_summary": report.get("checks_summary"),
        "png_sha256": hashlib.sha256(png.read_bytes()).hexdigest()[:32] if png else None,
        "png_bytes": png.stat().st_size if png else None,
        "warnings": steps["render"]["warnings"],
        "steps": steps,
        "fails": fails,
    }


def check_input_validation() -> dict:
    """Only empty/pure-text/unreadable inputs fail; valid small and summary tables draw."""
    from run_case import run

    invalid_cases = {
        "empty_table": ("group,value\n", "empty_table"),
        "blank_file": ("   \n", "empty_table"),
        "non_numeric": ("group,value\nA,low\nB,high\nC,medium\n", "case_input_invalid"),
    }
    wide_header = "group," + ",".join(f"m{i}" for i in range(1, 21))
    wide_rows = []
    for group, shift in (("A", 0.0), ("B", 1.5)):
        for row in range(1, 7):
            wide_rows.append(group + "," + ",".join(
                str(round((row + shift) * i * 0.1, 2)) for i in range(1, 21)))
    valid_cases = {
        "two_rows": "group,value\nA,1\nB,2\n",
        "one_column": "value\n1\n2\n3\n",
        "duplicate_index": "index,group,value\n1,A,1\n1,B,2\n2,A,3\n2,B,4\n",
        "unit_difference": "sample,mass_kg,mass_g\nA,1.2,1200\nB,2.4,2400\nA,1.5,1500\nB,2.1,2100\n",
        "wide_table": wide_header + "\n" + "\n".join(wide_rows) + "\n",
        "long_labels": (
            "group,value\n"
            "This_is_a_very_long_category_label_with_many_words_alpha_beta_gamma,10\n"
            "A_second_extremely_long_group_label_for_wrapping_test,20\n"
            "第三组非常非常长的中文标签用于换行与字体兼容检查,30\n"
            "第四组非常非常长的中文标签用于换行与字体兼容检查,40\n"),
    }
    results = {}
    for name, (text, expected) in invalid_cases.items():
        folder = Path(tempfile.mkdtemp(prefix=f"a-bad-{name}-"))
        data = folder / "data.csv"
        data.write_text(text, encoding="utf-8")
        result = run(None, None, str(data), folder / "out")
        codes = [item.get("code") for item in result.get("anomalies", [])]
        results[name] = {
            "status": result.get("status"),
            "codes": codes,
            "expected_code": expected,
            "pass": result.get("status") == "failed" and expected in codes,
            "result": str(folder / "out" / "result.json"),
        }
        shutil.rmtree(folder, ignore_errors=True)
    for name, text in valid_cases.items():
        folder = Path(tempfile.mkdtemp(prefix=f"a-valid-{name}-"))
        data = folder / "data.csv"
        data.write_text(text, encoding="utf-8")
        result = run(None, None, str(data), folder / "out")
        codes = [item.get("code") for item in result.get("anomalies", [])]
        figure = result.get("figure") or {}
        verification = read_json(folder / "out" / "verification.json") if (folder / "out" / "verification.json").exists() else {}
        qc = read_json(folder / "out" / "work" / "qc.json") if (folder / "out" / "work" / "qc.json").exists() else {}
        results[name] = {
            "status": result.get("status"),
            "checks_summary": (result.get("checks") or {}).get("checks_summary"),
            "codes": codes,
            "verification_verdict": verification.get("overall", {}).get("verdict"),
            "verification_checks": len(verification.get("checks", [])),
            "expected": "ok with figure and independent verification pass",
            "pass": (result.get("status") == "ok"
                     and bool(figure.get("vector"))
                     and qc.get("verdict") == "pass"
                     and verification.get("overall", {}).get("verdict") == "pass"
                     and not any(code in ("empty_table", "case_input_invalid", "insufficient_data")
                                 for code in codes)),
            "result": str(folder / "out" / "result.json"),
        }
        shutil.rmtree(folder, ignore_errors=True)
    return {"cases": results, "pass": all(item["pass"] for item in results.values())}


def check_vector_text_policy() -> dict:
    """PDF `vector_text` failure remains blocking; SVG text diagnostics are warnings only."""
    import run_case as rc

    real_run = subprocess.run
    data = CASES / "case_normal.csv"

    def strip_svg_text(folder: Path) -> None:
        svg = next((folder / "figures").glob("*.svg"))
        text = svg.read_text(encoding="utf-8")
        svg.write_text(re.sub(r"<text\b[^>]*>.*?</text>\s*", "", text, flags=re.S), encoding="utf-8")

    def strip_font_family(folder: Path) -> None:
        svg = next((folder / "figures").glob("*.svg"))
        svg.write_text(svg.read_text(encoding="utf-8").replace("font-family", "font-xfamily"), encoding="utf-8")

    def inject_type3(folder: Path) -> None:
        pdf = next((folder / "figures").glob("*.pdf"))
        pdf.write_bytes(pdf.read_bytes() + b"\n% /Type3\n")

    variants = {
        "normal_control": (None, True, "ok", [], []),
        "svg_no_text": (strip_svg_text, True, "ok", ["svg_text_missing"], []),
        "svg_no_font_family": (strip_font_family, True, "ok", ["svg_font_family_missing"], []),
        "pdf_type3": (inject_type3, False, "partial", [], ["vector_text"]),
    }
    results = {}
    for name, (mutate, expect_pass, expect_status, expect_warnings, expect_failed) in variants.items():
        with tempfile.TemporaryDirectory(prefix=f"a-vector-{name}-") as tmp:
            out = Path(tmp) / "out"
            def patched(cmd, *args, _mutate=mutate, _out=out, **kwargs):
                proc = real_run(cmd, *args, **kwargs)
                if proc.returncode == 0 and _mutate is not None and any(
                        str(part).endswith("render_figure.py") for part in cmd):
                    _mutate(_out)
                return proc
            rc.subprocess.run = patched
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    run_rc = rc.main(["--data", str(data), "--outdir", str(out)])
            finally:
                rc.subprocess.run = real_run
            result = read_json(out / "result.json")
            qc = read_json(out / "work" / "qc.json")
            verification = read_json(out / "verification.json") if (out / "verification.json").exists() else {}
            png = next((out / "figures").glob("*.png"))
            strict_out = Path(tmp) / "qc_strict.json"
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            strict_proc = real_run(
                [sys.executable, str(SCRIPTS / "qc.py"), "--spec", str(out / "work" / "figure_spec.json"),
                 "--data", str(data), "--figure", str(png), "--out", str(strict_out), "--strict"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
            vector = next((item for item in qc.get("checks", []) if item.get("id") == "vector_text"), {})
            warning_codes = [item.get("code") for item in qc.get("warnings", [])]
            failed_ids = qc.get("checks_failed", [])
            verification_verdict = verification.get("overall", {}).get("verdict")
            expect_verify = "pass" if expect_pass else "fail"
            ok = (run_rc == 0
                  and result.get("status") == expect_status
                  and (qc.get("verdict") == "pass") == expect_pass
                  and (strict_proc.returncode == 0) == expect_pass
                  and all(code in warning_codes for code in expect_warnings)
                  and all(cid in failed_ids for cid in expect_failed)
                  and (vector.get("status") == "pass") == expect_pass
                  and verification_verdict == expect_verify)
            results[name] = {
                "run_case_rc": run_rc,
                "status": result.get("status"),
                "qc_verdict": qc.get("verdict"),
                "qc_strict_rc": strict_proc.returncode,
                "vector_text_status": vector.get("status"),
                "verification_verdict": verification_verdict,
                "verification_warnings": [item.get("code") for item in
                                          verification.get("overall", {}).get("warnings", [])],
                "checks_failed": failed_ids,
                "warning_codes": warning_codes,
                "audit_vector_text": qc.get("audit", {}).get("vector_text"),
                "pass": ok,
            }
    return {"cases": results, "pass": all(item["pass"] for item in results.values())}


def check_task_profile() -> dict:
    """The runtime contract mentions Office/slide/diagram; that must not select
    the 200 dpi slide profile. An explicit profile statement still must."""
    from run_case import _flags_from_task
    incidental = _flags_from_task("Editable Office/slide/diagram outputs are allowed.")
    explicit = _flags_from_task("profile: slide")
    explicit_column = _flags_from_task("请按双栏排版导出")
    return {
        "incidental_profile": incidental["profile"],
        "explicit_slide": explicit["profile"],
        "explicit_double_column": explicit_column["profile"],
        "pass": (incidental["profile"] is None and explicit["profile"] == "slide"
                 and explicit_column["profile"] == "double_column"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None,
                    help="report path; defaults to a fresh directory outside the package")
    ap.add_argument("--runs", type=int, default=RUNS)
    args = ap.parse_args(argv)
    if not CASES.exists():
        print(json.dumps({"ok": False, "error": f"cases not found: {CASES}"}))
        return 2

    out_path = Path(args.out) if args.out else Path(
        tempfile.mkdtemp(prefix="bohrium-a-selftest-")) / "test_report.json"
    before_files = [path for path in ROOT.rglob("*") if path.is_file()]
    before = {"files": len(before_files), "bytes": sum(path.stat().st_size for path in before_files)}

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
    after_files = [path for path in ROOT.rglob("*") if path.is_file()]
    after = {"files": len(after_files), "bytes": sum(path.stat().st_size for path in after_files)}
    task_profile = check_task_profile()
    input_validation = check_input_validation()
    vector_text_policy = check_vector_text_policy()
    out_inside = out_path.resolve().is_relative_to(ROOT.resolve())
    package_unchanged = before == after and after["files"] == 50 and not out_inside
    report = {
        "generated_by": "selftest/run_selftest.py",
        "python": sys.version.split()[0],
        "package": {"before": before, "after": after, "unchanged": package_unchanged,
                    "report_inside_package": out_inside,
                    "note": "report must live outside the package; 50 files is the frozen count"},
        "summary": summary,
        "branches": branches,
        "task_profile": task_profile,
        "input_validation": input_validation,
        "vector_text_policy": vector_text_policy,
        "results": results,
        "verdict": "pass" if (summary["cases_ok"] == summary["cases"] and
                              summary["deterministic_cases"] == summary["cases"] and
                              all(b["ok"] for b in branches.values()) and task_profile["pass"]
                              and input_validation["pass"] and vector_text_policy["pass"]
                              and package_unchanged) else "fail",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(out_path, report)
    print(json.dumps({"ok": report["verdict"] == "pass", "summary": summary,
                      "package_unchanged": package_unchanged, "task_profile": task_profile["pass"],
                      "input_validation": input_validation["pass"],
                      "vector_text_policy": vector_text_policy["pass"],
                      "files": after["files"], "bytes": after["bytes"], "out": str(out_path)},
                     ensure_ascii=False))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())