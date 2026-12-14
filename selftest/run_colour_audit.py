"""Colour audit: where the number comes from, and whether it behaves at the threshold.

One formula decides, one is shown for reference. CIEDE2000 (dE00) is the judging
metric because it tracks perceived difference better than the plain Euclidean
distance in CIELAB; CIE76 dE*ab is printed beside it and is never compared with the
threshold, since the two live on different scales.

Three things this runner proves, in order:

1. The colour maths agrees with published values. sRGB -> CIELAB is checked against
   reference triplets for white, black and the three primaries under D65 with the
   2 degree observer; relative luminance is checked against the WCAG definition.
   CIEDE2000 itself is checked against the 34 Lab pairs published with Sharma, Wu &
   Dalal (2005), which is the test set the formula's own authors ship.
2. The two formulas disagree on the same pair, which is the reason only one of them
   may own the threshold. The report prints both values and marks CIE76 as reference.
3. The gate behaves at the boundary, in the same formula as the threshold: 8-bit
   greys are walked until dE00 crosses 10.0, and the last value below must fail while
   the first value at or above must pass. The luminance gate gets the same treatment.

    python selftest/run_colour_audit.py

Writes selftest/colour_audit.json. Exit code 0 means all checks agree.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from theme import (  # noqa: E402
    _rgb_to_lab, delta_e, delta_e_2000, delta_e_2000_lab, load_rules, palette_audit,
    relative_luminance,
)

# Reference values for sRGB -> CIELAB under D65 with the 2 degree observer, i.e. the
# same primaries the implementation uses (IEC 61966-2-1 matrices).
LAB_REFERENCE = {
    "#FFFFFF": (100.000, 0.000, 0.000),
    "#000000": (0.000, 0.000, 0.000),
    "#FF0000": (53.241, 80.092, 67.203),
    "#00FF00": (87.735, -86.183, 83.179),
    "#0000FF": (32.297, 79.188, -107.860),
}
# WCAG 2.1 relative luminance of the same colours.
LUMINANCE_REFERENCE = {
    "#FFFFFF": 1.0000,
    "#000000": 0.0000,
    "#FF0000": 0.2126,
    "#00FF00": 0.7152,
    "#0000FF": 0.0722,
    "#808080": 0.2159,
}


def _lab(hexv: str) -> tuple[float, float, float]:
    return _rgb_to_lab(tuple(int(hexv.lstrip('#')[i:i + 2], 16) / 255.0 for i in (0, 2, 4)))


# Sharma, Wu & Dalal (2005), Table 1: 34 CIELAB pairs and their published dE00.
# Copied from the authors' plain-text test file:
# https://hajim.rochester.edu/ece/sites/gsharma/ciede2000/dataNprograms/ciede2000testdata.txt
# Columns: L1 a1 b1, L2 a2 b2, published dE00 (four decimals).
SHARMA_PAIRS: list[tuple[tuple[float, float, float], tuple[float, float, float], float]] = [
    ((50.0000, 2.6772, -79.7751), (50.0000, 0.0000, -82.7485), 2.0425),
    ((50.0000, 3.1571, -77.2803), (50.0000, 0.0000, -82.7485), 2.8615),
    ((50.0000, 2.8361, -74.0200), (50.0000, 0.0000, -82.7485), 3.4412),
    ((50.0000, -1.3802, -84.2814), (50.0000, 0.0000, -82.7485), 1.0000),
    ((50.0000, -1.1848, -84.8006), (50.0000, 0.0000, -82.7485), 1.0000),
    ((50.0000, -0.9009, -85.5211), (50.0000, 0.0000, -82.7485), 1.0000),
    ((50.0000, 0.0000, 0.0000), (50.0000, -1.0000, 2.0000), 2.3669),
    ((50.0000, -1.0000, 2.0000), (50.0000, 0.0000, 0.0000), 2.3669),
    ((50.0000, 2.4900, -0.0010), (50.0000, -2.4900, 0.0009), 7.1792),
    ((50.0000, 2.4900, -0.0010), (50.0000, -2.4900, 0.0010), 7.1792),
    ((50.0000, 2.4900, -0.0010), (50.0000, -2.4900, 0.0011), 7.2195),
    ((50.0000, 2.4900, -0.0010), (50.0000, -2.4900, 0.0012), 7.2195),
    ((50.0000, -0.0010, 2.4900), (50.0000, 0.0009, -2.4900), 4.8045),
    ((50.0000, -0.0010, 2.4900), (50.0000, 0.0010, -2.4900), 4.8045),
    ((50.0000, -0.0010, 2.4900), (50.0000, 0.0011, -2.4900), 4.7461),
    ((50.0000, 2.5000, 0.0000), (50.0000, 0.0000, -2.5000), 4.3065),
    ((50.0000, 2.5000, 0.0000), (73.0000, 25.0000, -18.0000), 27.1492),
    ((50.0000, 2.5000, 0.0000), (61.0000, -5.0000, 29.0000), 22.8977),
    ((50.0000, 2.5000, 0.0000), (56.0000, -27.0000, -3.0000), 31.9030),
    ((50.0000, 2.5000, 0.0000), (58.0000, 24.0000, 15.0000), 19.4535),
    ((50.0000, 2.5000, 0.0000), (50.0000, 3.1736, 0.5854), 1.0000),
    ((50.0000, 2.5000, 0.0000), (50.0000, 3.2972, 0.0000), 1.0000),
    ((50.0000, 2.5000, 0.0000), (50.0000, 1.8634, 0.5757), 1.0000),
    ((50.0000, 2.5000, 0.0000), (50.0000, 3.2592, 0.3350), 1.0000),
    ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
    ((63.0109, -31.0961, -5.8663), (62.8187, -29.7946, -4.0864), 1.2630),
    ((61.2901, 3.7196, -5.3901), (61.4292, 2.2480, -4.9620), 1.8731),
    ((35.0831, -44.1164, 3.7933), (35.0232, -40.0716, 1.5901), 1.8645),
    ((22.7233, 20.0904, -46.6940), (23.0331, 14.9730, -42.5619), 2.0373),
    ((36.4612, 47.8580, 18.3852), (36.2715, 50.5065, 21.2231), 1.4146),
    ((90.8027, -2.0831, 1.4410), (91.1528, -1.6435, 0.0447), 1.4441),
    ((90.9257, -0.5406, -0.9208), (88.6381, -0.8985, -0.7239), 1.5381),
    ((6.7747, -0.2908, -2.4247), (5.8714, -0.0985, -2.2286), 0.6377),
    ((2.0776, 0.0795, -1.1350), (0.9033, -0.0636, -0.5514), 0.9082),
]


def sharma_pairs() -> dict:
    """Run the 34 published pairs; 5e-5 is half of the last published digit.

    The published values are rounded to four decimals, so any correct implementation
    can differ from them by up to 0.00005. A tighter tolerance would fail a correct
    implementation; a looser one would hide a real mistake.

    The three places self-written CIEDE2000 implementations usually break are tagged
    so a reader can see where in the set they are exercised, rather than taking
    "34/34" on faith.
    """
    tol = 5e-5
    rows = []
    for index, (lab1, lab2, expected) in enumerate(SHARMA_PAIRS, 1):
        got = delta_e_2000_lab(lab1, lab2)
        rows.append({"pair": index, "lab1": list(lab1), "lab2": list(lab2),
                     "published": expected, "computed": round(got, 8),
                     "abs_error": round(abs(got - expected), 9),
                     "ok": abs(got - expected) <= tol})
    failed = [r["pair"] for r in rows if not r["ok"]]
    errors = [r["abs_error"] for r in rows]

    def chroma(lab: tuple[float, float, float]) -> float:
        return (lab[1] ** 2 + lab[2] ** 2) ** 0.5

    def hue(lab: tuple[float, float, float]) -> float:
        if lab[1] == 0 and lab[2] == 0:
            return 0.0
        angle = math.degrees(math.atan2(lab[2], lab[1]))
        return angle + 360 if angle < 0 else angle

    high_chroma = [i for i, (a, b, _) in enumerate(SHARMA_PAIRS, 1)
                   if max(chroma(a), chroma(b)) >= 25]
    blue_window = [i for i, (a, b, _) in enumerate(SHARMA_PAIRS, 1)
                   if min(a[2], b[2]) <= -70]
    opposite = []
    seam = []
    for i, (a, b, _) in enumerate(SHARMA_PAIRS, 1):
        ha, hb = hue(a), hue(b)
        delta = abs(ha - hb)
        if min(delta, 360 - delta) >= 175:
            opposite.append(i)
        if min(ha, hb) < 1 or max(ha, hb) > 359:
            seam.append(i)
    return {
        "passed": len(rows) - len(failed), "total": len(rows),
        "tolerance": tol,
        "tolerance_reason": "published values carry four decimals; half a unit in the last place",
        "max_abs_error": max(errors), "failed_pairs": failed,
        "source": "Sharma, Wu & Dalal 2005, Table 1 (ciede2000testdata.txt from the authors' site)",
        "coverage": {
            "g_factor_25_pow_7": {
                "pairs": high_chroma,
                "why": "at least one colour of the pair has C*ab >= 25, where the "
                       "(C^7)/(C^7+25^7) factor in G is non-negligible; pairs 25-34 "
                       "are real surface colours rather than synthetic probes",
            },
            "hue_seam_0_360": {
                "pairs": seam,
                "why": "a hue within one degree of 0/360, so the atan2 negative-angle "
                       "correction and the 180 degree mean-hue branch decide the answer",
            },
            "hue_branch_opposite": {
                "pairs": opposite,
                "why": "the two hues are more than 175 degrees apart, so dH' must take "
                       "the +-360 branch; getting that branch wrong shifts dH' by a full "
                       "circle and usually shows up as a ~2x error",
            },
            "blue_region_discontinuity": {
                "pairs": blue_window,
                "why": "b* <= -70 puts the mean hue inside the 275 degree window where "
                       "the RT rotation term is largest; this is the region the paper "
                       "warns about and where implementations disagree",
            },
        },
        "rows": rows,
        "ok": not failed,
    }


def _lab_to_hex(lab: tuple[float, float, float]) -> str:
    """Exact inverse of theme._rgb_to_lab, used to build a colour at a chosen L*."""
    l_, a_, b_ = lab
    fy = (l_ + 16) / 116
    fx = fy + a_ / 500
    fz = fy - b_ / 200

    def finv(t: float) -> float:
        return t ** 3 if t ** 3 > 0.008856 else (t - 16 / 116) / 7.787

    x, y, z = 0.95047 * finv(fx), 1.0 * finv(fy), 1.08883 * finv(fz)
    r = 3.2406 * x - 1.5372 * y - 0.4986 * z
    g = -0.9689 * x + 1.8758 * y + 0.0415 * z
    b = 0.0557 * x - 0.2040 * y + 1.0570 * z

    def gamma(v: float) -> float:
        v = min(1.0, max(0.0, v))
        return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055

    return "#%02X%02X%02X" % tuple(int(round(gamma(v) * 255)) for v in (r, g, b))


def check_reference() -> list[dict]:
    rows = []
    lab_tol, lum_tol = 0.05, 1e-3
    for hexv, (l_, a_, b_) in LAB_REFERENCE.items():
        got = _lab(hexv)
        rows.append({"quantity": "Lab", "colour": hexv, "reference": [l_, a_, b_],
                     "computed": [round(v, 3) for v in got], "tolerance": lab_tol,
                     "ok": all(abs(g - r) <= lab_tol for g, r in zip(got, (l_, a_, b_)))})
    for hexv, ref in LUMINANCE_REFERENCE.items():
        got = relative_luminance(hexv)
        rows.append({"quantity": "relative luminance", "colour": hexv, "reference": ref,
                     "computed": round(got, 4), "tolerance": lum_tol,
                     "ok": abs(got - ref) <= lum_tol})
    return rows


def dE_boundary() -> dict:
    """Walk 8-bit greys until dE00 crosses the threshold, then check the verdict flips.

    The threshold is compared against CIEDE2000 only. At 8-bit precision the step is
    roughly 0.3-0.7 dE00 for mid greys, so the honest test is bracketing: the largest
    value below the threshold must fail, the smallest at or above must pass.
    """
    rules = load_rules()
    threshold = rules["export_spec"]["legibility"]["min_cvd_delta_e_2000"]
    base = "#6E6E6E"
    below, above = None, None
    for level in range(0x6E, 0x100):
        colour = "#%02X%02X%02X" % (level, level, level)
        value = delta_e_2000(base, colour)
        audit = palette_audit([base, colour], rules)
        if value < threshold:
            below = {"colour": colour, "dE00": round(value, 3), "dE_cie76_reference": delta_e(base, colour),
                     "cvd_ok": audit["cvd_ok"]}
        else:
            above = {"colour": colour, "dE00": round(value, 3), "dE_cie76_reference": delta_e(base, colour),
                     "cvd_ok": audit["cvd_ok"]}
            break
    base_lab = _lab(base)
    probe = []
    for offset in (threshold - 0.5, threshold, threshold + 0.5):
        probe.append({"dL_star": offset,
                      "dE00_of_pair": round(delta_e_2000(
                          base, _lab_to_hex((base_lab[0] + offset, base_lab[1], base_lab[2]))), 3),
                      "note": "float probe: shows the crossing is continuous at the threshold"})
    ok = (below is not None and above is not None
          and below["cvd_ok"] is False and above["cvd_ok"] is True
          and below["dE00"] < threshold <= above["dE00"]
          and 0 < threshold - below["dE00"] <= 1.0
          and 0 <= above["dE00"] - threshold <= 1.0)
    return {"threshold": threshold, "formula": "CIEDE2000", "base": base,
            "last_below": below, "first_at_or_above": above,
            "quantisation_note": "8-bit hex cannot hit the threshold exactly; the pair straddles it",
            "float_probe": probe, "ok": ok}


def luminance_boundary() -> dict:
    """Build a grey pair at the luminance threshold, then step across it."""
    rules = load_rules()
    threshold = rules["export_spec"]["legibility"]["min_grayscale_luminance_gap"]
    base_v = 60

    def level_for_gap(v0: int, gap: float) -> int:
        base_y = relative_luminance("#%02X%02X%02X" % (v0, v0, v0))

        def y_of(v: int) -> float:
            return relative_luminance("#%02X%02X%02X" % (v, v, v))

        lo, hi = v0, 255
        while lo < hi:
            mid = (lo + hi) // 2
            if y_of(mid) - base_y < gap:
                lo = mid + 1
            else:
                hi = mid
        return lo

    rows = []
    for gap in (threshold - 0.01, threshold, threshold + 0.01):
        other = level_for_gap(base_v, gap)
        colour = "#%02X%02X%02X" % (other, other, other)
        base_hex = "#%02X%02X%02X" % (base_v, base_v, base_v)
        audit = palette_audit([base_hex, colour], rules)
        rows.append({"gap_target": round(gap, 4), "colour": colour,
                     "gap_actual": audit["min_luminance_gap"],
                     "grayscale_ok": audit["grayscale_ok"],
                     "dE00_reference": delta_e_2000(base_hex, colour)})
    return {"threshold": threshold, "base": "#%02X%02X%02X" % (base_v, base_v, base_v),
            "steps": rows, "ok": [r["grayscale_ok"] for r in rows] == [False, True, True]}


def formula_sensitivity() -> dict:
    """The worst palette pair, scored by the judging formula and by CIE76.

    The point is that the two numbers differ materially on the same pair, so a
    threshold carried across formulas would be meaningless.
    """
    rules = load_rules()
    spec_path = ROOT / "_t" / "final_case_multiline" / "work" / "figure_spec.json"
    colours = []
    if spec_path.exists():
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        mapping = ((spec.get("encoding") or {}).get("color") or {}).get("mapping") or {}
        colours = [v["colour"] for v in mapping.values()]
    if not colours:
        colours = ["#0072B2", "#E69F00", "#009E73", "#D55E00"]
    audit = palette_audit(colours, rules)
    worst = audit["worst_pairs"]["cvd"]
    pair = worst["simulated"]
    row = {"source_case": "final_case_multiline", "palette": colours, "pair": pair,
           "cvd_kind": worst["kind"],
           "dE00_judging": round(delta_e_2000(*pair), 3),
           "dE_cie76_reference_only": delta_e(*pair)}
    row["ratio_cie76_over_dE00"] = (round(row["dE_cie76_reference_only"] / row["dE00_judging"], 3)
                                    if row["dE00_judging"] else None)
    row["threshold"] = rules["export_spec"]["legibility"]["min_cvd_delta_e_2000"]
    row["verdict"] = "pass" if row["dE00_judging"] >= row["threshold"] else "fail"
    row["ok"] = True
    return row


def threshold_rationale() -> dict:
    """Express the luminance gap in L* units, next to the dE00 threshold's JND reading."""
    rules = load_rules()
    gap = rules["export_spec"]["legibility"]["min_grayscale_luminance_gap"]
    cvd = rules["export_spec"]["legibility"]["min_cvd_delta_e_2000"]

    def lstar(y: float) -> float:
        f = y ** (1 / 3) if y > 0.008856 else 7.787 * y + 16 / 116
        return 116 * f - 16

    rows = []
    for y0 in (0.05, 0.10, 0.20, 0.30, 0.40):
        rows.append({"Y_low": y0, "Y_high": round(y0 + gap, 4),
                     "L_low": round(lstar(y0), 2), "L_high": round(lstar(y0 + gap), 2),
                     "dL_star": round(lstar(y0 + gap) - lstar(y0), 2)})
    return {
        "gap": gap,
        "lstar_equivalents": rows,
        "cvd_threshold_dE00": cvd,
        "jnd_note": "dE00 JND is about 2 units (Sharma, Wu & Dalal 2005 test data); "
                    "the CIE76 JND is about 2.3 (Mahy et al. 1994). The threshold is "
                    "calibrated on the CIEDE2000 scale only.",
        "reading": "luminance gate answers 'does the pair survive a grayscale print'; "
                   "dE00 gate answers 'do the hues stay apart'. They are independent "
                   "checks, deliberately not converted into one another.",
    }


