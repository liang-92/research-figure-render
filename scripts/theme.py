"""Deterministic figure theme: fonts, safe palettes, export plumbing.

Everything visual that can be decided without looking at the data lives here or
in rules/*.yaml. No renderer is allowed to hard-code a colour, a font size or a
dpi value.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import yaml  # noqa: E402
from matplotlib import font_manager  # noqa: E402

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"

# Machado, Oliveira & Fernandes (2009) severity-1.0 matrices, applied in linear
# sRGB. Used only to audit palettes, never to render the figure itself.
CVD_MATRICES = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}


def load_rules(rules_dir: Path | None = None) -> dict:
    """Read every yaml under rules/ into one dict keyed by file stem."""
    base = Path(rules_dir or RULES_DIR)
    out = {}
    for path in sorted(base.glob("*.yaml")):
        with open(path, "r", encoding="utf-8") as fh:
            out[path.stem] = yaml.safe_load(fh)
    return out


def mm_to_inch(mm: float) -> float:
    return round(float(mm) / 25.4, 4)


_FAMILY_CACHE: set[str] | None = None
_FONT_CACHE: dict[str, dict] = {}


def _available_families() -> set[str]:
    global _FAMILY_CACHE
    if _FAMILY_CACHE is None:
        _FAMILY_CACHE = {f.name for f in font_manager.fontManager.ttflist}
    return _FAMILY_CACHE


def resolve_fonts(rules: dict) -> dict:
    """Pick the first installed family from each ordered list.

    Returns a chain, because a single family rarely covers Latin and CJK; the
    chain is passed to rcParams as a list so matplotlib falls through per glyph.
    """
    spec = rules["export_spec"]["fonts"]
    disable_cjk = str(os.environ.get("FIGURE_FONT_DISABLE_CJK", "")).strip() in ("1", "true", "yes")
    cache_key = f"{disable_cjk}|{tuple(spec['latin'])}|{tuple(spec['cjk'])}|{spec['fallback']}"
    if cache_key in _FONT_CACHE:
        return dict(_FONT_CACHE[cache_key])
    have = _available_families()
    latin = next((f for f in spec["latin"] if f in have), spec["fallback"])
    if disable_cjk:
        cjk = None
    else:
        cjk = next((f for f in spec["cjk"] if f in have), None)
    chain = [latin] if not cjk or cjk == latin else [latin, cjk]
    if spec["fallback"] not in chain:
        chain.append(spec["fallback"])
    result = {
        "latin": latin,
        "cjk": cjk,
        "chain": chain,
        "cjk_available": cjk is not None,
        "pdf_fonttype": spec["pdf_fonttype"],
        "svg_fonttype": spec["svg_fonttype"],
    }
    _FONT_CACHE[cache_key] = result
    return dict(result)


def apply_theme(rules: dict | None = None) -> dict:
    """Install rcParams from the rule files. Idempotent."""
    rules = rules or load_rules()
    fonts = resolve_fonts(rules)
    scale = rules["type_scale"]["ladder"]
    lines = rules["export_spec"]["lines"]

    plt.rcParams.update(
        {
            # A list here (not "sans-serif") is what enables per-glyph fallback:
            # Latin comes from Arial, CJK falls through to the next family.
            "font.family": fonts["chain"],
            "font.sans-serif": fonts["chain"],
            "axes.unicode_minus": False,
            "pdf.fonttype": fonts["pdf_fonttype"],
            "ps.fonttype": fonts["pdf_fonttype"],
            "svg.fonttype": fonts["svg_fonttype"],
            "font.size": scale["tick_label"],
            "axes.labelsize": scale["axis_label"],
            "axes.titlesize": scale["title"],
            "xtick.labelsize": scale["tick_label"],
            "ytick.labelsize": scale["tick_label"],
            "legend.fontsize": scale["legend_label"],
            "legend.frameon": rules["type_scale"]["spacing"]["legend_frame"],
            "figure.dpi": 120,
            "savefig.dpi": rules["export_spec"]["profiles"]["single_column"]["dpi"],
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.linewidth": lines["axis_spine_pt"],
            "xtick.major.width": lines["tick_width_pt"],
            "ytick.major.width": lines["tick_width_pt"],
            "xtick.major.size": 3.0,
            "ytick.major.size": 3.0,
            "xtick.major.pad": rules["type_scale"]["spacing"]["tick_pad_pt"],
            "ytick.major.pad": rules["type_scale"]["spacing"]["tick_pad_pt"],
            "axes.labelpad": rules["type_scale"]["spacing"]["label_pad_pt"],
            "grid.linewidth": lines["grid_pt"],
            "grid.alpha": 0.35,
            "lines.linewidth": lines["data_line_pt"],
            "lines.markersize": 4.0,
            "patch.linewidth": lines["bar_edge_pt"],
            "errorbar.capsize": 2.0,
            "savefig.bbox": None,
            "savefig.pad_inches": 0.02,
            "axes.facecolor": "white",
            "figure.facecolor": "white",
        }
    )
    return {"fonts": fonts, "rc": "applied"}


def series_style(index: int, rules: dict | None = None) -> dict:
    """Stable (colour, marker) pair for series i, from the palette rule."""
    rules = rules or load_rules()
    pal = rules["palette"]
    cats = pal["categorical"]
    if index < min(len(cats), pal["overflow_policy"]["max_categorical"]):
        entry = cats[index]
        return {"colour": entry["hex"], "marker": entry["marker"], "name": entry["name"]}
    cmap = matplotlib.colormaps[pal["overflow_policy"]["sequential_cmap"]]
    pos = (index % 8) / 7.0
    rgba = cmap(pos)
    hexv = "#%02X%02X%02X" % tuple(int(round(c * 255)) for c in rgba[:3])
    markers = [e["marker"] for e in cats]
    return {"colour": hexv, "marker": markers[index % len(markers)], "name": f"seq{index}"}


# --------------------------------------------------------------------------- #
# Colour audits
# --------------------------------------------------------------------------- #


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_rgb(hexv: str) -> tuple[float, float, float]:
    h = hexv.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def relative_luminance(hexv: str) -> float:
    r, g, b = (_srgb_to_linear(c) for c in hex_to_rgb(hexv))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def simulate_cvd(hexv: str, kind: str = "deuteranopia") -> str:
    m = CVD_MATRICES[kind]
    lin = [_srgb_to_linear(c) for c in hex_to_rgb(hexv)]
    out = [sum(m[i][j] * lin[j] for j in range(3)) for i in range(3)]
    out = [min(1.0, max(0.0, v)) for v in out]
    srgb = [12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055 for v in out]
    return "#%02X%02X%02X" % tuple(int(round(min(1, max(0, c)) * 255)) for c in srgb)


def _rgb_to_lab(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = (_srgb_to_linear(c) for c in rgb)
    x = 0.4124 * r + 0.3576 * g + 0.1805 * b
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = 0.0193 * r + 0.1192 * g + 0.9505 * b
    xn, yn, zn = 0.95047, 1.0, 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x / xn), f(y / yn), f(z / zn)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e(hex_a: str, hex_b: str) -> float:
    """CIE76 colour difference, kept as a reference value only.

    It is not the judging metric: CIE76 and CIEDE2000 live on different scales, so a
    single threshold cannot be shared between them. palette_audit() judges with
    delta_e_2000(); this one is printed next to it for readers who expect dE*ab.
    """
    la = _rgb_to_lab(hex_to_rgb(hex_a))
    lb = _rgb_to_lab(hex_to_rgb(hex_b))
    return round(sum((x - y) ** 2 for x, y in zip(la, lb)) ** 0.5, 3)


def delta_e_2000(hex_a: str, hex_b: str) -> float:
    """CIEDE2000 colour difference between two sRGB hex colours.

    The judging metric for colour separation: closer to the way the eye weights hue,
    chroma and lightness than the plain Euclidean distance in CIELAB. The arithmetic
    lives in `delta_e_2000_lab` so the published Lab test pairs can exercise it
    without a round trip through sRGB.
    """
    return delta_e_2000_lab(_rgb_to_lab(hex_to_rgb(hex_a)), _rgb_to_lab(hex_to_rgb(hex_b)))


def delta_e_2000_lab(lab1: tuple[float, float, float],
                     lab2: tuple[float, float, float]) -> float:
    """CIEDE2000 on raw CIELAB triples (Sharma, Wu & Dalal 2005 implementation notes).

    Unrounded, because the published test data is quoted to four decimals and the
    threshold comparison should not inherit a rounding step. Round only for display.
    """
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2
    c1 = (a1 ** 2 + b1 ** 2) ** 0.5
    c2 = (a2 ** 2 + b2 ** 2) ** 0.5
    c_bar = (c1 + c2) / 2
    g = 0.5 * (1 - (((c_bar ** 7) / (c_bar ** 7 + 25 ** 7)) ** 0.5)) if c_bar else 0.5
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p = (a1p ** 2 + b1 ** 2) ** 0.5
    c2p = (a2p ** 2 + b2 ** 2) ** 0.5

    def _hue(b, ap):
        if b == 0 and ap == 0:
            return 0.0
        angle = math.degrees(math.atan2(b, ap))
        return angle + 360 if angle < 0 else angle

    h1p, h2p = _hue(b1, a1p), _hue(b2, a2p)
    dlp = l2 - l1
    dcp = c2p - c1p
    if c1p * c2p == 0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180:
        dhp = h2p - h1p
    elif h2p - h1p > 180:
        dhp = h2p - h1p - 360
    else:
        dhp = h2p - h1p + 360
    dHp = 2 * (c1p * c2p) ** 0.5 * math.sin(math.radians(dhp / 2))
    lp_bar = (l1 + l2) / 2
    cp_bar = (c1p + c2p) / 2
    if c1p * c2p == 0:
        hp_bar = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hp_bar = (h1p + h2p) / 2
    elif h1p + h2p < 360:
        hp_bar = (h1p + h2p + 360) / 2
    else:
        hp_bar = (h1p + h2p - 360) / 2
    t = (1 - 0.17 * math.cos(math.radians(hp_bar - 30))
         + 0.24 * math.cos(math.radians(2 * hp_bar))
         + 0.32 * math.cos(math.radians(3 * hp_bar + 6))
         - 0.20 * math.cos(math.radians(4 * hp_bar - 63)))
    dtheta = 30 * math.exp(-(((hp_bar - 275) / 25) ** 2))
    rc = 2 * ((cp_bar ** 7) / (cp_bar ** 7 + 25 ** 7)) ** 0.5 if cp_bar else 0.0
    sl = 1 + (0.015 * (lp_bar - 50) ** 2) / ((20 + (lp_bar - 50) ** 2) ** 0.5)
    sc = 1 + 0.045 * cp_bar
    sh = 1 + 0.015 * cp_bar * t
    rt = -math.sin(math.radians(2 * dtheta)) * rc
    return ((dlp / sl) ** 2 + (dcp / sc) ** 2 + (dHp / sh) ** 2
            + rt * (dcp / sc) * (dHp / sh)) ** 0.5


def palette_audit(colours: list[str], rules: dict | None = None) -> dict:
    """Grayscale separation plus CVD separation for the colours actually used.

    Every number here is reproducible from the report itself: the formula, the
    white point, the reference luminance definition and the exact colour pair that
    produced the minimum are all recorded next to the value.
    """
    rules = rules or load_rules()
    leg = rules["export_spec"]["legibility"]
    lum = [relative_luminance(c) for c in colours]
    pairs = []
    for i in range(len(colours)):
        for j in range(i + 1, len(colours)):
            pairs.append((i, j))
    min_lum_gap = min((abs(lum[i] - lum[j]) for i, j in pairs), default=1.0)
    worst_lum_pair = min(pairs, key=lambda p: abs(lum[p[0]] - lum[p[1]]), default=None)
    cvd_min = {}
    cvd_pair = {}
    cvd_ref = {}
    for kind in ("protanopia", "deuteranopia", "tritanopia"):
        sim = [simulate_cvd(c, kind) for c in colours]
        scored = [((delta_e_2000(sim[i], sim[j])), (i, j)) for i, j in pairs]
        scored = scored or [(99.0, None)]
        cvd_min[kind] = min(s for s, _ in scored)
        cvd_pair[kind] = min(scored, key=lambda t: t[0])[1]
        cvd_ref[kind] = min((delta_e(sim[i], sim[j]) for i, j in pairs), default=99.0)
    worst_cvd = min(cvd_min.values()) if cvd_min else 99.0
    worst_kind = min(cvd_min, key=cvd_min.get) if cvd_min else None
    worst_pair = cvd_pair.get(worst_kind)
    threshold_cvd = leg["min_cvd_delta_e_2000"]
    return {
        "colours": colours,
        "formula": {
            "delta_e": "CIEDE2000 (Sharma, Wu & Dalal 2005 implementation notes) - the judging metric",
            "delta_e_reference": "CIE76 dE*ab - printed for reference only, never compared to the threshold",
            "lab": "sRGB -> linear -> XYZ (D65, 2 degree observer) -> L*a*b*",
            "luminance": "WCAG 2.1 relative luminance, 0.2126R+0.7152G+0.0722B on linear sRGB",
            "cvd": "Machado 2009 severity-1.0 matrices applied in linear sRGB",
            "implementation": "scripts/theme.py: delta_e_2000(), delta_e(), _rgb_to_lab(), simulate_cvd()",
            "third_party_library": None,
        },
        "luminance": [round(v, 4) for v in lum],
        "min_luminance_gap": round(min_lum_gap, 4),
        "measured_min_delta_e_2000": round(worst_cvd, 3),
        "cvd_delta_e_by_type": {k: round(v, 6) for k, v in cvd_min.items()},
        "cvd_delta_e_reference_cie76": {
            "by_type": cvd_ref,
            "note": "CIE76 values only; the verdict below uses CIEDE2000",
        },
        "worst_pairs": {
            "luminance": None if worst_lum_pair is None else {
                "pair": [colours[worst_lum_pair[0]], colours[worst_lum_pair[1]]],
                "gap": round(abs(lum[worst_lum_pair[0]] - lum[worst_lum_pair[1]]), 4),
                "luminance": [round(lum[worst_lum_pair[0]], 4), round(lum[worst_lum_pair[1]], 4)],
            },
            "cvd": None if worst_pair is None else {
                "pair": [colours[worst_pair[0]], colours[worst_pair[1]]],
                "simulated": [simulate_cvd(colours[worst_pair[0]], worst_kind),
                              simulate_cvd(colours[worst_pair[1]], worst_kind)],
                "kind": worst_kind,
                "delta_e": round(worst_cvd, 3),
            },
        },
        "grayscale_ok": min_lum_gap >= leg["min_grayscale_luminance_gap"],
        "cvd_ok": worst_cvd >= threshold_cvd,
        "thresholds": {
            "min_luminance_gap": leg["min_grayscale_luminance_gap"],
            "min_cvd_delta_e_2000": threshold_cvd,
            "cvd_formula": "CIEDE2000",
        },
    }


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def figure_size_in(export: dict) -> tuple[float, float]:
    return mm_to_inch(export["width_mm"]), mm_to_inch(export["height_mm"])


def save_all(fig, out_dir: Path, stem: str, export: dict) -> dict:
    """Write every declared format and report what actually landed on disk."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    errors = []
    order = list(export["formats"])
    fail_format = str(os.environ.get("FIGURE_EXPORT_FAIL_FORMAT", "")).strip().lower()
    for fmt in order:
        target = out_dir / f"{stem}.{fmt}"
        if fail_format and fmt == fail_format:
            errors.append({"format": fmt,
                           "error": f"SimulatedExportError: controlled failpoint FIGURE_EXPORT_FAIL_FORMAT={fmt}"})
            continue
        try:
            kwargs = {}
            if fmt in ("png", "tiff"):
                kwargs["dpi"] = export["dpi"]
                if fmt == "tiff":
                    kwargs["pil_kwargs"] = {"compression": "tiff_lzw"}
            fig.savefig(target, format=fmt, **kwargs)
            written.append(
                {
                    "format": fmt,
                    "path": str(target),
                    "bytes": target.stat().st_size,
                    "vector": fmt in ("pdf", "svg"),
                }
            )
        except Exception as exc:  # noqa: BLE001 - export failure must not kill the run
            errors.append({"format": fmt, "error": f"{type(exc).__name__}: {exc}"})
    px = {
        "width_px": int(round(export["width_mm"] / 25.4 * export["dpi"])),
        "height_px": int(round(export["height_mm"] / 25.4 * export["dpi"])),
    }
    return {
        "files": written,
        "errors": errors,
        "dpi": export["dpi"],
        "physical_mm": [export["width_mm"], export["height_mm"]],
        "pixel": px,
        "ok": not errors,
    }


def write_json(path: Path, payload: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    return path


def read_json(path: Path) -> dict:
    with open(Path(path), "r", encoding="utf-8") as fh:
        return json.load(fh)


def configure_matplotlib_cache(tmp_dir: Path) -> None:
    """Keep matplotlib's cache inside the work dir so runs leave no trace elsewhere."""
    cache = Path(tmp_dir) / "mplcache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))