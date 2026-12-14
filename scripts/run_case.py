"""End-to-end entry: one command from a case folder to a guarded result.json.

    python scripts/run_case.py --case /input/case.json --task /input/task.md \
        --data /input/data.csv --outdir /app/output

Steps: read case + task, build spec, render, audit, assemble result.json, then
validate it against output_contract with contract_guard. If any stage fails the
partial products stay on disk and result.json records why, so a failed run is
still inspectable instead of silently empty.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from theme import read_json, write_json  # noqa: E402


def _resolve(candidate: str | Path, base: Path | None) -> Path | None:
    """Resolve a case-relative path against the case file's own folder.

    A case.json that says "data.csv" means the file next to it, not the file in
    whatever directory the caller happened to run from; the platform mounts the
    case folder, so relative paths must follow the case, not the shell.
    """
    path = Path(candidate)
    if path.is_absolute():
        return path if path.exists() else None
    if base is not None and (base / path).exists():
        return base / path
    return path if path.exists() else None


def _pick_data(case: dict, explicit: str | None, base: Path | None = None) -> Path | None:
    if explicit:
        return Path(explicit)
    for key in ("data_path", "data", "input", "table", "file"):
        value = case.get(key)
        if isinstance(value, str):
            found = _resolve(value, base)
            if found is not None:
                return found
    for key in ("inputs", "files"):
        block = case.get(key)
        if isinstance(block, list):
            for item in block:
                candidate = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
                if candidate:
                    found = _resolve(candidate, base)
                    if found is not None:
                        return found
    return None


def _flags_from_task(task_text: str) -> dict:
    """Read the few switch-level hints that a task sheet may state in words."""
    flags = {"part_of_whole": False, "profile": None}
    if not task_text:
        return flags
    text = task_text.lower()
    if re.search(r"part[- ]to[- ]whole|占比|百分比构成|构成比", text):
        flags["part_of_whole"] = True
    for profile in ("single_column", "one_half_column", "double_column", "slide"):
        if profile in text:
            flags["profile"] = profile
    if re.search(r"double[- ]column|双栏|通栏", text):
        flags.setdefault("profile", "double_column")
    return flags


def run(case_path: Path | None, task_path: Path | None, data_path: str | None, outdir: Path) -> dict:
    outdir.mkdir(parents=True, exist_ok=True)
    workdir = outdir / "work"
    workdir.mkdir(exist_ok=True)
    # A rerun must not leave the previous chart's files behind: a stale PNG in the
    # output directory reads as a figure this run produced.
    figdir = outdir / "figures"
    if figdir.is_dir():
        for old in figdir.iterdir():
            if old.is_file() and old.suffix.lower() in (".png", ".pdf", ".svg"):
                old.unlink()
    started = time.time()
    case = read_json(case_path) if case_path and Path(case_path).exists() else {}
    task_text = Path(task_path).read_text(encoding="utf-8", errors="replace") if task_path and Path(
        task_path).exists() else ""
    case_id = str(case.get("case_id") or (data_path and Path(data_path).stem) or "case")
    data = _pick_data(case, data_path, Path(case_path).parent if case_path else None)
    anomalies: list[dict] = []

    if data is None or not Path(data).exists():
        result = {
            "case_id": case_id,
            "status": "failed",
            "stage": "input",
            "figure": None,
            "checks": {"qc": None, "verdict": "not_run"},
            "anomalies": [{"code": "data_not_found", "detail": "no readable data file in the case folder"}],
            "uncertainty": [],
        }
        write_json(outdir / "result.json", result)
        return result

    flags = _flags_from_task(task_text)
    profile = flags["profile"] or case.get("profile")
    spec_path = workdir / "figure_spec.json"
    cmd = [sys.executable, str(HERE / "figure_spec.py"), "--data", str(data), "--case-id", case_id,
           "--out", str(spec_path)]
    if profile:
        cmd += ["--profile", str(profile)]
    if flags["part_of_whole"]:
        cmd += ["--part-of-whole"]
    if case.get("value_field"):
        cmd += ["--value-field", str(case["value_field"])]
    if case.get("group_field"):
        cmd += ["--group-field", str(case["group_field"])]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        result = {
            "case_id": case_id,
            "status": "failed",
            "stage": "spec",
            "figure": None,
            "checks": {"qc": None, "verdict": "not_run"},
            "anomalies": [{"code": "spec_failed", "detail": (proc.stderr or proc.stdout)[-600:]}],
            "uncertainty": [],
        }
        write_json(outdir / "result.json", result)
        return result

    spec = read_json(spec_path)
    figdir = outdir / "figures"
    proc = subprocess.run([sys.executable, str(HERE / "render_figure.py"), "--spec", str(spec_path),
                           "--data", str(data), "--outdir", str(figdir)], capture_output=True, text=True,
                          encoding="utf-8")
    if proc.returncode != 0:
        result = {
            "case_id": case_id,
            "status": "failed",
            "stage": "render",
            "figure": None,
            "checks": {"qc": None, "verdict": "not_run"},
            "anomalies": [{"code": "render_failed", "detail": (proc.stderr or proc.stdout)[-600:]}],
            "uncertainty": [],
        }
        write_json(outdir / "result.json", result)
        return result

    files = sorted(figdir.glob(f"{case_id}_*"))
    png = next((p for p in files if p.suffix == ".png"), None)
    qc_path = workdir / "qc.json"
    subprocess.run([sys.executable, str(HERE / "qc.py"), "--spec", str(spec_path), "--data", str(data),
                    "--figure", str(png), "--out", str(qc_path), "--determinism"], capture_output=True, text=True,
                   encoding="utf-8")
    qc = read_json(qc_path) if qc_path.exists() else {}

    for check in qc.get("checks", []):
        if check["status"] == "fail":
            anomalies.append({"code": f"qc_{check['id']}", "detail": check["expected"],
                              "actual": str(check["actual"])[:300], "severity": check["severity"]})

    dropped = spec["structure"]["roles"].get("dropped_empty", [])
    if dropped:
        anomalies.append({"code": "empty_columns_dropped", "detail": dropped, "severity": "P2"})
    if spec["annotations"].get("missing_cells", {}).get("missing"):
        anomalies.append({"code": "missing_cells", "detail": spec["annotations"]["missing_cells"], "severity": "P2"})
    sig = spec["annotations"].get("significance") or {}
    untested = [p["a"] for p in sig.get("pairs", []) if p.get("untested")]
    if untested:
        anomalies.append({"code": "groups_not_tested", "levels": untested,
                          "detail": "n below the minimum, no significance test performed", "severity": "P1"})

    notes_path = outdir / "figure_notes.md"
    notes_path.write_text(_notes(case_id, spec, qc), encoding="utf-8")

    result = {
        "case_id": case_id,
        "status": "ok" if qc.get("verdict") == "pass" else "partial",
        "figure": {"vector": [str(p) for p in files if p.suffix in (".pdf", ".svg")],
                   "raster": str(png) if png else None,
                   "dpi": spec["export"]["dpi"],
                   "size_mm": [spec["export"]["width_mm"], spec["export"]["height_mm"]],
                   "sha256_png": hashlib.sha256(png.read_bytes()).hexdigest() if png else None},
        "spec": str(spec_path),
        "notes": str(notes_path),
        "code": {"spec": "scripts/figure_spec.py", "render": "scripts/render_figure.py", "qc": "scripts/qc.py"},
        "checks": {
            "qc": str(qc_path),
            "chart": qc.get("chart"),
            "checks_total": qc.get("checks_total"),
            "checks_passed": qc.get("checks_passed"),
            "checks_failed": qc.get("checks_failed", []),
            "verdict": qc.get("verdict", "unknown"),
        },
        "data": {"path": str(data), "sha256": hashlib.sha256(Path(data).read_bytes()).hexdigest(),
                 "rows_used": spec["source"]["rows_used"], "rows_read": spec["source"]["rows_read"]},
        "anomalies": anomalies,
        "uncertainty": _uncertainty(spec, qc),
        "elapsed_seconds": round(time.time() - started, 2),
        "reproduce": f"python scripts/run_case.py --data {data} --outdir {outdir}",
    }
    write_json(outdir / "result.json", result)

    guard_out = outdir / "guard_report.json"
    guard_cmd = [sys.executable, str(HERE / "contract_guard.py"), "--result", str(outdir / "result.json"),
                 "--out", str(guard_out), "--allow-default"]
    case_json = case_path or None
    if case_json and Path(case_json).exists():
        guard_cmd += ["--case", str(case_json)]
    subprocess.run(guard_cmd, capture_output=True, text=True, encoding="utf-8")
    if guard_out.exists():
        guard = read_json(guard_out)
        result["contract"] = {"ok": guard.get("ok"), "failures": [f["field"] for f in guard.get("failures", [])]}
        write_json(outdir / "result.json", result)
    return result


def _uncertainty(spec: dict, qc: dict) -> list[str]:
    items = []
    desc = spec["structure"]["descriptors"]
    if desc.get("rows_per_level_min", 0) < 3:
        items.append("at least one level has fewer than 3 observations; its dispersion is barely estimable")
    if spec["axes"]["y"]["scale"] == "log":
        items.append("log axis chosen by the span rule; confirm it is the intended scale for this quantity")
    if spec["chart"]["rule"] == "fallback":
        items.append("no rule matched cleanly; the fallback distribution view was used")
    if qc.get("verdict") != "pass":
        items.append("audit did not pass; the figure should not be submitted as-is")
    if not spec["source"]["columns_meta"]:
        items.append("column types were inferred; confirm units in the source dictionary")
    return items


def _notes(case_id: str, spec: dict, qc: dict) -> str:
    exp = spec["export"]
    lines = [
        f"# Figure notes — {case_id}",
        "",
        f"**Caption.** {spec['labels']['caption']}",
        "",
        f"**Chart.** {spec['chart']['type']} (rule `{spec['chart']['rule']}`): {spec['chart']['reason']}",
        "",
        f"**Export.** {exp['width_mm']} x {exp['height_mm']} mm, {exp['dpi']} dpi, formats "
        f"{', '.join(exp['formats'])}; text left as text, fonts embedded.",
        "",
        f"**Audit.** {qc.get('checks_passed')}/{qc.get('checks_total')} checks passed, verdict {qc.get('verdict')}.",
        "",
        "**Element map.**",
        "",
        "| Element | Source |",
        "| --- | --- |",
        f"| y values | `{spec['encoding']['y']['field']}` grouped as specified |",
        f"| x levels | `{spec['encoding']['x']['field']}` |",
    ]
    if spec["encoding"].get("color"):
        lines.append(f"| colour | `{spec['encoding']['color']['field']}` |")
    if spec["annotations"].get("error_bar"):
        lines.append(f"| whiskers | {spec['annotations']['error_bar']['definition']} |")
    sig = spec["annotations"].get("significance")
    if sig and sig.get("enabled"):
        lines.append(f"| letters | {sig['correction']}, control = {sig['control']} |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="one case, start to finish")
    ap.add_argument("--case", default=None, help="case.json")
    ap.add_argument("--task", default=None, help="task.md")
    ap.add_argument("--data", default=None, help="data file (overrides case.json)")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--strict-exit", action="store_true",
                    help="return 1 when status is not ok (CI use); the platform path returns 0")
    args = ap.parse_args(argv)
    result = run(Path(args.case) if args.case else None, Path(args.task) if args.task else None,
                 args.data, Path(args.outdir))
    print(json.dumps({"ok": result["status"] == "ok", "status": result["status"],
                      "figure": result.get("figure"), "checks": result.get("checks"),
                      "anomalies": len(result.get("anomalies", []))}, ensure_ascii=False))
    # The platform reads result.json, so a non-zero code there only risks losing a
    # scoreable run. Keep 0 by default; CI can ask for the strict convention.
    if not args.strict_exit:
        return 0
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())