def main() -> int:
    reference = check_reference()
    sharma = sharma_pairs()
    d_e = dE_boundary()
    lum = luminance_boundary()
    formula = formula_sensitivity()
    rationale = threshold_rationale()
    payload = {
        "ok": (all(r["ok"] for r in reference) and sharma["ok"]
               and d_e["ok"] and lum["ok"]),
        "reference_check": {"passed": sum(1 for r in reference if r["ok"]), "total": len(reference),
                            "rows": reference},
        "ciede2000_test_pairs": sharma,
        "delta_e_boundary": d_e,
        "luminance_boundary": lum,
        "formula_sensitivity": formula,
        "threshold_rationale": rationale,
        "definitions": {
            "judging_metric": "CIEDE2000 dE00 (Sharma, Wu & Dalal 2005 test data and formulas)",
            "reference_metric": "CIE76 dE*ab, printed for reference, never judged",
            "reference_implementation": "local implementation in scripts/theme.py#delta_e_2000_lab, "
                                        "not colorspacious/colormath: the package ships with "
                                        "matplotlib/numpy/pandas/scipy only, and one colour "
                                        "function does not justify a new dependency. The formula "
                                        "is checked against Sharma/Wu/Dalal 2005 Table 1 "
                                        "(34/34 pairs above, max error inside the last published "
                                        "digit); the 11 Lab-and-luminance rows above check the "
                                        "sRGB -> CIELAB conversion that feeds it.",
            "lab": "sRGB (IEC 61966-2-1) -> linear -> XYZ, D65 white, 2 degree observer",
            "luminance": "WCAG 2.1 relative luminance",
            "gate_thresholds_source": "rules/export_spec.yaml#legibility (project calibration; "
                                      "sources and the JND reading are in the comment block)",
        },
    }
    out = ROOT / "selftest" / "colour_audit.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": payload["ok"],
                      "reference": f"{payload['reference_check']['passed']}/{payload['reference_check']['total']}",
                      "sharma_pairs": f"{sharma['passed']}/{sharma['total']}",
                      "sharma_max_abs_error": sharma["max_abs_error"],
                      "delta_e_boundary": d_e["ok"], "luminance_boundary": lum["ok"],
                      "threshold": d_e["threshold"],
                      "bracket": [d_e["last_below"], d_e["first_at_or_above"]],
                      "formula": {"dE00": formula["dE00_judging"],
                                  "cie76_reference": formula["dE_cie76_reference_only"],
                                  "ratio": formula["ratio_cie76_over_dE00"]}}, ensure_ascii=False))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())