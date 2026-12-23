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
from concurrent.futures import ThreadPoolExecutor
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

    def run_invalid(name, text, expected):
        folder = Path(tempfile.mkdtemp(prefix=f"a-bad-{name}-"))
        data = folder / "data.csv"
        data.write_text(text, encoding="utf-8")
        result = run(None, None, str(data), folder / "out")
        codes = [item.get("code") for item in result.get("anomalies", [])]
        row = {
            "status": result.get("status"),
            "codes": codes,
            "expected_code": expected,
            "pass": result.get("status") == "failed" and expected in codes,
            "result": str(folder / "out" / "result.json"),
        }
        shutil.rmtree(folder, ignore_errors=True)
        return name, row

    def run_valid(name, text):
        folder = Path(tempfile.mkdtemp(prefix=f"a-valid-{name}-"))
        data = folder / "data.csv"
        data.write_text(text, encoding="utf-8")
        result = run(None, None, str(data), folder / "out")
        codes = [item.get("code") for item in result.get("anomalies", [])]
        figure = result.get("figure") or {}
        verification = read_json(folder / "out" / "verification.json") if (folder / "out" / "verification.json").exists() else {}
        qc = read_json(folder / "out" / "work" / "qc.json") if (folder / "out" / "work" / "qc.json").exists() else {}
        row = {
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
        return name, row

    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        invalid_jobs = [pool.submit(run_invalid, name, text, expected)
                        for name, (text, expected) in invalid_cases.items()]
        valid_jobs = [pool.submit(run_valid, name, text) for name, text in valid_cases.items()]
        for job in invalid_jobs + valid_jobs:
            name, row = job.result()
            results[name] = row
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



@contextlib.contextmanager
def _env_override(values: dict):
    keys = set(values) | {"PYTHONDONTWRITEBYTECODE"}
    saved = {key: os.environ.get(key) for key in keys}
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _boundary_fixtures() -> dict:
    facet_lines = ["time,group,site,turbidity (NTU)"]
    for t in range(5):
        for gi, group in enumerate(("control", "treated")):
            for si in range(1, 9):
                val = 10.0 + gi * 2.5 + t * 0.6 + si * 0.1
                facet_lines.append(f"{t},{group},S{si},{val:.2f}")
    many_lines = ["category,value (mg/L)"]
    for ci in range(1, 13):
        for ri in range(4):
            many_lines.append(f"C{ci:02d},{5.5 + ci * 0.8 + ri * 0.2:.2f}")
    date_lines = ["date,group,value (NTU)"]
    for di in range(1, 8):
        for gi, group in enumerate(("A", "B")):
            date_lines.append(f"2026-01-{di:02d},{group},{4.0 + di * 0.7 + gi * 1.3:.2f}")
    gbk_lines = ["日期,分组,浓度 (NTU)"]
    for di in range(1, 7):
        for gi, group in enumerate(("甲", "乙")):
            gbk_lines.append(f"2026-02-{di:02d},{group},{6.0 + di * 0.5 + gi * 1.2:.2f}")
    zh_lines = ["日期,分组,浓度 (NTU)"]
    for di in range(1, 7):
        for gi, group in enumerate(("甲", "乙")):
            zh_lines.append(f"2026-03-{di:02d},{group},{5.0 + di * 0.6 + gi * 1.1:.2f}")
    simple_lines = ["time,group,value (NTU)", "1,A,3.1", "2,A,3.5", "3,B,4.1", "4,B,4.4"]
    return {
        "facet_wrap": {"text": "\n".join(facet_lines) + "\n", "case": {}, "env": {}},
        "many_categories": {"text": "\n".join(many_lines) + "\n", "case": {}, "env": {}},
        "datetime": {"text": "\n".join(date_lines) + "\n", "case": {}, "env": {}},
        "chinese_gbk": {"text": "\n".join(gbk_lines) + "\n", "encoding": "gb18030", "case": {}, "env": {}},
        "missing_column": {"text": "\n".join(simple_lines) + "\n",
                           "case": {"x_field": "time", "value_field": "不存在的响应列"}, "env": {}},
        "cjk_font_missing": {"text": "\n".join(zh_lines) + "\n", "case": {}, "env": {"FIGURE_FONT_DISABLE_CJK": "1"}},
        "export_failure": {"text": "\n".join(simple_lines) + "\n", "case": {},
                           "env": {"FIGURE_EXPORT_FAIL_FORMAT": "svg"}},
        "traceability_mismatch": {"text": "\n".join(simple_lines) + "\n", "case": {},
                                  "env": {"FIGURE_TEST_TRACE_MISMATCH": "1"}},
        "permission_denied": {"text": "\n".join(simple_lines) + "\n", "case": {}, "env": {}, "chmod": 0o000},
    }


def _result_summary(result: dict) -> dict:
    checks = result.get("checks") or {}
    verification = result.get("verification") or {}
    return {
        "result": {
            "status": result.get("status"),
            "stage": result.get("stage"),
            "figure_present": bool(result.get("figure")),
            "checks": {key: checks.get(key) for key in
                       ("chart", "verdict", "checks_total", "checks_passed", "checks_failed")},
            "verification": {key: verification.get(key) for key in ("verdict", "hard_failed", "warnings")},
            "traceability": result.get("traceability"),
            "contract": result.get("contract"),
        },
        "failures": result.get("failures", []),
        "limits": result.get("limits", []),
        "failure_codes": [item.get("code") for item in result.get("failures", [])],
        "limit_codes": [item.get("code") for item in result.get("limits", [])],
    }


def _boundary_assertions(name: str, spec: dict, result: dict) -> dict:
    codes_f = {item.get("code") for item in result.get("failures", [])}
    codes_l = {item.get("code") for item in result.get("limits", [])}
    category = result.get("checks", {}).get("chart")
    if name == "facet_wrap":
        panel = spec.get("panel") or {}
        checks = {
            "status_ok": result.get("status") == "ok",
            "no_failures_limits": not result.get("failures") and not result.get("limits"),
            "facet_wrap_mode": panel.get("mode") == "facet_wrap" and panel.get("by") == "site",
            "facet_levels_8": len(panel.get("levels") or []) == 8,
            "verify_pass": (result.get("verification") or {}).get("verdict") == "pass",
        }
    elif name == "many_categories":
        levels = []
        for item in spec.get("summary") or []:
            if item.get("levels"):
                levels.append(str(item["levels"][0]))
        checks = {
            "status_ok": result.get("status") == "ok",
            "no_failures_limits": not result.get("failures") and not result.get("limits"),
            "chart_hbar": category == "hbar",
            "twelve_levels_not_truncated": len(set(levels)) == 12 and "C12" in set(levels),
            "verify_pass": (result.get("verification") or {}).get("verdict") == "pass",
        }
    elif name == "datetime":
        axes = spec.get("axes") or {}
        checks = {
            "status_ok": result.get("status") == "ok",
            "no_failures_limits": not result.get("failures") and not result.get("limits"),
            "chart_multiline": category == "multiline",
            "datetime_axis": (axes.get("x") or {}).get("scale") == "datetime",
            "verify_pass": (result.get("verification") or {}).get("verdict") == "pass",
        }
    elif name == "chinese_gbk":
        labels = spec.get("labels") or {}
        axes = spec.get("axes") or {}
        checks = {
            "status_ok": result.get("status") == "ok",
            "no_failures_limits": not result.get("failures") and not result.get("limits"),
            "chart_multiline": category == "multiline",
            "chinese_labels": "日期" in str((axes.get("x") or {}).get("label", "")) and "浓度" in str(
                (labels.get("y") or (axes.get("y") or {}).get("label", ""))),
            "verify_pass": (result.get("verification") or {}).get("verdict") == "pass",
        }
    elif name == "missing_column":
        checks = {
            "status_failed": result.get("status") == "failed",
            "requested_field_missing": "requested_field_missing" in codes_f and "requested_field_missing" in codes_l,
            "failure_structured": bool(result.get("failure", {}).get("code") == "requested_field_missing"),
            "figure_empty": result.get("figure") == {},
        }
    elif name == "cjk_font_missing":
        checks = {
            "status_partial": result.get("status") == "partial",
            "font_missing_failure": "font_missing" in codes_f,
            "cjk_font_missing_limit": "cjk_font_missing" in codes_l,
            "qc_failed_recorded": "qc_failed" in codes_f,
        }
    elif name == "export_failure":
        checks = {
            "status_partial": result.get("status") == "partial",
            "export_failed_failure": "export_failed" in codes_f,
            "export_partial_limit": "export_partial" in codes_l,
            "raster_still_present": bool((result.get("figure") or {}).get("raster")),
        }
    elif name == "traceability_mismatch":
        checks = {
            "status_partial": result.get("status") == "partial",
            "traceability_mismatch_failure": "traceability_mismatch" in codes_f,
            "traceability_mismatch_limit": "traceability_mismatch" in codes_l,
            "mapping_artifacts_present": bool(result.get("mapping") and result.get("annotation_sources")),
        }
    elif name == "permission_denied":
        checks = {
            "status_failed": result.get("status") == "failed",
            "permission_denied_code": "permission_denied" in codes_f and "permission_denied" in codes_l,
            "failure_structured": bool(result.get("failure", {}).get("code") == "permission_denied"),
            "figure_empty": result.get("figure") == {},
        }
    else:
        checks = {"known_scenario": False}
    return checks


def check_boundary_suite(runs: int = 3) -> dict:
    """Eight review boundaries plus permission denial, each repeated `runs` times.

    The report keeps the structured result (status/checks/verification/traceability),
    failures and limits for every repetition so a failure cannot hide behind a single
    boolean. Export failure uses the documented FIGURE_EXPORT_FAIL_FORMAT failpoint.
    Repetitions of the same fixture share its environment, so two repetitions run
    concurrently without changing what is asserted or how many runs are recorded.
    """
    import run_case as rc

    out_cases = {}
    fixtures = _boundary_fixtures()
    with tempfile.TemporaryDirectory(prefix="figure-boundary-") as tmp:
        root = Path(tmp)
        for name, item in fixtures.items():
            case_dir = root / name
            case_dir.mkdir(parents=True, exist_ok=True)
            data_path = case_dir / "data.csv"
            if item.get("encoding"):
                data_path.write_bytes(item["text"].encode(item["encoding"]))
            else:
                data_path.write_text(item["text"], encoding="utf-8")
            case = {"case_id": f"boundary_{name}", "data_path": "data.csv"}
            case.update(item.get("case") or {})
            case_path = case_dir / "case.json"
            case_path.write_text(json.dumps(case, ensure_ascii=False, indent=2), encoding="utf-8")
            saved_mode = data_path.stat().st_mode
            if "chmod" in item:
                data_path.chmod(item["chmod"])

            def one_boundary(index: int) -> dict:
                outdir = case_dir / f"out{index + 1}"
                with contextlib.redirect_stdout(io.StringIO()):
                    result = rc.run(case_path, None, None, outdir)
                spec_path = outdir / "work" / "figure_spec.json"
                spec = read_json(spec_path) if spec_path.exists() else {}
                assertions = _boundary_assertions(name, spec, result)
                summary = _result_summary(result)
                summary.update({"run": index + 1, "assertions": assertions,
                                "assertions_passed": all(assertions.values()),
                                "failed_assertions": [k for k, v in assertions.items() if not v]})
                return summary

            try:
                with _env_override(item.get("env") or {}):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        runs_out = list(pool.map(one_boundary, range(runs)))
            finally:
                if "chmod" in item:
                    data_path.chmod(saved_mode)
            stable = len({r["result"].get("status") for r in runs_out}) == 1
            stable = stable and len({tuple(r["failure_codes"]) for r in runs_out}) == 1
            stable = stable and len({tuple(r["limit_codes"]) for r in runs_out}) == 1
            out_cases[name] = {
                "runs_required": runs,
                "runs": runs_out,
                "all_runs_passed": all(r["assertions_passed"] for r in runs_out),
                "stable": stable,
                "status": sorted({r["result"]["status"] for r in runs_out}),
                "failure_codes": sorted({c for r in runs_out for c in r["failure_codes"]}),
                "limit_codes": sorted({c for r in runs_out for c in r["limit_codes"]}),
            }
    return {"cases": out_cases, "runs_per_case": runs,
            "pass": all(item["all_runs_passed"] and item["stable"] for item in out_cases.values())}


def check_tamper_rejection() -> dict:
    """Single data-point and single-category tampering in figure_mapping.json must be rejected."""
    import run_case as rc

    with tempfile.TemporaryDirectory(prefix="figure-tamper-") as tmp:
        tmp_path = Path(tmp)
        data_path = tmp_path / "tamper_case.csv"
        data_path.write_text("time,group,value (NTU)\n1,A,3.1\n2,A,3.5\n3,B,4.1\n4,B,4.4\n", encoding="utf-8")
        outdir = tmp_path / "out"
        with _env_override({}):
            with contextlib.redirect_stdout(io.StringIO()):
                baseline = rc.run(None, None, str(data_path), outdir)
        mapping_path = outdir / "figure_mapping.json"
        original = mapping_path.read_text(encoding="utf-8")
        mapping = json.loads(original)
        results = {}

        def verify_variant(label, mutated):
            mapping_path.write_text(json.dumps(mutated, ensure_ascii=False, indent=2), encoding="utf-8")
            verify_out = tmp_path / f"verify_{label}.json"
            code, out, err, _ = run_cmd([sys.executable, str(SCRIPTS / "verify_figure.py"), "--outdir", str(outdir),
                                         "--out", str(verify_out), "--strict"])
            payload = read_json(verify_out) if verify_out.exists() else {}
            overall = payload.get("overall") or {}
            hard = overall.get("hard_failed") or []
            failed_checks = [item.get("id") for item in (payload.get("checks") or []) if item.get("status") == "fail"]
            results[label] = {
                "returncode": code,
                "verdict": overall.get("verdict"),
                "hard_failed": hard,
                "failed_checks": failed_checks,
                "rejected": code == 1 and "independent_traceability_recompute" in hard,
            }

        value_tampered = json.loads(original)
        if value_tampered.get("series"):
            value_tampered["series"][0]["value"] = round(float(value_tampered["series"][0]["value"]) + 3.0, 6)
            value_tampered["series"][0]["recomputed"]["value"] = value_tampered["series"][0]["value"]
            value_tampered["series"][0]["matches"] = True
        verify_variant("single_data_point_value", value_tampered)

        category_tampered = json.loads(original)
        if category_tampered.get("series"):
            first = category_tampered["series"][0]
            first["series_id"] = str(first["series_id"]) + "_TAMPERED"
            first["levels"] = list(first.get("levels") or [])[:-1] + ["TAMPERED"]
        verify_variant("single_category_level", category_tampered)
        mapping_path.write_text(original, encoding="utf-8")
        results["baseline_status"] = baseline.get("status")
        results["pass"] = (baseline.get("status") == "ok"
                           and all(item["rejected"] for item in results.values()
                                   if isinstance(item, dict)))
        return results

def check_error_bar_suite() -> dict:
    """Grouped bars with replicates must carry SEM by default and SD when asked."""
    import run_case as rc

    grouped = ("dose,strain,zone (mm)\n"
               "low,WT,30.1\nlow,WT,31.2\nlow,WT,29.8\nlow,mutA,27.5\nlow,mutA,28.6\nlow,mutA,27.9\n"
               "mid,WT,38.2\nmid,WT,39.4\nmid,WT,37.8\nmid,mutA,34.1\nmid,mutA,35.3\nmid,mutA,34.7\n"
               "high,WT,42.5\nhigh,WT,43.1\nhigh,WT,41.9\nhigh,mutA,39.8\nhigh,mutA,40.4\nhigh,mutA,39.1\n")
    no_reps = ("dose,strain,zone (mm)\n"
               "low,WT,30.1\nlow,mutA,27.5\nmid,WT,38.2\nmid,mutA,34.1\n"
               "high,WT,42.5\nhigh,mutA,39.8\n")
    expected = {}
    for block in grouped.strip().splitlines()[1:]:
        dose, strain, text = block.split(",")
        expected.setdefault((dose, strain), []).append(float(text))

    def spread_stats(values):
        mean = sum(values) / len(values)
        var = sum((value - mean) ** 2 for value in values) / (len(values) - 1)
        sd = var ** 0.5
        return mean, sd, sd / (len(values) ** 0.5)

    variants = {
        "grouped_default": (grouped, None, "sem", "SEM"),
        "grouped_sd_task": (grouped, "请画分组柱状图，误差线使用 mean ± SD（标准差）。", "sd", "SD"),
        "grouped_no_replicates": (no_reps, None, None, None),
    }
    checks, all_ok = {}, True
    with tempfile.TemporaryDirectory(prefix="figure-errorbar-") as tmp:
        for label, (csv_text, task_text, want_kind, want_word) in variants.items():
            data_path = Path(tmp) / f"{label}.csv"
            data_path.write_text(csv_text, encoding="utf-8")
            task_path = None
            if task_text:
                task_path = Path(tmp) / f"{label}.md"
                task_path.write_text(task_text, encoding="utf-8")
            outdir = Path(tmp) / f"out_{label}"
            with _env_override({}):
                with contextlib.redirect_stdout(io.StringIO()):
                    result = rc.run(None, task_path, str(data_path), outdir)
            spec = read_json(outdir / "work" / "figure_spec.json")
            eb = spec.get("annotations", {}).get("error_bar")
            row_checks = {
                "status": result.get("status"),
                "chart": (result.get("checks") or {}).get("chart"),
                "qc_verdict": (result.get("checks") or {}).get("verdict"),
                "verification": (result.get("verification") or {}).get("verdict"),
                "kind": eb.get("kind") if eb else None,
                "definition": eb.get("definition") if eb else None,
            }
            ok = (row_checks["status"] == "ok" and row_checks["chart"] == "grouped_bar"
                  and row_checks["qc_verdict"] == "pass" and row_checks["verification"] == "pass")
            if want_kind is None:
                ok = ok and eb is None
            else:
                ok = ok and row_checks["kind"] == want_kind and want_word in (row_checks["definition"] or "")
                values_ok = bool(eb and len(eb.get("values") or []) == len(expected))
                for row in spec.get("summary") or []:
                    mean, sd, sem = spread_stats(expected[tuple(row["levels"])])
                    half = sd if want_kind == "sd" else sem
                    lo, hi = mean - half, mean + half
                    values_ok = values_ok and abs(row["centre"] - mean) <= 1e-5
                    values_ok = values_ok and abs(row["lower"] - lo) <= 1e-5 and abs(row["upper"] - hi) <= 1e-5
                ok = ok and values_ok
                row_checks["whiskers_match_definition"] = values_ok
            row_checks["pass"] = bool(ok)
            checks[label] = row_checks
            all_ok = all_ok and bool(ok)
    return {"pass": all_ok, "variants": checks}


def check_input_discovery() -> dict:
    """Data discovery, default runtime entry and field alias normalisation."""
    checks = {}

    def _run_cli(args: list[str], env_extra: dict | None = None) -> tuple[int, dict]:
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run([sys.executable, str(SCRIPTS / "run_case.py")] + args,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        return proc.returncode, proc

    csv_text = ("group,value\nA,1.2\nA,1.4\nA,1.1\n"
                "B,2.1\nB,2.3\nB,2.0\nC,3.0\nC,3.2\nC,2.9\n")
    with tempfile.TemporaryDirectory(prefix="figure-discovery-") as tmp:
        root = Path(tmp)

        # 1) arbitrary filename referenced by the dataset key, no --data
        case_a = root / "dataset_case"
        case_a.mkdir()
        (case_a / "dataset.csv").write_text(csv_text, encoding="utf-8")
        (case_a / "case.json").write_text(json.dumps(
            {"case_id": "dataset_key", "dataset": "dataset.csv"}), encoding="utf-8")
        out_a = root / "out_a"
        code, proc = _run_cli(["--case", str(case_a / "case.json"), "--outdir", str(out_a)])
        res_a = json.loads((out_a / "result.json").read_text(encoding="utf-8")) if (out_a / "result.json").exists() else {}
        checks["dataset_key_without_data_arg"] = {
            "pass": bool(code == 0 and res_a.get("status") == "ok" and res_a.get("figure", {}).get("raster")),
            "status": res_a.get("status"), "chart": (res_a.get("checks") or {}).get("chart"),
            "figure": res_a.get("figure"),
        }

        # 2) nested inputs/files objects and dictionary values, relative to case.json
        case_b = root / "nested_case"
        (case_b / "deep" / "table").mkdir(parents=True)
        (case_b / "deep" / "table" / "measures_2026.csv").write_text(csv_text, encoding="utf-8")
        (case_b / "case.json").write_text(json.dumps({
            "case_id": "nested_inputs",
            "inputs": {"measure": {"path": "deep/table/measures_2026.csv"}},
        }), encoding="utf-8")
        out_b = root / "out_b"
        code, proc = _run_cli(["--case", str(case_b / "case.json"), "--outdir", str(out_b)])
        res_b = json.loads((out_b / "result.json").read_text(encoding="utf-8")) if (out_b / "result.json").exists() else {}
        checks["nested_inputs_object_relative_path"] = {
            "pass": bool(code == 0 and res_b.get("status") == "ok" and res_b.get("figure", {}).get("raster")),
            "status": res_b.get("status"), "chart": (res_b.get("checks") or {}).get("chart"),
        }

        # 3) no data key at all: recursive scan skips contract/report/dictionary and finds the table
        case_c = root / "scan_case"
        (case_c / "raw" / "sub").mkdir(parents=True)
        (case_c / "raw" / "sub" / "observations_2026.csv").write_text(csv_text, encoding="utf-8")
        (case_c / "dictionary.txt").write_text("group: grouping label\nvalue: measured number\n", encoding="utf-8")
        (case_c / "contract.txt").write_text("value, note\nnot a data table, report only\n", encoding="utf-8")
        (case_c / "case.json").write_text(json.dumps({"case_id": "scan_only"}), encoding="utf-8")
        out_c = root / "out_c"
        code, proc = _run_cli(["--case", str(case_c / "case.json"), "--outdir", str(out_c)])
        res_c = json.loads((out_c / "result.json").read_text(encoding="utf-8")) if (out_c / "result.json").exists() else {}
        checks["recursive_scan_skips_non_data_files"] = {
            "pass": bool(code == 0 and res_c.get("status") == "ok" and res_c.get("figure", {}).get("raster")),
            "status": res_c.get("status"), "chart": (res_c.get("checks") or {}).get("chart"),
            "sources": res_c.get("sources"),
        }

        # 4) zero-argument default entry against a temporary /input + /app/output structure
        default_root = root / "runtime_input"
        default_out = root / "runtime_output"
        default_root.mkdir()
        (default_root / "dataset.csv").write_text(csv_text, encoding="utf-8")
        (default_root / "case.json").write_text(json.dumps(
            {"case_id": "default_entry", "dataset": "dataset.csv"}), encoding="utf-8")
        (default_root / "task.md").write_text("请依据数据生成统计图。\n", encoding="utf-8")
        env = {"FIGURE_DEFAULT_INPUT_ROOT": str(default_root),
               "FIGURE_DEFAULT_OUTPUT_DIR": str(default_out)}
        code, proc = _run_cli([], env)
        res_d = json.loads((default_out / "result.json").read_text(encoding="utf-8")) if (default_out / "result.json").exists() else {}
        checks["zero_argument_default_entry"] = {
            "pass": bool(code == 0 and res_d.get("status") == "ok" and res_d.get("figure", {}).get("raster")),
            "status": res_d.get("status"), "chart": (res_d.get("checks") or {}).get("chart"),
        }

        # 5) nested /input/input/case.json compatibility
        nested_root = root / "runtime_nested"
        (nested_root / "input").mkdir(parents=True)
        (nested_root / "input" / "case.json").write_text(json.dumps({"case_id": "nested_entry"}),
                                                         encoding="utf-8")
        (nested_root / "input" / "task.md").write_text("请依据数据生成统计图。\n", encoding="utf-8")
        (nested_root / "input" / "data.csv").write_text(csv_text, encoding="utf-8")
        nested_out = root / "runtime_nested_output"
        env_n = {"FIGURE_DEFAULT_INPUT_ROOT": str(nested_root),
                 "FIGURE_DEFAULT_OUTPUT_DIR": str(nested_out)}
        code, proc = _run_cli([], env_n)
        res_n = json.loads((nested_out / "result.json").read_text(encoding="utf-8")) if (nested_out / "result.json").exists() else {}
        checks["nested_default_input_folder"] = {
            "pass": bool(code == 0 and res_n.get("status") == "ok" and res_n.get("figure", {}).get("raster")),
            "status": res_n.get("status"), "chart": (res_n.get("checks") or {}).get("chart"),
        }

        # 6) x / y / group aliases from encoding, chart and fields blocks, task.md wins over case
        case_e = root / "alias_xy"
        case_e.mkdir()
        (case_e / "alias_xy.csv").write_text(
            "dose,response\n1,2.1\n2,3.9\n3,5.8\n4,8.2\n5,10.1\n6,12.0\n", encoding="utf-8")
        (case_e / "case.json").write_text(json.dumps({
            "case_id": "alias_xy",
            "encoding": {"x": {"field": "dose"}, "y": "response"},
        }), encoding="utf-8")
        out_e = root / "out_e"
        code, proc = _run_cli(["--case", str(case_e / "case.json"), "--outdir", str(out_e)])
        res_e = json.loads((out_e / "result.json").read_text(encoding="utf-8")) if (out_e / "result.json").exists() else {}
        spec_e = json.loads((out_e / "work" / "figure_spec.json").read_text(encoding="utf-8")) if (out_e / "work" / "figure_spec.json").exists() else {}
        checks["alias_x_y_from_encoding"] = {
            "pass": bool(code == 0 and res_e.get("status") == "ok"
                         and spec_e.get("structure", {}).get("roles", {}).get("y") == "response"
                         and spec_e.get("encoding", {}).get("x", {}).get("field") == "dose"
                         and (res_e.get("checks") or {}).get("chart") == "scatter"),
            "status": res_e.get("status"), "chart": (res_e.get("checks") or {}).get("chart"),
            "encoding_x": (spec_e.get("encoding") or {}).get("x", {}).get("field"),
            "roles": (spec_e.get("structure") or {}).get("roles"),
        }

        case_g = root / "alias_group"
        case_g.mkdir()
        (case_g / "alias_group.csv").write_text(csv_text, encoding="utf-8")
        (case_g / "case.json").write_text(json.dumps({
            "case_id": "alias_group",
            "chart": {"category": "group", "measure": "value"},
        }), encoding="utf-8")
        out_g = root / "out_g"
        code, proc = _run_cli(["--case", str(case_g / "case.json"), "--outdir", str(out_g)])
        res_g = json.loads((out_g / "result.json").read_text(encoding="utf-8")) if (out_g / "result.json").exists() else {}
        spec_g = json.loads((out_g / "work" / "figure_spec.json").read_text(encoding="utf-8")) if (out_g / "work" / "figure_spec.json").exists() else {}
        roles_g = (spec_g.get("structure") or {}).get("roles", {})
        checks["alias_group_from_chart"] = {
            "pass": bool(code == 0 and res_g.get("status") == "ok"
                         and roles_g.get("x") == "group" and roles_g.get("y") == "value"
                         and "group_field" in (roles_g.get("forced") or {})),
            "status": res_g.get("status"), "chart": (res_g.get("checks") or {}).get("chart"),
            "roles": roles_g,
        }

        case_t = root / "task_priority"
        case_t.mkdir()
        (case_t / "task_priority.csv").write_text(
            "dose,response\n1,2.1\n2,3.9\n3,5.8\n4,8.2\n5,10.1\n6,12.0\n", encoding="utf-8")
        (case_t / "case.json").write_text(json.dumps({
            "case_id": "task_priority", "fields": {"x": "response", "y": "dose"},
        }), encoding="utf-8")
        (case_t / "task.md").write_text("请作图。\nx: dose\ny: response\n", encoding="utf-8")
        out_t = root / "out_t"
        code, proc = _run_cli(["--case", str(case_t / "case.json"), "--task", str(case_t / "task.md"),
                               "--outdir", str(out_t)])
        res_t = json.loads((out_t / "result.json").read_text(encoding="utf-8")) if (out_t / "result.json").exists() else {}
        spec_t = json.loads((out_t / "work" / "figure_spec.json").read_text(encoding="utf-8")) if (out_t / "work" / "figure_spec.json").exists() else {}
        checks["task_md_field_priority"] = {
            "pass": bool(code == 0 and res_t.get("status") == "ok"
                         and spec_t.get("encoding", {}).get("x", {}).get("field") == "dose"
                         and (spec_t.get("structure") or {}).get("roles", {}).get("y") == "response"),
            "status": res_t.get("status"), "chart": (res_t.get("checks") or {}).get("chart"),
            "encoding_x": (spec_t.get("encoding") or {}).get("x", {}).get("field"),
        }

    return {"pass": all(item["pass"] for item in checks.values()), "checks": checks}


def check_round9_regressions() -> dict:
    """Round-9 probes: explicit axes stay bound, task.md auto-discovery, structured failures."""
    def run_cli(args: list[str]) -> tuple[int, dict, dict, dict, str]:
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run([sys.executable, str(SCRIPTS / "run_case.py")] + args,
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        return proc.returncode, proc

    checks = {}
    with tempfile.TemporaryDirectory(prefix="figure-round9-") as tmp:
        root = Path(tmp)
        jobs = {}

        def prepare(name, case_obj, csv_text, task_text=None, csv_name="data.csv", make_dirs=()):
            folder = root / name
            folder.mkdir(parents=True, exist_ok=True)
            for sub in make_dirs:
                (folder / sub).mkdir(parents=True, exist_ok=True)
            data_rel = case_obj.get("data_path") or case_obj.get("csv") or case_obj.get("dataset") \
                or (case_obj.get("inputs") or {}).get("table") or "data.csv"
            data_path = folder / data_rel
            data_path.parent.mkdir(parents=True, exist_ok=True)
            data_path.write_text(csv_text, encoding="utf-8")
            (folder / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False, indent=2), encoding="utf-8")
            if task_text is not None:
                (folder / "task.md").write_text(task_text, encoding="utf-8")
            out = root / f"out_{name}"
            jobs[name] = (["--case", str(folder / "case.json"), "--outdir", str(out)], out, folder)

        scatter_xy = "dose,response\n1,11.0\n2,13.2\n3,15.0\n4,16.8\n5,18.9\n6,20.4\n"
        metric_ab = "metric_a,metric_b\n" + "\n".join(f"{6.0 + i * 0.7:.1f},{3.0 + (i % 4) * 0.6:.1f}" for i in range(12)) + "\n"
        time_abc = "time_h,metric_a,metric_b\n" + "\n".join(
            f"{i * 0.5:.1f},{5.0 + i * 0.6:.1f},{2.0 + (i % 5) * 0.7:.1f}" for i in range(1, 13)) + "\n"
        arm_rows = ["dose,response,arm"]
        for di, dose in enumerate((1, 2)):
            for ai, arm in enumerate(("A", "B", "C")):
                for rep in range(2):
                    arm_rows.append(f"{dose},{10.0 + di * 2.5 + ai * 1.3 + rep * 0.4:.1f},{arm}")
        prepare("p3_aliases", {"case_id": "p3", "csv": "data.csv",
                               "chart": {"xvar": "metric_b"}, "encoding": {"yvar": "metric_a"}}, metric_ab)
        prepare("p4_task", {"case_id": "p4", "inputs": {"table": "data.csv"},
                            "encoding": {"xvar": "metric_a", "yvar": "metric_b"}},
                time_abc, task_text="# Figure task\n\nx轴为 time_h\ny轴为 metric_a\n")
        prepare("p1b_auto_task", {"case_id": "p1b", "data_path": "data.csv",
                                  "x_var": "wrong_x", "y_var": "wrong_y"},
                scatter_xy, task_text="x: dose\ny: response\n")
        prepare("p1c_scatter", {"case_id": "p1c", "data_path": "data.csv",
                                "x_var": "wrong_x", "y_var": "wrong_y"},
                scatter_xy.replace("dose,response", "dose_mg,response_pct"),
                task_text="x: dose_mg\ny: response_pct\n")
        prepare("p2b_encoding", {"case_id": "p2b", "data_path": "data.csv",
                                 "encoding": {"x": "dose", "y": "response"}}, scatter_xy)
        prepare("p2_group", {"case_id": "p2", "data_path": "nested/tables/study_obs.csv",
                             "encoding": {"x": "dose", "y": "response"}, "chart": {"group": "arm"}},
                "\n".join(arm_rows) + "\n")
        prepare("empty_task", {"case_id": "empty_task"}, "group,value\nA,1.0\nA,1.2\nB,2.1\nB,2.3\nC,3.0\nC,3.2\n",
                task_text="   \n")
        # p2 data lives under nested/tables although the case names that relative path
        (root / "p2_group" / "data.csv").unlink(missing_ok=True)
        (root / "p2_group" / "nested" / "tables" / "study_obs.csv").write_text(
            "\n".join(arm_rows) + "\n", encoding="utf-8")

        raw = {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {name: pool.submit(run_cli, cmd) for name, (cmd, _, _) in jobs.items()}
            for name, fut in futures.items():
                code, proc = fut.result()
                _, out, folder = jobs[name]
                res = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").exists() else {}
                spec = json.loads((out / "work" / "figure_spec.json").read_text(encoding="utf-8")) \
                    if (out / "work" / "figure_spec.json").exists() else {}
                ver = json.loads((out / "verification.json").read_text(encoding="utf-8")) \
                    if (out / "verification.json").exists() else {}
                raw[name] = (code, proc, res, spec, ver, out, folder)

        code, proc, res, spec, ver, out, folder = raw["p3_aliases"]
        enc = spec.get("encoding") or {}
        unused = spec.get("unused_columns") or res.get("unused_columns") or []
        checks["p3_aliases"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (enc.get("x") or {}).get("field") == "metric_b"
                         and (enc.get("y") or {}).get("field") == "metric_a"
                         and "metric_b" not in unused
                         and (ver.get("overall") or {}).get("verdict") == "pass"
                         and "StopIteration" not in json.dumps(res) + proc.stderr),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()}, "unused_columns": unused,
            "verification": (ver.get("overall") or {}).get("verdict"),
        }
        code, proc, res, spec, ver, out, folder = raw["p4_task"]
        enc = spec.get("encoding") or {}
        unused = spec.get("unused_columns") or res.get("unused_columns") or []
        checks["p4_task"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (enc.get("x") or {}).get("field") == "time_h"
                         and (enc.get("y") or {}).get("field") == "metric_a"
                         and "time_h" not in unused
                         and (ver.get("overall") or {}).get("verdict") == "pass"),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()}, "unused_columns": unused,
            "verification": (ver.get("overall") or {}).get("verdict"),
        }
        code, proc, res, spec, ver, out, folder = raw["p1b_auto_task"]
        enc = spec.get("encoding") or {}
        checks["p1b_auto_task"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (enc.get("x") or {}).get("field") == "dose"
                         and (enc.get("y") or {}).get("field") == "response"
                         and (ver.get("overall") or {}).get("verdict") == "pass"),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()},
            "resolved_fields": res.get("resolved_fields"), "warnings": res.get("warnings"),
        }
        code, proc, res, spec, ver, out, folder = raw["p1c_scatter"]
        enc = spec.get("encoding") or {}
        checks["p1c_scatter"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (spec.get("chart") or {}).get("type") == "scatter"
                         and (enc.get("x") or {}).get("field") == "dose_mg"
                         and (enc.get("y") or {}).get("field") == "response_pct"
                         and (ver.get("overall") or {}).get("verdict") == "pass"
                         and res.get("failure") is None
                         and "StopIteration" not in json.dumps(res) + proc.stderr),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()},
            "verification": (ver.get("overall") or {}).get("verdict"),
        }
        code, proc, res, spec, ver, out, folder = raw["p2b_encoding"]
        enc = spec.get("encoding") or {}
        checks["p2b_encoding"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (spec.get("chart") or {}).get("type") == "scatter"
                         and (enc.get("x") or {}).get("field") == "dose"
                         and (enc.get("y") or {}).get("field") == "response"
                         and (ver.get("overall") or {}).get("verdict") == "pass"),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()},
            "verification": (ver.get("overall") or {}).get("verdict"),
        }
        code, proc, res, spec, ver, out, folder = raw["p2_group"]
        enc = spec.get("encoding") or {}
        unused = spec.get("unused_columns") or res.get("unused_columns") or []
        checks["p2_group"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and (enc.get("x") or {}).get("field") == "dose"
                         and (enc.get("y") or {}).get("field") == "response"
                         and (enc.get("color") or {}).get("field") == "arm"
                         and "dose" not in unused and "arm" not in unused
                         and (ver.get("overall") or {}).get("verdict") == "pass"),
            "status": res.get("status"), "chart": spec.get("chart", {}).get("type"),
            "encoding": {k: (v or {}).get("field") for k, v in enc.items()},
            "unused_columns": unused, "reason": (spec.get("chart") or {}).get("reason"),
            "verification": (ver.get("overall") or {}).get("verdict"),
        }
        code, proc, res, spec, ver, out, folder = raw["empty_task"]
        warning_codes = [w.get("code") for w in res.get("warnings") or []]
        checks["empty_task_warning"] = {
            "pass": bool(code == 0 and res.get("status") == "ok"
                         and "task_empty" in warning_codes
                         and bool((res.get("figure") or {}).get("raster"))
                         and (ver.get("overall") or {}).get("verdict") == "pass"),
            "status": res.get("status"), "warning_codes": warning_codes,
            "chart": (res.get("checks") or {}).get("chart"),
        }
        # Verification must hard-fail when the spec encoding collapses x onto y even
        # though figure files and mapping are otherwise untouched.
        tamper_dir = root / "tamper_p3"
        shutil.copytree(raw["p3_aliases"][5], tamper_dir)
        spec_path = tamper_dir / "work" / "figure_spec.json"
        tampered = json.loads(spec_path.read_text(encoding="utf-8"))
        tampered["encoding"]["x"]["field"] = "metric_a"
        tampered["encoding"]["y"]["field"] = "metric_a"
        spec_path.write_text(json.dumps(tampered, ensure_ascii=False, indent=2), encoding="utf-8")
        verify_out = root / "tamper_verify.json"
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        vproc = subprocess.run([sys.executable, str(SCRIPTS / "verify_figure.py"), "--outdir", str(tamper_dir),
                                "--out", str(verify_out), "--strict"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", env=env)
        vpayload = read_json(verify_out) if verify_out.exists() else {}
        vfailed = [c.get("id") for c in vpayload.get("checks", []) if c.get("status") == "fail"]
        hard = (vpayload.get("overall") or {}).get("hard_failed") or []
        checks["tamper_spec_x_equals_y_rejected"] = {
            "pass": bool(vproc.returncode == 1 and "declared_field_consistency" in hard
                         and "declared_field_consistency" in vfailed),
            "returncode": vproc.returncode, "verdict": (vpayload.get("overall") or {}).get("verdict"),
            "failed_checks": vfailed, "hard_failed": hard,
        }
    return {"pass": all(item["pass"] for item in checks.values()), "cases": checks}


def run_case_series(meta: dict, runs_count: int) -> dict:
    data = CASES / meta["case"]
    case_id = data.stem.replace("case_", "")
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        if meta.get("transcode"):
            # same bytes, non-UTF-8 codec: proves the reader's fallback chain
            raw = data.read_text(encoding="utf-8")
            data = Path(tmp) / meta["case"]
            data.write_text(raw, encoding=meta["transcode"])
        for i in range(runs_count):
            work = Path(tmp) / f"run{i}"
            work.mkdir(parents=True, exist_ok=True)
            runs.append(one_run(data, case_id, work, meta["expect"]))
    hashes = {r.get("png_sha256") for r in runs}
    deterministic = len(hashes) == 1 and None not in hashes
    return {
        "case": meta["case"],
        "kind": meta["kind"],
        "transcoded_to": meta.get("transcode"),
        "expect": meta["expect"],
        "runs": runs,
        "all_runs_ok": all(r["ok"] for r in runs),
        "chart_stable": len({r.get("chart") for r in runs}) == 1,
        "deterministic": deterministic,
        "png_sha256": sorted(h for h in hashes if h),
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
        tempfile.mkdtemp(prefix="figure-selftest-")) / "test_report.json"
    before_files = [path for path in ROOT.rglob("*") if path.is_file()]
    before = {"files": len(before_files), "bytes": sum(path.stat().st_size for path in before_files)}

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda meta: run_case_series(meta, args.runs), CASES_META))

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
    boundary_suite = check_boundary_suite(runs=args.runs)
    tamper_rejection = check_tamper_rejection()
    error_bar_suite = check_error_bar_suite()
    input_discovery = check_input_discovery()
    round9_regressions = check_round9_regressions()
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
        "boundary_suite": boundary_suite,
        "tamper_rejection": tamper_rejection,
        "error_bar_suite": error_bar_suite,
        "input_discovery": input_discovery,
        "round9_regressions": round9_regressions,
        "results": results,
        "verdict": "pass" if (summary["cases_ok"] == summary["cases"] and
                              summary["deterministic_cases"] == summary["cases"] and
                              all(b["ok"] for b in branches.values()) and task_profile["pass"]
                              and input_validation["pass"] and vector_text_policy["pass"]
                              and boundary_suite["pass"] and tamper_rejection["pass"]
                              and error_bar_suite["pass"] and input_discovery["pass"]
                              and round9_regressions["pass"] and package_unchanged) else "fail",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(out_path, report)
    print(json.dumps({"ok": report["verdict"] == "pass", "summary": summary,
                      "package_unchanged": package_unchanged, "task_profile": task_profile["pass"],
                      "input_validation": input_validation["pass"],
                      "vector_text_policy": vector_text_policy["pass"],
                      "boundary_suite": boundary_suite["pass"],
                      "tamper_rejection": tamper_rejection["pass"],
                      "error_bar_suite": error_bar_suite["pass"],
                      "input_discovery": input_discovery["pass"],
                      "round9_regressions": round9_regressions["pass"],
                      "files": after["files"], "bytes": after["bytes"], "out": str(out_path)},
                     ensure_ascii=False))
    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())