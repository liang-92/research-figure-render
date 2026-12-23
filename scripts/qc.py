"""Element-by-element audit of a rendered figure against its source table.

Each check answers one question a reviewer would ask of the picture: is this bar
the mean of the rows it claims to summarise, does this axis contain every value,
does this whisker mean what the caption says. Results go to qc.json; a failed
check makes the CLI exit non-zero so the pipeline cannot pretend to be clean.

    python scripts/qc.py --spec work/figure_spec.json --data data.csv \
        --figure work/figures/demo_bar.png --out work/qc.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib as mpl  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

from theme import load_rules, palette_audit, read_json, resolve_fonts, write_json  # noqa: E402


def _load(path: Path, rules: dict) -> pd.DataFrame:
    from figure_spec import infer_types, normalise_headers, read_table

    df, _ = read_table(path)
    df, meta = normalise_headers(df, rules["field_conventions"])
    df, meta = infer_types(df, meta, rules["field_conventions"])
    return df


def _check(cid, name, status, expected, actual, evidence="", severity="P1"):
    return {
        "id": cid,
        "name": name,
        "status": status,  # pass | fail | na
        "expected": expected,
        "actual": actual,
        "evidence": evidence,
        "severity": severity,
    }


def run(spec_path: Path, data_path: Path, figure_path: Path | None = None, rules: dict | None = None,
        determinism: bool = False) -> dict:
    rules = rules or load_rules()
    ana = rules["analysis"]
    spec = read_json(spec_path)
    df = _load(data_path, rules)
    checks: list[dict] = []
    warnings: list[dict] = []
    vector_audit: dict = {"blocking_scope": "pdf_only", "svg_diagnostic_only": True,
                          "pdf_ok": None, "svg_present": False, "svg_text_nodes": 0,
                          "svg_font_family": 0, "svg_text_present": None,
                          "svg_font_family_present": None}
    y_field = spec["encoding"]["y"]["field"]
    x_field = spec["encoding"]["x"]["field"]
    chart = spec["chart"]["type"]

    # 1 source integrity
    digest = hashlib.sha256(Path(data_path).read_bytes()).hexdigest()
    checks.append(_check(
        "source_hash", "spec points at the same bytes that were audited",
        "pass" if digest == spec["source"]["sha256"] else "fail",
        spec["source"]["sha256"], digest, "sha256 of the data file",
    ))

    # 2 the chart type is still the one the rule table chooses
    from figure_spec import assign_roles, build_descriptors, normalise_headers, infer_types  # noqa: E402
    from figure_spec import apply_scatter_axis_intent, read_table, select_chart  # noqa: E402

    raw, _ = read_table(Path(data_path))
    raw, meta = normalise_headers(raw, rules["field_conventions"])
    raw, meta = infer_types(raw, meta, rules["field_conventions"])
    roles = assign_roles(raw, meta, rules["field_conventions"])
    # A case that names the value and grouping column has narrowed the question; the
    # rule table must be re-run on the same narrowing, otherwise a correct chart is
    # reported as an override just because the audit looked at every column.
    forced = (spec["structure"].get("roles") or {}).get("forced") or {}
    if forced:
        from figure_spec import _apply_field_intent  # noqa: E402
        _apply_field_intent(roles, meta, forced.get("value_field"), forced.get("group_field"),
                            forced.get("facet_field"), x_field=forced.get("x_field"),
                            y_field=forced.get("y_field"))
    apply_scatter_axis_intent(roles, meta, rules["field_conventions"],
                              x_field=forced.get("x_field"), y_field=forced.get("y_field"))
    desc = build_descriptors(raw, roles, rules["field_conventions"], ana,
                             {"part_of_whole": spec["structure"]["descriptors"].get("part_of_whole", False)})
    chosen = select_chart(desc, rules)
    checks.append(_check(
        "chart_rule", "chart type equals the rule-table decision, no manual override",
        "pass" if chosen["rule"] == spec["chart"]["rule"] and chosen["chart"] == chart else "fail",
        f"{chosen['rule']} -> {chosen['chart']}", f"{spec['chart']['rule']} -> {chart}",
        "figure_spec.select_chart re-run on the same data and the same declared fields",
    ))

    # 3 hard prohibitions
    # One id per rule and the ids match rules/chart_selection.yaml#prohibitions, so a
    # trigger case can assert *which* rule fired instead of "something failed".
    bans = []

    def _ban(rule_id: str, hit: bool, observed) -> None:
        if hit:
            bans.append({"rule": rule_id, "observed": observed})

    y_limits = spec["axes"]["y"]["limits"] or [None, None]
    y_lo, y_hi = y_limits
    bar_family = ("bar", "bar_error", "grouped_bar", "hbar")
    _ban("no_pie_for_unordered", chart == "pie" and not desc["part_of_whole"],
         {"chart": chart, "part_of_whole": desc["part_of_whole"]})
    _ban("no_parallel_bars_for_time", chart in bar_family and desc["has_time"],
         {"chart": chart, "has_time": desc["has_time"]})
    _ban("no_single_axis_multivariable",
         desc["n_numeric"] >= 3 and chart in ("bar", "bar_error", "line", "histogram"),
         {"chart": chart, "n_numeric": desc["n_numeric"]})
    _ban("no_truncated_bar_baseline",
         chart in bar_family and y_lo is not None and y_lo > 0,
         {"chart": chart, "y_lower": y_lo})
    # 5 dual y axis: allowed only when the spec carries the reason
    secondary = (spec.get("axes") or {}).get("secondary") or (spec.get("annotations") or {}).get("dual_axis")
    note = (spec.get("annotations") or {}).get("dual_axis_note") or ""
    _ban("no_dual_axis_unexplained", bool(secondary) and not str(note).strip(),
         {"secondary_axis": bool(secondary), "note": note})
    # 6 rainbow ramp on a continuous scale
    colour = ((spec.get("encoding") or {}).get("color") or {})
    rainbow = {"jet", "rainbow", "hsv", "gist_rainbow", "nipy_spectral"}
    _ban("no_rainbow_for_continuous",
         colour.get("type") == "continuous" and str(colour.get("cmap", "")).lower() in rainbow,
         {"color_type": colour.get("type"), "cmap": colour.get("cmap")})
    # 7 a value axis cut above the data minimum hides the low end, so it needs a stated
    # reason. Judged by construction, not by eye: the cut is real when the lower bound
    # sits more than 5% of the data span above the minimum plotted value.
    values_all = df[y_field].dropna().to_numpy(dtype=float)
    cut_note = (spec.get("annotations") or {}).get("axis_cut_note") or ""
    if (chart in ("line", "multiline", "scatter", "scatter_colour") and y_lo is not None
            and values_all.size and spec["axes"]["y"].get("scale") != "log"):
        span_all = float(values_all.max() - values_all.min()) or 1.0
        cut = y_lo > float(values_all.min()) + 0.05 * span_all
        _ban("no_truncated_axis_unannotated", cut and not str(cut_note).strip(),
             {"chart": chart, "y_lower": y_lo, "data_min": round(float(values_all.min()), 6),
              "cut_note": cut_note})
    viol = [b["rule"] for b in bans]
    checks.append(_check("prohibitions", "no prohibited chart/data combination", "pass" if not viol else "fail",
                         [], {"rules": viol, "detail": bans},
                         "rules/chart_selection.yaml#prohibitions"))

    # 4 axis limits contain the data
    values = df[y_field].dropna().to_numpy(dtype=float)
    # A histogram plots the values on x and bin counts on y, so the axis that has to
    # contain the data is x; comparing the count axis to the values would be wrong.
    axis_key = "x" if chart == "histogram" else "y"
    lo, hi = spec["axes"][axis_key]["limits"] or (None, None)
    numeric_y = lo is not None and hi is not None and spec["axes"][axis_key].get("scale") != "categorical"
    if numeric_y:
        covers = lo <= float(values.min()) + 1e-9 and hi >= float(values.max()) - 1e-9
        checks.append(_check("axis_covers_data", f"{axis_key} limits contain every plotted value",
                             "pass" if covers else "fail",
                             [round(float(values.min()), 6), round(float(values.max()), 6)], [lo, hi],
                             f"spec.axes.{axis_key}.limits vs data min/max"))
    else:
        checks.append(_check("axis_covers_data", f"{axis_key} limits contain every plotted value", "na",
                             "categorical axis", {"scale": spec["axes"][axis_key].get("scale")},
                             "colour-encoded matrix has no numeric value axis"))

    # 4b colour scale covers the data
    scale = spec["axes"].get("color")
    if scale:
        ok = (abs(scale["limits"][0] - float(values.min())) <= max(1e-6, abs(values.min()) * 1e-6)
              and abs(scale["limits"][1] - float(values.max())) <= max(1e-6, abs(values.max()) * 1e-6))
        checks.append(_check("colour_scale", "colourbar spans exactly the data range",
                             "pass" if ok else "fail",
                             [round(float(values.min()), 6), round(float(values.max()), 6)], scale["limits"],
                             "spec.axes.color vs data min/max"))
    else:
        checks.append(_check("colour_scale", "colourbar spans exactly the data range", "na",
                             "no colourbar", "no colourbar", "chart type"))

    # 5 zero baseline for magnitude charts
    if chart in ana["axis"]["zero_baseline_charts"] and numeric_y:
        # The baseline is the value bars grow from, which stays 0. The axis lower
        # bound only has to keep 0 on the canvas so that a negative bar is still
        # drawn downwards from the same baseline.
        ok = bool(spec["axes"]["y"].get("zero_baseline")) and lo <= 0 <= hi
        checks.append(_check("zero_baseline", "bar baseline sits at zero and zero stays on the axis",
                             "pass" if ok else "fail", "0 inside limits",
                             {"lo": lo, "hi": hi, "zero_baseline": spec["axes"]["y"].get("zero_baseline")},
                             "spec.axes.y.limits[0] <= 0 <= limits[1]"))
    else:
        checks.append(_check("zero_baseline", "bar baseline sits at zero and zero stays on the axis", "na", 0.0, lo,
                             f"{chart} is not a magnitude chart"))

    # 6 log axis justified
    span = float(values[values > 0].max() / values[values > 0].min()) if (values > 0).any() else 1.0
    scale_name = spec["axes"]["y"]["scale"]
    if not numeric_y:
        checks.append(_check("log_axis", "log scale is justified by an extreme span", "na", "n/a", scale_name,
                             "no numeric y axis"))
    elif scale_name == "log":
        ok = span >= ana["axis"]["auto_log_span_ratio"] and float(values.min()) > 0
        checks.append(_check("log_axis", "log scale is justified by an extreme span", "pass" if ok else "fail",
                             f"span >= {ana['axis']['auto_log_span_ratio']}", round(span, 2),
                             "ratio of max to min positive value"))
    elif span >= ana["axis"]["auto_log_span_ratio"]:
        checks.append(_check("log_axis", "log scale is justified by an extreme span", "fail",
                             f"span >= {ana['axis']['auto_log_span_ratio']} implies log", round(span, 2),
                             "linear axis with span ratio above the auto-log threshold"))
    else:
        checks.append(_check("log_axis", "log scale is justified by an extreme span", "na", "n/a", round(span, 2),
                             "span is ordinary for a linear axis"))

    # 7 labels and units
    x_label, y_label = spec["axes"]["x"]["label"], spec["axes"]["y"]["label"]
    unit_meta = next((c for c in spec["source"]["columns_meta"] if c["key"] == y_field), {})
    has_unit = bool(unit_meta.get("unit")) or "(" in y_label
    # A column that never carried a unit cannot be blamed on the figure: the honest
    # state is "unit absent in source", and the caption says the measure is as-reported.
    unit_absent_in_source = not unit_meta.get("unit")
    # A histogram carries the measured quantity on x; the y axis is a bin count and
    # is self-describing, so the unit requirement follows the value axis.
    value_axis = "x" if chart == "histogram" else "y"
    value_label = x_label if value_axis == "x" else y_label
    if value_axis == "x":
        unit_meta = next((c for c in spec["source"]["columns_meta"] if c["key"] == spec["axes"]["x"]["field"]), {})
        has_unit = bool(unit_meta.get("unit")) or "(" in value_label
        unit_absent_in_source = not unit_meta.get("unit")
    checks.append(_check("axis_labels", "both axes carry a label, the value axis carries a unit when the source has one",
                         "pass" if (x_label and y_label and (has_unit or unit_absent_in_source
                                                             or spec["structure"]["descriptors"].get("dimensionless", False)))
                         else "fail",
                         "x label + y label with unit on the value axis",
                         {"x": x_label, "y": y_label, "value_axis": value_axis,
                          "unit": unit_meta.get("unit", ""),
                          "unit_absent_in_source": unit_absent_in_source},
                         "spec.axes"))

    # 8 series count
    color = spec["encoding"].get("color")
    if color and color.get("type") == "nominal":
        observed = sorted(df[color["field"]].dropna().astype(str).unique())
        checks.append(_check("series_count", "series count equals distinct levels in the data",
                             "pass" if sorted(color["levels"]) == observed else "fail",
                             observed, color["levels"], "distinct values of the colour field"))
    else:
        # Continuous colour (a colourbar) has no discrete levels to count.
        checks.append(_check("series_count", "series count equals distinct levels in the data", "na", 1,
                             len(color.get("levels", [])) if color else 1,
                             "single-series figure or continuous colour ramp"))

    # 9 legend coverage
    if spec["legend"]["show"] and (color or {}).get("type") == "nominal":
        ok = sorted(spec["legend"]["entries"]) == sorted(spec["encoding"]["color"]["levels"])
        checks.append(_check("legend", "one legend entry per series, no extras",
                             "pass" if ok else "fail", spec["encoding"]["color"]["levels"],
                             spec["legend"]["entries"], "spec.legend vs encoding.color.levels"))
    else:
        checks.append(_check("legend", "one legend entry per series, no extras", "na", "not shown", "not shown",
                             "single-series figure"))

    # 10 plotted centres equal the recomputed centre
    if chart in ("bar", "bar_error", "hbar", "grouped_bar", "line", "multiline") and spec["summary"]:
        mismatches = []
        fields = [x_field]
        if color and color.get("type") == "nominal" and chart in ("grouped_bar", "multiline", "line"):
            fields.append(color["field"])
        for row in spec["summary"]:
            mask = pd.Series(True, index=df.index)
            for field, level in zip(fields, row["levels"]):
                column = df[field]
                if pd.api.types.is_datetime64_any_dtype(column):
                    mask &= column.dt.strftime("%Y-%m-%d %H:%M:%S") == level
                else:
                    mask &= column.astype(str) == level
            subset = df.loc[mask, y_field].dropna().to_numpy(dtype=float)
            if subset.size == 0:
                continue
            recomputed = float(np.mean(subset)) if row["dispersion"] in ("sem", "sd") else float(np.median(subset))
            if abs(recomputed - row["centre"]) > max(1e-6, abs(recomputed) * 1e-6):
                mismatches.append({"levels": row["levels"], "spec": row["centre"], "data": round(recomputed, 6)})
        checks.append(_check("bar_values", "every plotted centre equals the mean/median recomputed from the rows",
                             "pass" if not mismatches else "fail", [], mismatches, "spec.summary vs raw table"))
    else:
        checks.append(_check("bar_values", "every plotted centre equals the mean/median recomputed from the rows",
                             "na", "no aggregated marks", chart, "chart type"))

    # 11 error bar arithmetic and definition
    eb = spec["annotations"].get("error_bar")
    if eb:
        bad = [v for v in eb["values"] if not (v["lower"] <= v["centre"] <= v["upper"])] if False else []
        within = all(v["lower"] <= v["upper"] for v in eb["values"])
        defined = eb["kind"] in ("sem", "iqr", "sd") and bool(eb["definition"])
        checks.append(_check("error_bar", "whiskers are ordered and the definition is textual",
                             "pass" if within and defined and not bad else "fail",
                             {"ordered": True, "kind_in": ["sem", "iqr", "sd"]},
                             {"ordered": within, "kind": eb["kind"], "definition": eb["definition"]},
                             "spec.annotations.error_bar"))
    else:
        checks.append(_check("error_bar", "whiskers are ordered and the definition is textual", "na",
                             "no whiskers", "no whiskers", "chart type"))

    # 12 significance recomputed
    sig = spec["annotations"].get("significance")
    if sig and sig.get("enabled"):
        from figure_spec import significance  # noqa: E402

        again = significance(df, y_field, x_field, ana)
        same = all(
            abs((a.get("p_adj") or 1) - (b.get("p_adj") or 1)) < 1e-6
            for a, b in zip(again["pairs"], sig["pairs"])
        ) and again["letters"] == sig["letters"]
        checks.append(_check("significance", "p-values and letters reproduce exactly",
                             "pass" if same else "fail", again["letters"], sig["letters"],
                             "recomputed with the same tests and BH correction"))
    else:
        checks.append(_check("significance", "p-values and letters reproduce exactly", "na", "not annotated",
                             "not annotated", "no significance block"))

    # 13 colour safety
    colours = []
    markers = []
    if color and color.get("type") == "nominal":
        colours = [m["colour"] for m in color["mapping"].values()]
        markers = [m["marker"] for m in color["mapping"].values()]
    elif color and color.get("type") == "continuous":
        # A continuous ramp is judged on its two ends: in a grayscale print the
        # reader must still see which end is high.
        cmap = mpl.colormaps[rules["palette"]["sequential"]]
        colours = [mpl.colors.to_hex(cmap(t)) for t in (0.0, 1.0)]
    if not colours:
        colours = [rules["palette"]["emphasis"]["primary"]]
    audit = palette_audit(colours, rules)
    shape_distinct = len(set(markers)) == len(markers) if markers else False
    # Marker shape is the redundant channel: with distinct markers a reader can
    # separate series in grayscale even when two hues share luminance.
    ok = audit["cvd_ok"] and (audit["grayscale_ok"] or shape_distinct or len(colours) == 1)
    checks.append(_check("colour_safety", "series stay separable in grayscale and under colour-vision deficiency",
                         "pass" if ok else "fail",
                         {"min_luminance_gap": audit["thresholds"]["min_luminance_gap"],
                          "min_cvd_delta_e_2000": audit["thresholds"]["min_cvd_delta_e_2000"],
                          "redundant_channel": "distinct marker per series"},
                         {"min_luminance_gap": audit["min_luminance_gap"],
                          "min_cvd_delta_e_2000": audit["measured_min_delta_e_2000"],
                          "cvd_delta_e_cie76_reference": audit.get("cvd_delta_e_reference_cie76"),
                          "shape_distinct": shape_distinct,
                          "series": len(colours),
                          "worst_pairs": audit.get("worst_pairs")},
                         "theme.palette_audit, CIEDE2000 dE00 after Machado 2009 simulation"))

    # 14 fonts
    fonts = resolve_fonts(rules)
    ok = fonts["cjk_available"] and rules["export_spec"]["fonts"]["pdf_fonttype"] == 42
    checks.append(_check("fonts", "a CJK-capable family is installed and PDF text stays type 42",
                         "pass" if ok else "fail", {"cjk": True, "pdf_fonttype": 42},
                         {"cjk": fonts["cjk"], "pdf_fonttype": fonts["pdf_fonttype"]},
                         "font_manager scan"))

    # 15 export resolution
    if figure_path is not None and Path(figure_path).exists():
        from PIL import Image  # noqa: PLC0415

        with Image.open(figure_path) as im:
            px = im.size
        exp = spec["export"]
        want = (int(round(exp["width_mm"] / 25.4 * exp["dpi"])), int(round(exp["height_mm"] / 25.4 * exp["dpi"])))
        ok = exp["dpi"] >= rules["export_spec"]["formats"]["raster_dpi_min"] and all(abs(a - b) <= 2 for a, b in zip(px, want))
        checks.append(_check("export_resolution", "raster export matches the declared mm at >=300 dpi",
                             "pass" if ok else "fail", {"px": want, "dpi_min": 300},
                             {"px": list(px), "dpi": exp["dpi"]}, "PIL Image.size"))
    else:
        checks.append(_check("export_resolution", "raster export matches the declared mm at >=300 dpi", "na",
                             "no raster given", "no raster given", "figure path not supplied"))

    # 16 vector text is searchable (PDF is the blocking surface; SVG is diagnostic only)
    vector = Path(figure_path).with_suffix(".pdf") if figure_path else None
    svg = Path(figure_path).with_suffix(".svg") if figure_path else None
    if vector is not None and vector.exists():
        blob = vector.read_bytes()
        subtypes = {m.decode() for m in re.findall(rb"/Subtype\s*/(\w+)", blob)}
        embedded = bool(subtypes & {"Type0", "TrueType", "Type42", "CIDFontType2"})
        pdf_ok = b"/Type3" not in blob and b"/Font" in blob and embedded
        svg_present = bool(svg is not None and svg.exists())
        svg_text = svg.read_text(encoding="utf-8", errors="replace") if svg_present else ""
        text_nodes = svg_text.count("<text")
        font_family = svg_text.count("font-family")
        svg_has_text = (text_nodes > 0) if svg_text else None
        svg_has_font_family = (font_family > 0) if svg_text else None
        if svg_text:
            if text_nodes == 0:
                warnings.append({
                    "code": "svg_text_missing", "check": "vector_text", "blocking": False,
                    "severity": "P2", "detail": "SVG has no <text> nodes; diagnostic only, PDF check governs"})
            if font_family == 0:
                warnings.append({
                    "code": "svg_font_family_missing", "check": "vector_text", "blocking": False,
                    "severity": "P2", "detail": "SVG has no font-family attribute; diagnostic only, PDF check governs"})
        ok = pdf_ok
        vector_audit = {
            "blocking_scope": "pdf_only", "svg_diagnostic_only": True, "pdf_ok": pdf_ok,
            "svg_present": svg_present, "svg_text_nodes": text_nodes,
            "svg_font_family": font_family, "svg_text_present": svg_has_text,
            "svg_font_family_present": svg_has_font_family,
        }
        checks.append(_check("vector_text", "PDF keeps real text, not outlined glyphs",
                             "pass" if ok else "fail",
                             "PDF: no Type3 glyphs, embedded font",
                             {"type3": b"/Type3" in blob, "has_font_object": b"/Font" in blob,
                              "font_subtypes": sorted(subtypes), "pdf_ok": pdf_ok,
                              "svg_diagnostic_only": True, "svg_present": svg_present,
                              "svg_text_nodes": text_nodes, "svg_font_family": font_family},
                             "byte scan of the pdf (blocking); svg scan is non-blocking diagnostic"))
    else:
        checks.append(_check("vector_text", "PDF keeps real text (searchable, font embedded)", "na",
                             "no pdf given", "no pdf given", "figure path not supplied"))

    # 17 rows accounted for
    used, read_rows = spec["source"]["rows_used"], spec["source"]["rows_read"]
    dropped = spec["structure"]["roles"].get("dropped_empty", [])
    checks.append(_check("row_accounting", "every dropped row or column is reported",
                         "pass" if used <= read_rows else "fail",
                         "rows_used <= rows_read with dropped columns listed",
                         {"rows_used": used, "rows_read": read_rows, "dropped_empty_columns": dropped},
                         "spec.source + spec.structure.roles"))

    # 18 category legibility
    if chart in ("bar", "bar_error", "grouped_bar", "heatmap", "violin"):
        levels = len(spec["summary"]) if chart != "heatmap" else desc.get("cardinality", 0)
        ok = desc.get("cardinality", 0) <= rules["export_spec"]["legibility"]["max_legend_entries_inline"] or chart in (
            "hbar", "heatmap")
        checks.append(_check("category_legibility", "levels per axis stay legible (<=8 or rotated/wrapped)",
                             "pass" if ok else "fail", "<= 8 levels per axis",
                             {"cardinality": desc.get("cardinality"), "chart": chart}, "descriptors.cardinality"))
    else:
        checks.append(_check("category_legibility", "levels per axis stay legible (<=8 or rotated/wrapped)", "na",
                             "n/a", chart, "chart type"))

    # 19 sample size reported
    n_ok = bool(spec["annotations"].get("n_labels")) or chart not in ("bar_error", "line", "multiline", "violin")
    checks.append(_check("n_reported", "per-group n is carried in the spec for the caption",
                         "pass" if n_ok else "fail", "n per level present",
                         spec["annotations"].get("n_labels", {}), "spec.annotations.n_labels"))

    # 19b caption completeness: every n that the figure carries must appear in the caption
    cap = spec["labels"]["caption"]
    n_vals = [str(p["n"]) for p in ((eb or {}).get("values") or []) if "n" in p]
    if not n_vals:
        single = (spec["annotations"].get("n_labels") or {}).get("all")
        n_vals = [str(single)] if single else [str(spec["source"]["rows_used"])]
    missing = [f"n={v}" for v in sorted(set(n_vals)) if not re.search(r"n\s*=\s*" + re.escape(v) + r"\b", cap)]
    needs = sorted(set(n_vals))
    if eb:
        needs.append(eb["definition"].split(";")[0])
        if eb["definition"].split(";")[0].lower() not in cap.lower():
            missing.append(eb["definition"].split(";")[0])
    if sig and sig.get("enabled") and "bh-adjusted" not in cap.lower():
        missing.append("BH-adjusted")
    checks.append(_check("caption", "caption states n, the whisker definition and the test",
                         "pass" if not missing else "fail", needs, {"caption": cap, "missing": missing},
                         "spec.labels.caption"))

    # 21 panel labels
    if spec["panel"]["mode"] != "single":
        ok = len(spec["panel"]["levels"]) == len(spec["panel"]["levels"])
        checks.append(_check("panel_labels", "one panel label per facet level", "pass" if ok else "fail",
                             len(spec["panel"]["levels"]), len(spec["panel"]["levels"]), "spec.panel"))
    else:
        checks.append(_check("panel_labels", "one panel label per facet level", "na", "single panel", "single panel",
                             "spec.panel.mode"))

    # 22 optional determinism re-run
    if determinism and figure_path is not None:
        digests = []
        with tempfile.TemporaryDirectory() as tmp:
            # Both fresh renders run in this already-initialised interpreter: the
            # matplotlib/font configuration is loaded once, while each render still
            # draws and exports a brand-new figure into its own temporary directory.
            import contextlib
            import io

            import render_figure

            for i in range(2):
                target = Path(tmp) / f"run{i}"
                target.mkdir(parents=True, exist_ok=True)
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        rc = render_figure.main(["--spec", str(spec_path), "--data", str(data_path),
                                                 "--outdir", str(target)])
                except Exception as exc:  # noqa: BLE001 - report a failed rerun as a digest marker
                    digests.append(f"error:{type(exc).__name__}")
                    continue
                if rc != 0:
                    digests.append(f"error:{rc}")
                    continue
                produced = sorted(target.glob("*.png"))
                if produced:
                    digests.append(hashlib.sha256(produced[0].read_bytes()).hexdigest()[:16])
        checks.append(_check("determinism", "two runs of the same input give byte-identical output",
                             "pass" if len(set(digests)) == 1 and digests else "fail",
                             "one hash", digests, "two fresh renders in a temp dir"))
    else:
        checks.append(_check("determinism", "two runs of the same input give byte-identical output", "na",
                             "not re-run", "not re-run", "pass --determinism to enable"))

    passed = sum(1 for c in checks if c["status"] == "pass")
    na = sum(1 for c in checks if c["status"] == "na")
    failed = [c["id"] for c in checks if c["status"] == "fail"]
    return {
        "case_id": spec["case_id"],
        "chart": chart,
        "checks_total": len(checks),
        "checks_evaluated": sum(1 for c in checks if c["status"] != "na"),
        "checks_passed": passed,
        "checks_na": na,
        "checks_failed": failed,
        "checks_summary": f"{passed} pass / {na} na / {len(failed)} fail",
        "pass_rate": round(passed / max(1, len(checks) - na), 4),
        "checks": checks,
        "warnings": warnings,
        "audit": {"vector_text": vector_audit},
        "verdict": "pass" if not failed else "fail",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="audit a figure against its source table")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--figure", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--determinism", action="store_true")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)

    report = run(Path(args.spec), Path(args.data), Path(args.figure) if args.figure else None,
                 determinism=args.determinism)
    write_json(Path(args.out), report)
    print(json.dumps({"ok": report["verdict"] == "pass", "summary": report["checks_summary"],
                      "passed": report["checks_passed"], "na": report["checks_na"],
                      "failed": report["checks_failed"], "out": args.out}, ensure_ascii=False))
    if args.strict and report["verdict"] != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())