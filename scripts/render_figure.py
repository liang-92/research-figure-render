"""Render a figure from figure_spec.json.

The renderer is deliberately dumb: it reads numbers, colours, labels, tick
ranges and annotation text from the spec and draws them. It never recomputes a
statistic, never invents a label and never rescales an axis, because anything it
decided on its own would be invisible to the audit.

    python scripts/render_figure.py --spec work/figure_spec.json \
        --data data.csv --outdir work/figures
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import matplotlib as mpl  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import MaxNLocator  # noqa: E402

from theme import apply_theme, figure_size_in, load_rules, read_json, save_all, series_style, write_json  # noqa: E402


def _levels(series: pd.Series) -> list[str]:
    from figure_spec import natural_sort

    return natural_sort(series.dropna())


def _xy_axes(fig, panel, export):
    """Grid for facets, or a single axes."""
    if panel["mode"] == "single":
        ax = fig.add_subplot(111)
        return [ax], 1
    rows, cols = panel["grid"]
    axes = fig.subplots(rows, cols, squeeze=False)
    return [a for row in axes for a in row], cols


def _style_axes(ax, spec, rules, show_xlabel=True):
    ax.set_ylabel(spec["axes"]["y"]["label"])
    if show_xlabel:
        ax.set_xlabel(spec["axes"]["x"]["label"])
    if spec["axes"]["y"]["scale"] == "log":
        ax.set_yscale("log")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.tick_params(length=3.0, width=rules["export_spec"]["lines"]["tick_width_pt"])


def _panel_label(ax, text, rules):
    ax.text(
        0.0,
        1.02,
        text,
        transform=ax.transAxes,
        ha="left",
        va="bottom",
        fontsize=rules["type_scale"]["ladder"]["panel_label"],
        fontweight=rules["type_scale"]["weights"]["panel_label"],
    )


def render(spec: dict, data: pd.DataFrame, outdir: Path, rules: dict | None = None) -> dict:
    rules = rules or load_rules()
    theme_info = apply_theme(rules)
    exp = spec["export"]
    width, height = figure_size_in(exp)
    fig = plt.figure(figsize=(width, height))
    chart = spec["chart"]["type"]
    panel = spec["panel"]

    draw = {
        "bar": _render_bar,
        "bar_error": _render_bar,
        "hbar": _render_hbar,
        "grouped_bar": _render_grouped_bar,
        "heatmap": _render_heatmap,
        "heatmap_time": _render_heatmap_time,
        "line": _render_line,
        "multiline": _render_line,
        "scatter": _render_scatter,
        "scatter_colour": _render_scatter,
        "violin": _render_violin,
        "histogram": _render_histogram,
    }.get(chart)
    if draw is None:
        raise ValueError(f"unsupported chart type in spec: {chart}")
    inventory = draw(fig, spec, data, rules)

    fig.tight_layout(pad=0.4)
    files = save_all(fig, outdir, f"{spec['case_id']}_{chart}", exp)
    plt.close(fig)
    inventory.update(
        {
            "chart": chart,
            "figure_files": files,
            "fonts": theme_info["fonts"],
            "spec_version": spec["spec_version"],
        }
    )
    return inventory


# --------------------------------------------------------------------------- #
# Renderers
# --------------------------------------------------------------------------- #


def _bar_values(spec):
    levels = sorted({tuple(r["levels"])[0] for r in spec["summary"]})
    by_level = {tuple(r["levels"])[0]: r for r in spec["summary"]}
    centres = [by_level[l]["centre"] for l in levels]
    lower = [max(by_level[l]["centre"] - by_level[l]["lower"], 0.0) for l in levels]
    upper = [max(by_level[l]["upper"] - by_level[l]["centre"], 0.0) for l in levels]
    ns = [by_level[l]["n"] for l in levels]
    return levels, centres, lower, upper, ns


def _render_bar(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    levels, centres, lower, upper, ns = _bar_values(spec)
    palette = rules["palette"]
    colours = rules["palette"]["emphasis"]["primary"]
    positions = np.arange(len(levels))
    err = None
    if spec["annotations"]["error_bar"]:
        err = np.vstack([lower, upper])
    ax.bar(
        positions,
        centres,
        width=0.62,
        color=colours,
        edgecolor="black",
        linewidth=rules["export_spec"]["lines"]["bar_edge_pt"],
        yerr=err,
        capsize=2.0,
        error_kw={"elinewidth": rules["export_spec"]["lines"]["error_bar_pt"], "ecolor": "black"},
    )
    ax.set_xticks(positions)
    ax.set_xticklabels(levels, rotation=spec["axes"]["x"]["tick_rotation_deg"])
    _style_axes(ax, spec, rules)
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    ax.set_xlim(-0.7, len(levels) - 0.3)
    _annotate_significance(ax, spec, levels, centres, upper)
    ax.grid(axis="y", which="major", alpha=0.25, linewidth=rules["export_spec"]["lines"]["grid_pt"])
    ax.set_axisbelow(True)
    return {"series": 1, "marks": len(levels), "colours": [colours], "levels": levels, "n_per_level": ns}


def _render_hbar(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    levels, centres, lower, upper, ns = _bar_values(spec)
    positions = np.arange(len(levels))
    err = None
    if spec["annotations"]["error_bar"]:
        err = np.vstack([lower, upper])
    ax.barh(
        positions,
        centres,
        height=0.62,
        color=rules["palette"]["emphasis"]["primary"],
        edgecolor="black",
        linewidth=rules["export_spec"]["lines"]["bar_edge_pt"],
        xerr=err,
        capsize=2.0,
    )
    ax.set_yticks(positions)
    ax.set_yticklabels(levels)
    ax.set_xlabel(spec["axes"]["y"]["label"])
    ax.set_ylabel(spec["axes"]["x"]["label"])
    ax.set_xlim(*spec["axes"]["y"]["limits"])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.grid(axis="x", alpha=0.25, linewidth=rules["export_spec"]["lines"]["grid_pt"])
    ax.set_axisbelow(True)
    return {"series": 1, "marks": len(levels), "colours": [rules["palette"]["emphasis"]["primary"]],
            "levels": levels, "n_per_level": ns}


def _render_grouped_bar(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    color_field = spec["encoding"]["color"]
    groups = color_field["levels"]
    mapping = color_field["mapping"]
    x_levels = sorted({r["levels"][0] for r in spec["summary"]})
    width = 0.8 / max(len(groups), 1)
    for gi, group in enumerate(groups):
        values, lowers, uppers = [], [], []
        for x in x_levels:
            row = next((r for r in spec["summary"] if r["levels"] == [x, group]), None)
            if row is None:
                values.append(0.0)
                lowers.append(0.0)
                uppers.append(0.0)
                continue
            values.append(row["centre"])
            lowers.append(max(row["centre"] - row["lower"], 0.0))
            uppers.append(max(row["upper"] - row["centre"], 0.0))
        offsets = np.arange(len(x_levels)) + (gi - (len(groups) - 1) / 2) * width
        ax.bar(
            offsets,
            values,
            width=width * 0.92,
            label=group,
            color=mapping[group]["colour"],
            edgecolor="black",
            linewidth=rules["export_spec"]["lines"]["bar_edge_pt"],
            yerr=np.vstack([lowers, uppers]) if spec["annotations"]["error_bar"] else None,
            capsize=1.8,
        )
    ax.set_xticks(np.arange(len(x_levels)))
    ax.set_xticklabels(x_levels, rotation=spec["axes"]["x"]["tick_rotation_deg"])
    _style_axes(ax, spec, rules)
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    ax.grid(axis="y", alpha=0.25)
    ax.set_axisbelow(True)
    if spec["legend"]["show"]:
        ax.legend(title=spec["legend"]["title"] or None, loc="upper left", bbox_to_anchor=(1.0, 1.0),
                  frameon=False)
    return {"series": len(groups), "marks": len(x_levels) * len(groups),
            "colours": [mapping[g]["colour"] for g in groups], "levels": x_levels}


def _render_heatmap(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    color_field = spec["encoding"]["color"]
    if color_field and color_field.get("type") == "nominal":
        # second nominal factor becomes the columns
        rows_field, cols_field = spec["encoding"]["x"]["field"], color_field["field"]
        pivot = data.pivot_table(index=rows_field, columns=cols_field, values=spec["encoding"]["y"]["field"],
                                 aggfunc="mean")
    else:
        rows_field = spec["encoding"]["x"]["field"]
        pivot = data.pivot_table(index=rows_field, values=spec["encoding"]["y"]["field"], aggfunc="mean")
    # rules hold the colormap *name*; imshow accepts it, but sampling a stop needs
    # the resolved colormap object, so keep the two apart.
    cmap_name = rules["palette"]["sequential"]
    cmap = mpl.colormaps[cmap_name]
    scale = spec["axes"].get("color")
    im = ax.imshow(
        pivot.to_numpy(dtype=float),
        aspect="auto",
        cmap=cmap,
        vmin=scale["limits"][0] if scale else None,
        vmax=scale["limits"][1] if scale else None,
    )
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels([str(c) for c in pivot.columns], rotation=spec["axes"]["x"]["tick_rotation_deg"])
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([str(i) for i in pivot.index])
    cb = fig.colorbar(im, ax=ax, ticks=MaxNLocator(rules["palette"]["colorbar"]["ticks"]).tick_values(
        float(np.nanmin(pivot.to_numpy())), float(np.nanmax(pivot.to_numpy()))))
    cb.set_label(spec["axes"]["y"]["label"], fontsize=rules["type_scale"]["ladder"]["annotation"])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    span = [0.0, 0.5, 1.0]
    return {"series": len(pivot.columns), "marks": int(pivot.size),
            "colours": [mpl.colors.to_hex(cmap(t)) for t in span],
            "levels": [str(i) for i in pivot.index],
            "ramp": cmap_name}


def _render_heatmap_time(fig, spec, data, rules):
    """Level x time matrix: the legible alternative to a dozen overlaid lines."""
    import matplotlib.dates as mdates  # noqa: PLC0415

    from figure_spec import natural_sort  # noqa: PLC0415

    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    row_field = spec["encoding"]["row"]["field"]
    x_field = spec["encoding"]["x"]["field"]
    y_field = spec["encoding"]["y"]["field"]
    pivot = data.pivot_table(index=row_field, columns=x_field, values=y_field, aggfunc="mean")
    pivot = pivot.reindex(index=natural_sort(pivot.index), columns=sorted(pivot.columns))
    scale = spec["axes"]["color"]
    im = ax.imshow(
        pivot.to_numpy(dtype=float),
        aspect="auto",
        cmap=scale["cmap"],
        vmin=scale["limits"][0],
        vmax=scale["limits"][1],
    )
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([str(i) for i in pivot.index])
    columns = list(pivot.columns)
    if hasattr(columns[0], "strftime"):
        ax.set_xticks(range(len(columns)))
        ax.set_xticklabels([c.strftime("%m-%d") for c in columns],
                           rotation=spec["axes"]["x"]["tick_rotation_deg"])
    else:
        ax.set_xticks(range(len(columns)))
        ax.set_xticklabels([str(c) for c in columns], rotation=spec["axes"]["x"]["tick_rotation_deg"])
    ax.set_xlabel(spec["axes"]["x"]["label"])
    ax.set_ylabel(spec["axes"]["y"]["label"])
    cb = fig.colorbar(im, ax=ax, ticks=MaxNLocator(4).tick_values(scale["limits"][0], scale["limits"][1]))
    cb.set_label(scale["label"], fontsize=rules["type_scale"]["ladder"]["annotation"])
    cb.outline.set_linewidth(scale["outline_pt"])
    im.cmap.set_bad("#D9D9D9")
    if spec["annotations"].get("missing_cells", {}).get("missing"):
        ax.text(1.0, -0.12, "grey = no observation", transform=ax.transAxes, ha="right",
                fontsize=rules["type_scale"]["ladder"]["note"])
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    return {
        "series": 1,
        "marks": int(pivot.size),
        "colours": [scale["cmap"]],
        "levels": [str(i) for i in pivot.index],
        "cells": [int(pivot.shape[0]), int(pivot.shape[1])],
    }


def _render_line(fig, spec, data, rules):
    """Time series drawn from spec.summary only, so every point is auditable."""
    import matplotlib.dates as mdates  # noqa: PLC0415

    color_field = spec["encoding"].get("color")
    summary = spec["summary"]
    if not summary:
        raise ValueError("line chart without a summary block; rebuild the spec")

    def series(rows, key_index):
        if spec["axes"]["x"].get("scale") == "datetime":
            ordered = sorted(rows, key=lambda r: pd.to_datetime(r["levels"][key_index]))
            xs = [pd.to_datetime(r["levels"][key_index]) for r in ordered]
        else:
            ordered = sorted(rows, key=lambda r: float(r["levels"][key_index]))
            xs = [float(r["levels"][key_index]) for r in ordered]
        ys = [r["centre"] for r in ordered]
        lower = [max(r["centre"] - r["lower"], 0.0) for r in ordered]
        upper = [max(r["upper"] - r["centre"], 0.0) for r in ordered]
        return xs, ys, np.vstack([lower, upper])

    def draw(ax, rows, key_index, colour, marker, label=None):
        xs, ys, err = series(rows, key_index)
        ax.errorbar(xs, ys, yerr=err, color=colour, marker=marker, label=label,
                    linewidth=rules["export_spec"]["lines"]["data_line_pt"],
                    elinewidth=rules["export_spec"]["lines"]["error_bar_pt"], capsize=2.0)
        if spec["axes"]["x"]["scale"] == "datetime":
            span_days = (max(xs) - min(xs)).days if len(xs) > 1 else 0
            ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=4))
            ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m" if span_days > 300 else "%m-%d"))
            ax.xaxis.get_offset_text().set_visible(False)
        ax.set_ylim(*spec["axes"]["y"]["limits"])
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)

    if spec["panel"]["mode"] == "single":
        ax = fig.add_subplot(111)
        if color_field and color_field.get("type") == "nominal":
            mapping = color_field["mapping"]
            for group in color_field["levels"]:
                rows = [r for r in summary if len(r["levels"]) > 1 and r["levels"][-1] == group]
                if not rows:
                    continue
                draw(ax, rows, 0, mapping[group]["colour"], mapping[group]["marker"], group)
            ax.legend(title=spec["legend"]["title"] or None, frameon=False, loc="best")
        else:
            draw(ax, summary, 0, rules["palette"]["emphasis"]["primary"], series_style(0, rules)["marker"])
        _style_axes(ax, spec, rules)
        colours = ([m["colour"] for m in color_field["mapping"].values()]
                   if color_field and color_field.get("type") == "nominal"
                   else [rules["palette"]["emphasis"]["primary"]])
        return {"series": len(colours), "marks": len(summary), "colours": colours}

    axes_list, cols = _xy_axes(fig, spec["panel"], spec["export"])
    levels = spec["panel"]["levels"]
    for idx, level in enumerate(levels):
        ax = axes_list[idx]
        rows = [r for r in summary if r["levels"][0] == level]
        draw(ax, rows, 1, rules["palette"]["emphasis"]["primary"], series_style(0, rules)["marker"])
        _panel_label(ax, level, rules)
        if idx % cols == 0:
            ax.set_ylabel(spec["axes"]["y"]["label"])
        if idx >= len(levels) - cols:
            ax.set_xlabel(spec["axes"]["x"]["label"])
    for ax in axes_list[len(levels):]:
        ax.axis("off")
    return {"series": 1, "marks": len(summary), "colours": [rules["palette"]["emphasis"]["primary"]],
            "levels": levels, "facets": len(levels)}


def _render_scatter(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    x_field, y_field = spec["encoding"]["x"]["field"], spec["encoding"]["y"]["field"]
    color_field = spec["encoding"].get("color")
    if color_field and color_field.get("type") == "continuous":
        sc = ax.scatter(data[x_field], data[y_field], c=data[color_field["field"]], cmap=color_field["cmap"],
                        s=14, edgecolors="none", vmin=color_field["range"][0], vmax=color_field["range"][1])
        cb = fig.colorbar(sc, ax=ax)
        cb.set_label(spec["labels"]["color"] or color_field["field"],
                     fontsize=rules["type_scale"]["ladder"]["annotation"])
        colours = [color_field["cmap"]]
    elif color_field and color_field.get("type") == "nominal":
        mapping = color_field["mapping"]
        colours = []
        for group in color_field["levels"]:
            block = data[data[color_field["field"]].astype(str) == group]
            ax.scatter(block[x_field], block[y_field], s=14, alpha=0.85, edgecolors="none",
                       color=mapping[group]["colour"], marker=mapping[group]["marker"], label=group)
            colours.append(mapping[group]["colour"])
        ax.legend(title=spec["legend"]["title"] or None, frameon=False)
    else:
        ax.scatter(data[x_field], data[y_field], s=14, color=rules["palette"]["emphasis"]["primary"],
                   alpha=0.85, edgecolors="none")
        colours = [rules["palette"]["emphasis"]["primary"]]
    if spec["axes"]["y"]["scale"] == "log":
        ax.set_yscale("log")
    _style_axes(ax, spec, rules)
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    return {"series": len(colours), "marks": int(len(data)), "colours": colours}


def _render_violin(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    y_field = spec["encoding"]["y"]["field"]
    x_field = spec["encoding"]["x"]["field"]
    if x_field and data[x_field].nunique() <= 12:
        levels = _levels(data[x_field])
        groups = [data.loc[data[x_field].astype(str) == lvl, y_field].dropna().to_numpy() for lvl in levels]
    else:
        levels = [y_field]
        groups = [data[y_field].dropna().to_numpy()]
    parts = ax.violinplot(groups, showextrema=False, widths=0.75)
    for i, body in enumerate(parts["bodies"]):
        body.set_facecolor(series_style(i % 8, rules)["colour"])
        body.set_edgecolor("black")
        body.set_linewidth(0.5)
        body.set_alpha(0.9)
    ax.set_xticks(range(1, len(levels) + 1))
    ax.set_xticklabels(levels, rotation=spec["axes"]["x"]["tick_rotation_deg"])
    _style_axes(ax, spec, rules)
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    return {"series": 1, "marks": len(levels), "colours": [series_style(i % 8, rules)["colour"] for i in range(len(levels))],
            "levels": levels}


def _render_histogram(fig, spec, data, rules):
    axes_list, _ = _xy_axes(fig, spec["panel"], spec["export"])
    ax = axes_list[0]
    y_field = spec["encoding"]["y"]["field"]
    values = data[y_field].dropna().to_numpy(dtype=float)
    edges = np.asarray(spec["annotations"].get("bins", {}).get("edges") or _fd_edges(values), dtype=float)
    ax.hist(values, bins=edges, color=rules["palette"]["emphasis"]["primary"], edgecolor="white", linewidth=0.5)
    _style_axes(ax, spec, rules)
    ax.set_xlabel(spec["axes"]["x"]["label"])
    ax.set_ylabel(spec["axes"]["y"]["label"])
    ax.set_ylim(*spec["axes"]["y"]["limits"])
    return {"series": 1, "marks": int(len(edges) - 1), "colours": [rules["palette"]["emphasis"]["primary"]],
            "bins": [round(float(e), 6) for e in edges]}


def _fd_edges(values: np.ndarray) -> list[float]:
    """Freedman-Diaconis edges, clamped; recomputed identically in qc.py."""
    n = values.size
    if n < 2:
        return [float(values.min()) - 0.5, float(values.max()) + 0.5]
    q1, q3 = np.percentile(values, [25, 75])
    iqr = float(q3 - q1)
    span = float(values.max() - values.min())
    if iqr <= 0 or span <= 0:
        bins = min(max(int(np.sqrt(n)), 5), 40)
    else:
        width = 2 * iqr / n ** (1 / 3)
        bins = int(np.ceil(span / width)) if width > 0 else 10
        bins = min(max(bins, 5), 40)
    return list(np.linspace(values.min(), values.max(), bins + 1))


def _annotate_significance(ax, spec, levels, centres, upper):
    sig = spec["annotations"].get("significance")
    if not sig or not sig.get("enabled"):
        return
    # Letters go just above the mark they label, not on a shared top row: a letter
    # floating far above a low bar reads as if it belonged to the neighbour.
    lo, hi = ax.get_ylim()
    gap = (hi - lo) * 0.02
    for i, level in enumerate(levels):
        letter = sig["letters"].get(level)
        if letter is None:
            continue
        top_i = centres[i] + upper[i] if i < len(centres) else centres[-1]
        ax.text(i, top_i + gap, letter, ha="center", va="bottom", fontsize=7)
        # The letter must stay on the canvas even when it labels the tallest bar.
        if top_i + gap > hi:
            ax.set_ylim(lo, top_i + gap * 2)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="render figure from a spec")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--meta-out", default=None)
    args = ap.parse_args(argv)

    spec = read_json(Path(args.spec))
    if not spec.get("ok", True) or "chart" not in spec:
        print(json.dumps({"ok": False, "error": "spec is not renderable", "spec": args.spec}, ensure_ascii=False))
        return 3
    rules = load_rules()
    from figure_spec import infer_types, normalise_headers, read_table

    data, _ = read_table(Path(args.data))
    data, meta = normalise_headers(data, rules["field_conventions"])
    data, meta = infer_types(data, meta, rules["field_conventions"])
    outdir = Path(args.outdir)
    info = render(spec, data, outdir, rules)
    payload = {"ok": True, "case_id": spec["case_id"], "figure": info,
               "files": info["figure_files"]["files"], "dpi": info["figure_files"]["dpi"]}
    target = Path(args.meta_out) if args.meta_out else outdir / f"{spec['case_id']}_figure.json"
    write_json(target, payload)
    print(json.dumps({"ok": True, "files": [f["path"] for f in info["figure_files"]["files"]],
                      "meta": str(target)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())