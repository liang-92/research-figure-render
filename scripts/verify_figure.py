"""Independent verification of a finished figure output directory.

This verifier reads only the files on disk (result.json, figure_spec.json,
qc.json, figure_mapping.json, annotation_sources.json and the exported
PDF/SVG/PNG) and re-derives the checks it can without trusting the renderer.
It writes verification.json and exits non-zero only with --strict when a
blocking check fails. SVG text diagnostics are reported as warnings and keep
the same non-blocking semantics as scripts/qc.py.

    python scripts/verify_figure.py --outdir out
    python scripts/verify_figure.py --outdir out --out out/verification.json --strict
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from theme import read_json, write_json


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check(cid: str, status: str, detail: dict, blocking: bool = True) -> dict:
    return {"id": cid, "status": status, "blocking": blocking, "detail": detail}


def _file_entry(path: Path | None) -> dict | None:
    if path is None or not path.exists():
        return None
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": _sha(path)}


def _recompute_traceability(spec: dict, result: dict, mapping: dict, annotations: dict) -> dict:
    """Independently re-derive mapping/annotation numbers and categories from source data.

    The verifier does not trust the stored `matches` booleans: it reloads the
    source table, filters by the recorded levels and recomputes centres, spreads,
    sample sizes and category sets. A single tampered data point or level fails.
    """
    issues: list[dict] = []
    source_path = (result.get("data") or {}).get("path") or spec.get("source", {}).get("path")
    if not source_path or not Path(source_path).exists():
        return {"available": False, "ok": None, "issues": [],
                "note": "source data unavailable; independent recomputation skipped"}
    try:
        import numpy as np
        import pandas as pd
        from figure_spec import infer_types, natural_sort, normalise_headers, read_table
        from theme import load_rules

        rules = load_rules()
        frame, _ = read_table(Path(source_path))
        frame, meta = normalise_headers(frame, rules["field_conventions"])
        frame, meta = infer_types(frame, meta, rules["field_conventions"])
        actual_sha = _sha(Path(source_path))
        expected_sha = spec.get("source", {}).get("sha256")
        if actual_sha != expected_sha or actual_sha != (result.get("data") or {}).get("sha256"):
            issues.append({"check": "source_sha256", "expected": expected_sha, "actual": actual_sha})

        chart = (spec.get("chart") or {}).get("type")
        y = (spec.get("encoding") or {}).get("y", {}).get("field")
        x = (spec.get("encoding") or {}).get("x", {}).get("field")
        color = (spec.get("encoding") or {}).get("color")
        if y not in frame.columns:
            issues.append({"check": "y_column_missing", "field": y})
            return {"available": True, "ok": False, "issues": issues}
        if color and color.get("field") in frame.columns and color.get("type") == "nominal":
            observed_levels = natural_sort(frame[color["field"]].dropna())
            declared_levels = [str(v) for v in (color.get("levels") or [])]
            if observed_levels != declared_levels:
                issues.append({"check": "colour_levels", "expected": observed_levels,
                               "actual": declared_levels})

        def mask_for(fields, levels):
            mask = pd.Series(True, index=frame.index)
            for field, level in zip(fields, levels):
                column = frame[field]
                if pd.api.types.is_datetime64_any_dtype(column):
                    mask &= column.dt.strftime("%Y-%m-%d %H:%M:%S") == str(level)
                else:
                    mask &= column.astype(str) == str(level)
            return mask

        keys = []
        panel = spec.get("panel") or {}
        if panel.get("mode") != "single" and panel.get("by"):
            keys.append(panel["by"])
        if chart in ("heatmap", "heatmap_time"):
            keys.extend([spec.get("axes", {}).get("y", {}).get("field"),
                         spec.get("axes", {}).get("x", {}).get("field")])
        else:
            if x:
                keys.append(x)
            if color and color.get("type") == "nominal" and chart in ("grouped_bar", "multiline", "line"):
                keys.append(color["field"])
        keys = [key for key in keys if key]

        expected_ids = set()
        for row in spec.get("summary") or []:
            expected_ids.add("/".join(str(v) for v in row.get("levels", [])))
        series = mapping.get("series") or []
        mapping_ids = {str(item.get("series_id")) for item in series}
        if expected_ids and chart not in ("scatter", "scatter_colour", "histogram") and mapping_ids != expected_ids:
            issues.append({"check": "series_ids", "expected": sorted(expected_ids),
                           "actual": sorted(mapping_ids)})
        for item in series:
            sid = item.get("series_id")
            levels = item.get("levels") or []
            aggregation = item.get("aggregation")
            if aggregation in ("mean", "median"):
                fields = keys[:len(levels)]
                if len(fields) != len(levels) or any(f not in frame.columns for f in fields):
                    issues.append({"check": "series_filter", "series_id": sid, "levels": levels,
                                   "fields": fields})
                    continue
                values = frame.loc[mask_for(fields, levels), y].dropna().to_numpy(dtype=float)
                if aggregation == "mean":
                    centre = float(np.mean(values))
                    denom = np.sqrt(values.size) if (item.get("dispersion") or "sem") == "sem" else 1.0
                    spread = float(np.std(values, ddof=1) / denom) if values.size > 1 else 0.0
                    lower, upper = centre - spread, centre + spread
                else:
                    centre = float(np.median(values))
                    lower, upper = (float(v) for v in np.percentile(values, [25, 75]))
                tol = max(1e-6, abs(centre) * 1e-6)
                if (int(values.size) != int(item.get("n") or -1)
                        or abs(centre - float(item.get("value", float("nan")))) > tol
                        or abs(lower - float(item.get("lower", float("nan")))) > max(tol, abs(lower) * 1e-6)
                        or abs(upper - float(item.get("upper", float("nan")))) > max(tol, abs(upper) * 1e-6)):
                    issues.append({"check": "series_value", "series_id": sid,
                                   "expected": {"n": int(values.size), "value": round(centre, 6),
                                                "lower": round(lower, 6), "upper": round(upper, 6)},
                                   "actual": {k: item.get(k) for k in ("n", "value", "lower", "upper")}})
            elif aggregation == "identity" and chart in ("scatter", "scatter_colour"):
                if sid != "all" and color and color.get("field") in frame.columns:
                    count = int((frame[color["field"]].astype(str) == str(sid)).sum())
                else:
                    count = int(len(frame.dropna(subset=[y])))
                if count != int(item.get("n") or -1):
                    issues.append({"check": "identity_count", "series_id": sid,
                                   "expected": count, "actual": item.get("n")})
        for ann in annotations.get("annotations") or []:
            if not ann.get("matches"):
                issues.append({"check": "annotation_flag", "id": ann.get("id")})
            if ann.get("kind") == "error_bar":
                label = str(ann.get("label") or "")
                series_row = next((s for s in series if str(s.get("series_id")) == label), None)
                if series_row is None:
                    issues.append({"check": "annotation_series_missing", "id": ann.get("id"), "label": label})
                else:
                    value = ann.get("value") or {}
                    for field in ("lower", "upper", "n"):
                        if value.get(field) != series_row.get(field):
                            issues.append({"check": "annotation_value", "id": ann.get("id"),
                                           "field": field, "expected": series_row.get(field),
                                           "actual": value.get(field)})
    except Exception as exc:  # noqa: BLE001
        issues.append({"check": "recompute_exception", "error": f"{type(exc).__name__}: {exc}"})
    return {"available": True, "ok": not issues, "issues": issues}


def verify(outdir: Path) -> dict:
    outdir = Path(outdir)
    work = outdir / "work"
    result_path = outdir / "result.json"
    spec_path = work / "figure_spec.json"
    qc_path = work / "qc.json"
    mapping_path = outdir / "figure_mapping.json"
    annotation_path = outdir / "annotation_sources.json"
    notes_path = outdir / "figure_notes.md"

    checks: list[dict] = []
    warnings: list[dict] = []
    result = read_json(result_path) if result_path.exists() else {}
    spec = read_json(spec_path) if spec_path.exists() else {}
    qc = read_json(qc_path) if qc_path.exists() else {}
    mapping = read_json(mapping_path) if mapping_path.exists() else {}
    annotations = read_json(annotation_path) if annotation_path.exists() else {}

    required_result = ["case_id", "status", "figure", "checks", "anomalies", "uncertainty",
                       "sources", "change_records"]
    missing_result = [key for key in required_result if key not in result]
    checks.append(_check("result_contract", "pass" if result and not missing_result else "fail",
                         {"path": result_path.name if result_path.exists() else None,
                          "status": result.get("status"), "missing_fields": missing_result}))
    checks.append(_check("spec_contract",
                         "pass" if spec.get("chart", {}).get("rule")
                         and spec.get("encoding", {}).get("x") is not None
                         and spec.get("encoding", {}).get("y") is not None
                         and spec.get("export", {}).get("dpi") else "fail",
                         {"path": spec_path.name if spec_path.exists() else None,
                          "chart": spec.get("chart"), "encoding": spec.get("encoding"),
                          "export": spec.get("export"), "annotations_present": sorted(spec.get("annotations", {}))}))

    # 2b declared field consistency: the emitted encoding must use the fields the
    # case/task declared, with distinct x and y when two different fields were named.
    roles_block = (spec.get("structure") or {}).get("roles") or {}
    forced = roles_block.get("forced") or {}
    encoding_block = spec.get("encoding") or {}
    enc_x = (encoding_block.get("x") or {}).get("field")
    enc_y = (encoding_block.get("y") or {}).get("field")
    used = {enc_x, enc_y}
    for key in ("color", "row"):
        field = (encoding_block.get(key) or {}).get("field")
        if field:
            used.add(field)
    if (spec.get("panel") or {}).get("by"):
        used.add(spec["panel"]["by"])
    if (roles_block.get("facet") or None):
        used.add(roles_block["facet"])
    issues = []
    if enc_x and enc_y and enc_x == enc_y:
        issues.append({"reason": "encoding_x_equals_encoding_y", "x": enc_x, "y": enc_y})
    if forced.get("x_field") and enc_x != forced.get("x_field"):
        issues.append({"reason": "declared_x_field_not_used_as_x", "declared": forced.get("x_field"),
                       "encoding_x": enc_x})
    if forced.get("y_field") and enc_y != forced.get("y_field"):
        issues.append({"reason": "declared_y_field_not_used_as_y", "declared": forced.get("y_field"),
                       "encoding_y": enc_y})
    elif not forced.get("y_field") and forced.get("value_field") and enc_y != forced.get("value_field"):
        issues.append({"reason": "declared_value_field_not_used_as_y", "declared": forced.get("value_field"),
                       "encoding_y": enc_y})
    group_declared = forced.get("group_field")
    if group_declared:
        if forced.get("x_field") and forced.get("x_field") != group_declared:
            other_roles = set()
            for key in ("color", "row"):
                field = (encoding_block.get(key) or {}).get("field")
                if field:
                    other_roles.add(field)
            if (spec.get("panel") or {}).get("by"):
                other_roles.add(spec["panel"]["by"])
            if group_declared not in other_roles and group_declared != enc_y:
                issues.append({"reason": "declared_group_field_not_used", "declared": group_declared,
                               "encoded_fields": sorted(v for v in used if v)})
        elif group_declared not in used:
            issues.append({"reason": "declared_group_field_not_used", "declared": group_declared,
                           "encoded_fields": sorted(v for v in used if v)})
    checks.append(_check("declared_field_consistency", "pass" if not issues else "fail",
                         {"issues": issues, "declared": forced,
                          "encoding": {"x": enc_x, "y": enc_y, "color": (encoding_block.get("color") or {}).get("field")},
                          "used_fields": sorted(v for v in used if v)}))

    figure = result.get("figure") or {}
    vector_paths = [Path(item) for item in (figure.get("vector") or [])]
    raster_path = Path(figure["raster"]) if figure.get("raster") else None
    pdf_path = next((path for path in vector_paths if path.suffix.lower() == ".pdf"), None)
    svg_path = next((path for path in vector_paths if path.suffix.lower() == ".svg"), None)
    if pdf_path is None and spec.get("case_id"):
        pdf_path = next((outdir / "figures").glob("*.pdf"), None)
    if svg_path is None and spec.get("case_id"):
        svg_path = next((outdir / "figures").glob("*.svg"), None)
    if raster_path is None and spec.get("case_id"):
        raster_path = next((outdir / "figures").glob("*.png"), None)

    artifacts = {"pdf": _file_entry(pdf_path), "svg": _file_entry(svg_path),
                 "png": _file_entry(raster_path), "spec": _file_entry(spec_path),
                 "qc": _file_entry(qc_path), "mapping": _file_entry(mapping_path),
                 "annotations": _file_entry(annotation_path), "notes": _file_entry(notes_path),
                 "result": _file_entry(result_path)}
    files_ok = all(path is not None and path.exists() and path.stat().st_size > 0
                   for path in (pdf_path, svg_path, raster_path))
    checks.append(_check("figure_files", "pass" if files_ok else "fail",
                         {name: entry for name, entry in artifacts.items()
                          if name in ("pdf", "svg", "png")}))
    png_hash = hashlib.sha256(raster_path.read_bytes()).hexdigest() if raster_path and raster_path.exists() else None
    checks.append(_check("png_hash_matches_result",
                         "pass" if png_hash and figure.get("sha256_png") == png_hash else "fail",
                         {"result_sha256_png": figure.get("sha256_png"), "actual_sha256_png": png_hash}))

    pdf_detail = {"present": bool(pdf_path and pdf_path.exists())}
    pdf_ok = False
    if pdf_path and pdf_path.exists():
        blob = pdf_path.read_bytes()
        subtypes = sorted({m.decode() for m in re.findall(rb"/Subtype\s*/(\w+)", blob)})
        base_fonts = sorted({m.decode() for m in re.findall(rb"/BaseFont\s*/([^\s/]+)", blob)})
        embedded = bool(set(subtypes) & {"Type0", "TrueType", "Type42", "CIDFontType2"})
        pdf_ok = b"/Type3" not in blob and b"/Font" in blob and embedded
        pdf_detail.update({"type3": b"/Type3" in blob, "has_font_object": b"/Font" in blob,
                           "font_subtypes": subtypes, "embedded": embedded,
                           "base_fonts": base_fonts})
    checks.append(_check("pdf_vector_text", "pass" if pdf_ok else "fail", pdf_detail))

    svg_detail = {"present": bool(svg_path and svg_path.exists())}
    svg_text = svg_path.read_text(encoding="utf-8", errors="replace") if svg_path and svg_path.exists() else ""
    if svg_detail["present"]:
        text_nodes = svg_text.count("<text")
        font_family = svg_text.count("font-family")
        svg_detail.update({"text_nodes": text_nodes, "font_family": font_family,
                           "diagnostic_only": True})
        if text_nodes == 0:
            warnings.append({"code": "svg_text_missing", "blocking": False,
                             "detail": "SVG has no <text> nodes; non-blocking diagnostic"})
        if font_family == 0:
            warnings.append({"code": "svg_font_family_missing", "blocking": False,
                             "detail": "SVG has no font-family; non-blocking diagnostic"})
    checks.append(_check("svg_text_diagnostic", "pass" if svg_detail["present"] else "fail",
                         svg_detail, blocking=False))

    raster_detail: dict = {"present": bool(raster_path and raster_path.exists())}
    raster_ok = False
    if raster_path and raster_path.exists():
        try:
            from PIL import Image
            with Image.open(raster_path) as image:
                width, height = image.size
                dpi_meta = image.info.get("dpi")
        except Exception as exc:  # pragma: no cover - damaged raster
            raster_detail["error"] = f"{type(exc).__name__}: {exc}"
            dpi_meta = None
            width = height = None
        export = spec.get("export") or {}
        want_w = round(float(export.get("width_mm", 0)) / 25.4 * float(export.get("dpi", 0)))
        want_h = round(float(export.get("height_mm", 0)) / 25.4 * float(export.get("dpi", 0)))
        dpi_ok = False
        if dpi_meta:
            dpi_values = (dpi_meta, dpi_meta) if isinstance(dpi_meta, (int, float)) else tuple(dpi_meta)[:2]
            dpi_ok = all(abs(float(value) - float(export.get("dpi", 0))) <= 2 for value in dpi_values)
        size_ok = width is not None and abs(width - want_w) <= 2 and abs(height - want_h) <= 2
        raster_ok = bool(size_ok and (dpi_ok or dpi_meta is None))
        raster_detail.update({"pixel": [width, height], "expected_pixel": [want_w, want_h],
                              "dpi_meta": list(dpi_meta) if isinstance(dpi_meta, (tuple, list)) else dpi_meta,
                              "declared_dpi": export.get("dpi"), "dpi_ok": dpi_ok,
                              "size_ok": size_ok})
    checks.append(_check("raster_dpi_and_size", "pass" if raster_ok else "fail", raster_detail))

    qc_checks = qc.get("checks") or []
    qc_failed_actual = [item.get("id") for item in qc_checks if item.get("status") == "fail"]
    result_checks = result.get("checks") or {}
    qc_consistent = (qc_path.exists()
                     and qc.get("verdict") == result_checks.get("verdict")
                     and qc.get("checks_total") == len(qc_checks)
                     and result_checks.get("checks_failed", []) == qc_failed_actual
                     and result_checks.get("checks_summary") == qc.get("checks_summary"))
    if result.get("status") == "ok" and qc.get("verdict") != "pass":
        qc_consistent = False
    checks.append(_check("qc_alignment", "pass" if qc_consistent else "fail",
                         {"qc_verdict": qc.get("verdict"), "result_verdict": result_checks.get("verdict"),
                          "checks_total": len(qc_checks), "checks_failed": qc_failed_actual,
                          "result_summary": result_checks.get("checks_summary")}))

    series = mapping.get("series") or []
    annotation_rows = annotations.get("annotations") or []
    trace = result.get("traceability") or {}
    mapping_ok = mapping_path.exists() and bool(series) and len(series) == trace.get("series_count")
    annotation_ok = annotation_path.exists() and annotation_rows is not None \
        and len(annotation_rows) == trace.get("annotation_count")
    trace_detail = {"mapping_series": len(series), "annotation_count": len(annotation_rows),
                    "mapping_all_match": mapping.get("verification", {}).get("all_match"),
                    "annotations_all_match": annotations.get("verification", {}).get("all_match"),
                    "result_traceability": trace,
                    "chart_rule": spec.get("chart", {}).get("rule"),
                    "column_roles": mapping.get("column_roles")}
    checks.append(_check("traceability_tables", "pass" if mapping_ok and annotation_ok else "fail",
                         trace_detail))
    independent_trace = _recompute_traceability(spec, result, mapping, annotations)
    if independent_trace.get("available"):
        checks.append(_check("independent_traceability_recompute",
                             "pass" if independent_trace.get("ok") else "fail",
                             independent_trace))
    else:
        warnings.append({"code": "traceability_not_recomputed", "blocking": False,
                         "detail": independent_trace.get("note")})
    if not (mapping.get("verification", {}).get("all_match") is True
            and annotations.get("verification", {}).get("all_match") is True):
        checks.append(_check("traceability_flags", "fail",
                             {"mapping_all_match": mapping.get("verification", {}).get("all_match"),
                              "annotations_all_match": annotations.get("verification", {}).get("all_match")}))

    check_by_id = {item.get("id"): item for item in qc_checks}
    font_check = check_by_id.get("fonts", {})
    colour_check = check_by_id.get("colour_safety", {})
    legibility_check = check_by_id.get("category_legibility", {})
    checks.append(_check("font_policy", "pass" if font_check.get("status") in ("pass", "na") else "fail",
                         {"qc_status": font_check.get("status"), "qc_actual": font_check.get("actual"),
                          "pdf_base_fonts": pdf_detail.get("base_fonts"),
                          "svg_font_family": svg_detail.get("font_family")}))
    checks.append(_check("colour_policy", "pass" if colour_check.get("status") in ("pass", "na") else "fail",
                         {"qc_status": colour_check.get("status"), "qc_actual": colour_check.get("actual")}))
    checks.append(_check("label_legibility", "pass" if legibility_check.get("status") in ("pass", "na") else "fail",
                         {"qc_status": legibility_check.get("status"),
                          "qc_actual": legibility_check.get("actual")}))
    checks.append(_check("figure_notes", "pass" if notes_path.exists() and notes_path.stat().st_size > 0 else "fail",
                         {"path": notes_path.name if notes_path.exists() else None,
                          "has_mapping_section": notes_path.exists()
                          and "Element map" in notes_path.read_text(encoding="utf-8", errors="replace")}))

    source = spec.get("source") or {}
    data_path = Path(result.get("data", {}).get("path", "")) if result.get("data", {}).get("path") else None
    if data_path and data_path.exists():
        source_actual = _sha(data_path)
        source_ok = source_actual == source.get("sha256") and source_actual == result.get("data", {}).get("sha256")
        source_detail = {"present": True, "expected": source.get("sha256"), "actual": source_actual}
        checks.append(_check("source_data_hash", "pass" if source_ok else "fail", source_detail))
    else:
        warnings.append({"code": "source_data_unavailable", "blocking": False,
                         "detail": "source data path is not present beside this output; hash not re-read"})
        checks.append(_check("source_data_hash", "na",
                             {"present": False, "expected": source.get("sha256")}, blocking=False))

    hard_failed = [item["id"] for item in checks if item["status"] == "fail" and item["blocking"]]
    nonblocking_failed = [item["id"] for item in checks if item["status"] == "fail" and not item["blocking"]]
    if nonblocking_failed:
        warnings.append({"code": "nonblocking_checks_failed", "blocking": False,
                         "detail": nonblocking_failed})
    if not checks:
        hard_failed.append("no_checks")
    return {
        "schema_version": "1.0",
        "case_id": result.get("case_id") or spec.get("case_id"),
        "overall": {"verdict": "pass" if not hard_failed and not nonblocking_failed else "fail",
                    "hard_failed": hard_failed, "nonblocking_failed": nonblocking_failed,
                    "warnings": warnings},
        "checks": checks,
        "artifacts": artifacts,
        "figure": {"chart": spec.get("chart", {}).get("type"),
                   "chart_rule": spec.get("chart", {}).get("rule"),
                   "dpi": raster_detail.get("declared_dpi"),
                   "pixel": raster_detail.get("pixel"),
                   "pdf": pdf_detail, "svg": svg_detail},
        "qc": {"verdict": qc.get("verdict"), "checks_total": len(qc_checks),
               "checks_passed": qc.get("checks_passed"), "checks_failed": qc_failed_actual,
               "checks_summary": qc.get("checks_summary"),
               "warnings": qc.get("warnings", []), "audit": qc.get("audit", {})},
        "traceability": trace_detail,
        "source_data": {"sha256": source.get("sha256"), "rows_read": source.get("rows_read"),
                        "rows_used": source.get("rows_used")},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="independently verify a rendered figure output directory")
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--out", default=None)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    outdir = Path(args.outdir)
    report = verify(outdir)
    target = Path(args.out) if args.out else outdir / "verification.json"
    write_json(target, report)
    print(json.dumps({"ok": report["overall"]["verdict"] == "pass",
                      "verdict": report["overall"]["verdict"],
                      "hard_failed": report["overall"]["hard_failed"],
                      "warnings": [item["code"] for item in report["overall"]["warnings"]],
                      "out": str(target)}, ensure_ascii=False))
    return 0 if (not args.strict or report["overall"]["verdict"] == "pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())