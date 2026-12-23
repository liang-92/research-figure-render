"""Build figure_spec.json from a raw table.

The spec is the contract between "what the data is" and "what gets drawn".
Every decision below is rule-driven (rules/*.yaml); the renderer is not allowed
to re-decide anything, which is what makes the figure reproducible and
auditable element by element.

    python scripts/figure_spec.py --data data.csv --case-id demo \
        --out work/figure_spec.json --profile single_column
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))

from theme import load_rules, series_style, write_json  # noqa: E402

ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "latin-1")


# --------------------------------------------------------------------------- #
# 1. Reading
# --------------------------------------------------------------------------- #


def read_table(path: Path) -> tuple[pd.DataFrame, dict]:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"data file not found: {path}")
    log = {"path": str(path), "encoding": None, "engine": None, "bytes": path.stat().st_size}
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path)
        log.update(encoding="binary", engine="openpyxl")
        return df, log
    last = None
    for enc in ENCODINGS:
        try:
            df = pd.read_csv(path, sep=None, engine="python", encoding=enc)
            log.update(encoding=enc, engine="csv-sniff")
            return df, log
        except Exception as exc:  # noqa: BLE001 - try the next encoding
            last = exc
    raise ValueError(f"could not parse {path.name}: {last}")


# --------------------------------------------------------------------------- #
# 2. Headers, units, types
# --------------------------------------------------------------------------- #


def _natural_key(text: str):
    parts = re.split(r"(\d+)", str(text))
    return [int(p) if p.isdigit() else p.lower() for p in parts]


def natural_sort(values) -> list:
    return sorted({str(v) for v in values}, key=_natural_key)


def normalise_headers(df: pd.DataFrame, conv: dict) -> tuple[pd.DataFrame, list[dict]]:
    cfg = conv["normalisation"]
    unit_re = re.compile(conv["unit_pattern"])
    meta, seen, renames = [], {}, {}
    for raw in df.columns:
        raw = str(raw)
        if cfg["strip_bom"]:
            raw = raw.replace("\ufeff", "")
        key = raw.strip()
        unit = ""
        if cfg["strip_unit_from_header"]:
            hit = unit_re.search(key)
            if hit:
                unit = hit.group(1).strip()
                key = key[: hit.start()].strip()
        if cfg["casefold"]:
            key = key.casefold()
        key = re.sub(r"\s+", " ", key).strip() or "unnamed"
        if key in seen:
            seen[key] += 1
            key = f"{key}_{seen[key]}"
        else:
            seen[key] = 1
        renames[raw] = key
        meta.append({"raw_label": raw, "key": key, "unit": unit, "type": "unknown"})
    return df.rename(columns=renames), meta


def _parse_numeric(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float)
    cleaned = series.astype(str).str.replace(r"[,\s]", "", regex=True)
    return pd.to_numeric(cleaned, errors="coerce")


def _is_time_semantic(col: dict, conv: dict) -> bool:
    """True when a numeric column's name or unit marks it as time-like.

    Integer time points (0, 1, 2, ...) are numeric by storage but temporal by
    meaning. The name/unit check runs before the generic numeric branch so such
    a column becomes the time axis instead of a second measure.
    """
    if _role_of(col, conv) == "time":
        return True
    unit = str(col.get("unit", "") or "").strip().casefold()
    if unit in {str(u).casefold() for u in conv.get("time_units", [])}:
        return True
    key = f"{col.get('key', '')} {col.get('raw_label', '')}".casefold()
    return bool(re.search(r"(?:^|[^a-z])(?:time|date|hour|minute|second|year)(?:[^a-z]|$)", key))


def infer_types(df: pd.DataFrame, meta: list[dict], conv: dict) -> tuple[pd.DataFrame, list[dict]]:
    ti = conv["type_inference"]
    nulls = {str(v).casefold() for v in conv["normalisation"]["unify_nulls"]}
    out = df.copy()
    for col in meta:
        s = out[col["key"]]
        as_str = s.astype(str).str.strip()
        s = s.where(~as_str.str.casefold().isin(nulls), other=np.nan)
        out[col["key"]] = s
        nonnull = s.notna().sum()
        col["n_missing"] = int(s.isna().sum())
        col["n_unique"] = int(s.nunique(dropna=True))
        if nonnull == 0:
            col["type"] = "empty"
            continue
        numeric = _parse_numeric(s)
        num_ratio = float(numeric.notna().sum()) / float(nonnull)
        if num_ratio >= ti["numeric_parse_ratio"]:
            out[col["key"]] = numeric
            if _is_time_semantic(col, conv):
                col["type"] = "time"
                col["time_kind"] = "numeric"
            else:
                col["type"] = "numeric"
                col["time_kind"] = None
            col["n_unique"] = int(numeric.nunique(dropna=True))
            continue
        if pd.api.types.is_datetime64_any_dtype(s):
            col["type"] = "time"
            col["time_kind"] = "datetime"
            continue
        parsed = pd.to_datetime(s, errors="coerce", format="mixed")
        dt_ratio = float(parsed.notna().sum()) / float(nonnull)
        if dt_ratio >= ti["datetime_parse_ratio"] and col["n_unique"] > 2:
            out[col["key"]] = parsed
            col["type"] = "time"
            col["time_kind"] = "datetime"
            continue
        ratio = col["n_unique"] / max(int(nonnull), 1)
        col["type"] = "id" if ratio > ti["nominal_max_unique_ratio"] and col["n_unique"] > 12 else "nominal"
    return out, meta


# --------------------------------------------------------------------------- #
# 3. Roles and structure descriptors
# --------------------------------------------------------------------------- #


def _alias_hit(alias: str, key: str) -> int:
    """How strongly an alias names this column. Whole tokens only for Latin aliases.

    "id" is a substring of "width", so plain `in` matching makes every column whose
    name ends in *width* look like a primary key. Latin aliases must therefore match
    a whole token; CJK aliases stay substring-matched because those headers rarely
    carry separators. Returns 0 when the alias does not name the column at all, else
    the length of the matched alias (longer alias = more specific = better hit).
    """
    alias_c = alias.casefold()
    key_l = key.casefold()
    if alias_c.isascii() and "_" not in alias_c:
        tokens = [t for t in re.split(r"[^0-9a-z]+", key_l) if t]
        return len(alias_c) if alias_c in tokens else 0
    return len(alias_c) if alias_c in key_l else 0


def _role_of(col: dict, conv: dict) -> str | None:
    """First role whose alias names the column as a whole token, in fixed priority.

    Priority (time, id_key, nominal, measure) is unchanged from the earlier version;
    only the matching is, so a rename cannot silently promote a measurement to a key.
    """
    syn = conv["role_synonyms"]
    for role in ("time", "id_key", "nominal", "measure"):
        if any(_alias_hit(token, col["key"]) for token in syn[role]):
            return role
    return None


def assign_roles(df: pd.DataFrame, meta: list[dict], conv: dict,
                 forced: dict | None = None) -> dict:
    """Roles come from the data, unless the case states which columns it means.

    A case that asks "compare petal length across the three species" has already
    answered the question the role guess would otherwise make. When the case names
    a value field and a grouping field, honour them and let the selection rules run
    on that structure; guessing over them is how a figure ends up answering a
    different question than the one asked.
    """
    forced = forced or {}
    by_type = {t: [c for c in meta if c["type"] == t] for t in ("time", "numeric", "nominal", "id", "empty")}
    time_cols = by_type["time"]
    numeric = [c for c in by_type["numeric"] if _role_of(c, conv) != "id_key"]
    nominal = [
        c
        for c in by_type["nominal"]
        if conv["role_synonyms"]["id_key"].count(c["key"]) == 0 and 2 <= c["n_unique"] <= 40
    ]
    # choose y: synonym priority, then widest relative spread
    def spread(c):
        s = df[c["key"]].dropna()
        if s.empty or s.mean() == 0:
            return 0.0
        return float(s.std(ddof=1) / abs(s.mean())) if len(s) > 1 else 0.0

    priority = conv["measure_priority"]
    scored = sorted(
        numeric,
        key=lambda c: (
            -max((_alias_hit(p, c["key"]) for p in priority), default=0),
            -spread(c),
            c["key"],
        ),
    )
    y = scored[0] if scored else None
    extra_numeric = [c for c in scored[1:] if df[c["key"]].nunique() > 2]

    x_time = time_cols[0] if time_cols else None
    nominal_sorted = sorted(
        nominal,
        key=lambda c: (
            0 if 2 <= c["n_unique"] <= 8 else 1,
            -_balance(df, c["key"]),
            c["key"],
        ),
    )
    x_nom = None
    group = None
    facet_candidate = None
    if x_time is not None and nominal_sorted:
        # Time is the x axis. A small nominal factor is a series split (colour),
        # not the x axis; otherwise the temporal chart silently loses grouping.
        primary = nominal_sorted[0]
        if primary["n_unique"] <= 6:
            group = primary
            if len(nominal_sorted) > 1 and nominal_sorted[1]["n_unique"] > 6:
                facet_candidate = nominal_sorted[1]
        else:
            x_nom = primary
            if len(nominal_sorted) > 1 and nominal_sorted[1]["n_unique"] <= 6:
                group = nominal_sorted[1]
            elif len(nominal_sorted) > 1:
                facet_candidate = nominal_sorted[1]
    else:
        x_nom = nominal_sorted[0] if nominal_sorted else None
        group = nominal_sorted[1] if len(nominal_sorted) > 1 else None
        if group is not None and group["n_unique"] > 6:
            facet_candidate, group = group, None
    return {
        "y": y,
        "time": x_time,
        "x_nominal": x_nom,
        "group": group,
        "facet": facet_candidate,
        "extra_numeric": extra_numeric,
        "dropped": [c["key"] for c in by_type["empty"]],
        "forced": {k: v for k, v in forced.items() if v},
    }


def _balance(df: pd.DataFrame, col: str) -> float:
    counts = df[col].dropna().value_counts()
    if counts.empty:
        return 0.0
    return float(counts.min() / counts.max())


FIELD_ALIASES = {
    # The case may name the column the way a reader would, not the way the loader
    # keyed it: "species" / "Species" / "鸢尾种" should all find the same column.
    "species": "species",
    "class": "class",
    "cultivar": "class",
}


def _strip_unit(text: str) -> str:
    return re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", str(text)).strip().lower()


def _match_field(meta: list[dict], name: str) -> dict | None:
    if not name:
        return None
    wanted = _strip_unit(name)
    # Accept the name the case used or any name the alias table knows it by.
    names = {wanted} | {alias for alias, target in FIELD_ALIASES.items() if target == wanted}
    for c in meta:
        keys = {_strip_unit(c["key"]), _strip_unit(c.get("raw_label", "")), _strip_unit(c.get("label", ""))}
        if keys & names:
            return c
    for c in meta:
        label = _strip_unit(c.get("raw_label", ""))
        if label and any(label.startswith(n) for n in names):
            return c
    return None


def _numeric_pool(roles: dict) -> list[dict]:
    """Unique numeric role entries already known to assign_roles, in current order."""
    pool, seen = [], set()
    for item in [roles.get("y")] + list(roles.get("extra_numeric") or []):
        if isinstance(item, dict) and item.get("key") and item["key"] not in seen:
            pool.append(item)
            seen.add(item["key"])
    return pool


def _apply_field_intent(roles: dict, meta: list[dict], value_field: str | None,
                        group_field: str | None, facet_field: str | None = None,
                        x_field: str | None = None, y_field: str | None = None) -> dict:
    """Narrow the roles to the columns the case actually asks about.

    Forcing the value and grouping fields also drops the unrelated numeric columns
    from the pool: if the question is "compare petal length across species", the
    other three measurements are not candidates for the encoding, and leaving them
    in is what lets a scatter of two unrelated columns win over the comparison.

    Explicit x/y fields are carried as bound roles: a numeric x plus a nominal
    group keeps the group as a colour/series split instead of silently replacing
    the declared x axis with the grouping column.
    """
    forced = {}
    value = _match_field(meta, value_field)
    group = _match_field(meta, group_field)
    facet = _match_field(meta, facet_field)
    xhint = _match_field(meta, x_field) if x_field else None
    explicit_numeric_x = bool(xhint and xhint.get("type") in ("numeric", "time"))
    pool = _numeric_pool(roles)
    if value is not None and value["type"] in ("numeric", "time"):
        roles["y"] = value
        forced["value_field"] = value["key"]
        # The previous y must return to the candidate pool, and the new y must not
        # remain duplicated inside extra_numeric (that duplicate made a two-column
        # scatter look like a single numeric candidate).
        roles["extra_numeric"] = [c for c in pool if c["key"] != value["key"]]
        if not any(c["key"] == value["key"] for c in pool):
            roles["extra_numeric"] = [c for c in roles["extra_numeric"] if c["key"] != value["key"]]
    if facet is not None and facet.get("n_unique", 0) >= 2:
        roles["facet"] = facet
        forced["facet_field"] = facet["key"]
    if group is not None:
        forced["group_field"] = group["key"]
        # A coded category (Cultivar 1/2/3) is stored as an integer but is not a
        # measurement: treat it as the category axis, not as a second y variable.
        coded = (group["type"] == "numeric" and group.get("n_unique", 0) <= 12
                 and float(group.get("n_unique", 0) or 0) == (group.get("n_unique") or 0))
        if explicit_numeric_x and xhint is not None and group["key"] != xhint["key"]:
            # Explicit numeric x is the x axis; the declared factor becomes a
            # series/colour grouping and must not overwrite x_nominal.
            roles["group"] = group
            roles["x_nominal"] = None
            roles["extra_numeric"] = [c for c in roles.get("extra_numeric", [])
                                      if c.get("key") != group["key"]]
            forced["group_as_series"] = "color"
        elif group["type"] == "time":
            roles["time"] = group
            roles["x_nominal"] = None
            roles["group"] = None
            roles["extra_numeric"] = []
        elif group["type"] == "nominal":
            roles["x_nominal"] = group
            roles["group"] = None
            roles["time"] = None
            roles["extra_numeric"] = []
        elif coded:
            forced["group_coded_as_category"] = True
            roles["x_nominal"] = group
            roles["group"] = None
            roles["time"] = None
            roles["extra_numeric"] = []
        else:
            roles["time"] = None
            roles["x_nominal"] = None
            roles["group"] = None
            roles["extra_numeric"] = [group]
    return forced


def _axis_hint_score(col: dict, hints: list[str]) -> int:
    best = 0
    for hint in hints:
        h = str(hint).casefold()
        best = max(best, _alias_hit(h, col.get("key", "")),
                   _alias_hit(h, str(col.get("raw_label", ""))))
    return best


def _axis_error(code: str, detail: dict | str, missing_fields: list[str] | None = None) -> dict:
    return {"error": {"code": code, "detail": detail, "missing_fields": missing_fields or []}}


def _dedupe_columns(items: list[dict]) -> list[dict]:
    out, seen = [], set()
    for item in items:
        if isinstance(item, dict) and item.get("key") and item["key"] not in seen:
            out.append(item)
            seen.add(item["key"])
    return out


def _task_column_order(candidates: list[dict], task_text: str, meta: list[dict]) -> list[dict]:
    """Order numeric candidates by first mention in task text, then source order."""
    text = (task_text or "").casefold()
    def key(item):
        names = {str(item.get("key", "")).casefold(), _strip_unit(item.get("raw_label", ""))}
        hits = [text.find(name) for name in names if name and name in text]
        position = min(hits) if hits else 10 ** 9
        order = next((i for i, col in enumerate(meta) if col.get("key") == item.get("key")), 10 ** 9)
        return (position, order, item.get("key", ""))
    return sorted(candidates, key=key)


def _bind_numeric_xy(roles: dict, meta: list[dict], conv: dict, xm: dict, ym: dict,
                     task_text: str = "") -> dict:
    """Bind two distinct numeric axes and keep other numeric columns as colour candidates."""
    numeric_cols = [c for c in meta if c.get("type") == "numeric"]
    roles["y"] = ym
    roles["x_explicit"] = xm
    roles["time"] = None
    roles["x_nominal"] = None
    if isinstance(roles.get("group"), dict) and roles["group"].get("key") in (xm["key"], ym["key"]):
        roles["group"] = None
    roles["extra_numeric"] = [c for c in numeric_cols
                              if c["key"] not in (xm["key"], ym["key"])]
    return {"x_field": xm["key"], "y_field": ym["key"], "axis_binding": "case_fields"}


def apply_scatter_axis_intent(roles: dict, meta: list[dict], conv: dict,
                              task_text: str = "", x_field: str | None = None,
                              y_field: str | None = None) -> dict:
    """Bind explicit x/y fields first, then fall back to the two-numeric scatter heuristic.

    Explicit case fields win, then task-text order, then the semantic dictionary
    for independent (dose/concentration) versus dependent (response/effect)
    variables, and finally source column order. Explicit x/y are honoured on any
    table shape (including a third numeric measure or a nominal group), always
    produce distinct axes, and never raise on an exhausted candidate list: an
    unresolvable request returns a structured error naming the missing field.
    """
    xm = _match_field(meta, x_field) if x_field else None
    ym = _match_field(meta, y_field) if y_field else None
    if x_field and xm is None:
        return _axis_error("requested_field_missing",
                           {"field": "x_field", "requested": str(x_field),
                            "available": [c.get("key") for c in meta]},
                           ["x_field"])
    if y_field and ym is None:
        return _axis_error("requested_field_missing",
                           {"field": "y_field", "requested": str(y_field),
                            "available": [c.get("key") for c in meta]},
                           ["y_field"])
    if xm is not None and ym is not None and xm["key"] == ym["key"]:
        return _axis_error("axis_fields_conflict",
                           {"x_field": xm["key"], "y_field": ym["key"],
                            "reason": "x_field and y_field resolve to the same column"},
                           ["x_field", "y_field"])

    # Explicit nominal x: keep it as the categorical x axis; y/group stay distinct.
    if xm is not None and xm.get("type") not in ("numeric", "time"):
        if ym is not None:
            if ym.get("type") != "numeric":
                return _axis_error("y_field_not_numeric",
                                   {"y_field": ym["key"], "type": ym.get("type")}, ["y_field"])
            roles["y"] = ym
            roles["extra_numeric"] = [c for c in meta if c.get("type") == "numeric"
                                      and c.get("key") != ym["key"]]
        roles["x_nominal"] = xm
        roles["time"] = None
        if isinstance(roles.get("group"), dict) and roles["group"].get("key") == xm["key"]:
            roles["group"] = None
        roles["extra_numeric"] = [c for c in roles.get("extra_numeric", [])
                                  if c.get("key") != xm["key"]]
        return {"x_field": xm["key"], "y_field": (roles.get("y") or {}).get("key"),
                "axis_binding": "case_fields"}

    numeric_cols = [c for c in meta if c.get("type") == "numeric"]

    if xm is not None and ym is not None:
        if ym.get("type") != "numeric":
            return _axis_error("y_field_not_numeric", {"y_field": ym["key"], "type": ym.get("type")},
                               ["y_field"])
        return _bind_numeric_xy(roles, meta, conv, xm, ym, task_text)

    if xm is not None and ym is None:
        # Explicit x only: use an explicit/current numeric y if distinct, else a
        # deterministic candidate (axis semantics, then task order, then data order).
        current = roles.get("y")
        if isinstance(current, dict) and current.get("key") != xm["key"] and current.get("type") == "numeric":
            ym = current
        else:
            candidates = [c for c in numeric_cols if c["key"] != xm["key"]]
            if not candidates:
                return _axis_error("axis_candidate_missing",
                                   {"x_field": xm["key"], "missing_fields": ["y_field"],
                                    "numeric_columns": [c["key"] for c in numeric_cols]},
                                   ["y_field"])
            cfg = conv.get("axis_semantics") or {}
            ordered = _task_column_order(candidates, task_text, meta)
            scored = sorted(ordered, key=lambda c: (-_axis_hint_score(c, cfg.get("scatter_y", [])),
                                                     ordered.index(c)))
            ym = scored[0]
        if ym.get("type") != "numeric":
            return _axis_error("y_field_not_numeric", {"y_field": ym.get("key"), "type": ym.get("type")},
                               ["y_field"])
        if ym["key"] == xm["key"]:
            return _axis_error("axis_fields_conflict",
                               {"x_field": xm["key"], "y_field": ym.get("key"),
                                "reason": "x and y resolve to the same column"},
                               ["x_field", "y_field"])
        return _bind_numeric_xy(roles, meta, conv, xm, ym, task_text)

    if xm is None and ym is not None:
        if ym.get("type") != "numeric":
            return _axis_error("y_field_not_numeric", {"y_field": ym["key"], "type": ym.get("type")},
                               ["y_field"])
        # Keep existing structural roles when the table has a time/category axis;
        # the explicit y replaces only the measure, not the x structure.
        if (roles.get("time") is not None or roles.get("x_nominal") is not None
                or roles.get("group") is not None or roles.get("facet") is not None):
            roles["y"] = ym
            roles["extra_numeric"] = [c for c in numeric_cols if c["key"] != ym["key"]]
            return {"y_field": ym["key"], "axis_binding": "case_field"}
        candidates = [c for c in numeric_cols if c["key"] != ym["key"]]
        if not candidates:
            roles["y"] = ym
            roles["extra_numeric"] = []
            return {"y_field": ym["key"], "axis_binding": "case_field"}
        cfg = conv.get("axis_semantics") or {}
        ordered = _task_column_order(candidates, task_text, meta)
        scored = sorted(ordered, key=lambda c: (-_axis_hint_score(c, cfg.get("scatter_x", [])),
                                                 ordered.index(c)))
        xm = scored[0]
        return _bind_numeric_xy(roles, meta, conv, xm, ym, task_text)

    # No explicit x/y: the automatic two-numeric scatter binding is unchanged,
    # with duplicate candidates removed and no bare next() on a one-item pool.
    candidates = _dedupe_columns(([roles["y"]] if roles.get("y") else [])
                                 + list(roles.get("extra_numeric") or []))
    candidates = [c for c in candidates if c and c.get("type") == "numeric"]
    if (roles.get("time") is not None or roles.get("x_nominal") is not None
            or roles.get("group") is not None or roles.get("facet") is not None
            or len(candidates) != 2):
        return {}
    by_key = {c["key"]: c for c in candidates}
    keys = list(by_key)
    cfg = conv.get("axis_semantics") or {}
    x_scores = {c["key"]: _axis_hint_score(c, cfg.get("scatter_x", [])) for c in candidates}
    y_scores = {c["key"]: _axis_hint_score(c, cfg.get("scatter_y", [])) for c in candidates}
    x_top = max(keys, key=lambda k: (x_scores[k], k))
    y_top = max(keys, key=lambda k: (y_scores[k], k))
    xm = ym = None
    binding = None
    if x_scores[x_top] > 0 and y_scores[y_top] > 0 and x_top != y_top:
        xm, ym, binding = by_key[x_top], by_key[y_top], "axis_semantics"
    elif x_scores[x_top] > 0 and y_scores[x_top] == 0:
        other = next((k for k in keys if k != x_top), None)
        if other is not None and y_scores[other] > 0:
            xm, ym, binding = by_key[x_top], by_key[other], "axis_semantics"
    elif y_scores[y_top] > 0 and x_scores[y_top] == 0:
        other = next((k for k in keys if k != y_top), None)
        if other is not None and x_scores[other] > 0:
            ym, xm, binding = by_key[y_top], by_key[other], "axis_semantics"
    if xm is None or ym is None:
        text = (task_text or "").casefold()
        positions = {}
        for key, col in by_key.items():
            names = {str(col.get("key", "")).casefold(),
                     _strip_unit(col.get("raw_label", ""))}
            hits = [text.find(name) for name in names if name and name in text]
            if hits:
                positions[key] = min(hits)
        if len(positions) == 2:
            ordered_keys = sorted(positions, key=lambda k: (positions[k], k))
            xm, ym, binding = by_key[ordered_keys[0]], by_key[ordered_keys[1]], "task_order"
        else:
            order = [c["key"] for c in meta if c["key"] in by_key]
            if len(order) == 2:
                xm, ym, binding = by_key[order[0]], by_key[order[1]], "data_dictionary_order"
    if xm is None or ym is None:
        return {}
    return _bind_numeric_xy(roles, meta, conv, xm, ym, task_text) | {"axis_binding": binding or "case_fields"}


def build_descriptors(df: pd.DataFrame, roles: dict, conv: dict, ana: dict, flags: dict) -> dict:
    y = roles["y"]["key"] if roles["y"] else None
    x_nom = roles["x_nominal"]["key"] if roles["x_nominal"] else None
    group = roles["group"]["key"] if roles["group"] else None
    work = df.dropna(subset=[y]) if y else df
    numeric_keys = []
    for item in ([roles.get("y")] + list(roles.get("extra_numeric") or [])
                 + [roles.get("x_explicit")]):
        if isinstance(item, dict) and item.get("key") and item["key"] not in numeric_keys:
            numeric_keys.append(item["key"])
    if roles.get("time") and roles["time"].get("time_kind") == "numeric" \
            and roles["time"].get("key") not in numeric_keys:
        numeric_keys.append(roles["time"]["key"])
    desc = {
        "n_rows": int(len(work)),
        "has_time": roles["time"] is not None,
        "time_numeric": bool(roles["time"] and roles["time"].get("time_kind") == "numeric"),
        # Numeric-valued time columns are still numeric measures for the
        # multi-measure rules; otherwise a table with three numeric fields
        # whose first column happens to carry a time unit is forced onto a
        # single-measure line and the third field is silently dropped.
        "n_numeric": len(numeric_keys),
        "n_nominal": int(bool(x_nom)) + int(bool(group)),
        "explicit_numeric_x": bool(roles.get("x_explicit")),
        # With a time axis the nominal factor is a series split; report its level
        # count as cardinality so multiline/heatmap_time rules see the grouping.
        "cardinality": int(work[x_nom].nunique()) if x_nom else (
            int(work[group].nunique()) if roles["time"] is not None and group else 0),
        "n_levels": int(work[group].nunique()) if group else 1,
        "part_of_whole": bool(flags.get("part_of_whole", False)),
        "rows_per_level_min": int(work.groupby(x_nom).size().min()) if x_nom and len(work) else 0,
    }
    desc["cell_count"] = desc["cardinality"] * desc["n_levels"]
    desc["n_time_levels"] = int(work[roles["time"]["key"]].nunique()) if roles["time"] is not None else 0
    desc["has_replicates"] = False
    if x_nom:
        keys = [x_nom] + ([group] if group else [])
        counts = work.groupby(keys).size()
        desc["has_replicates"] = bool(counts.max() >= ana["replicates"]["min_per_cell"])
    if y:
        s = work[y].dropna()
        positive = s[s > 0]
        desc["y_span_ratio"] = float(positive.max() / positive.min()) if len(positive) > 1 else 1.0
        desc["y_min"] = float(s.min()) if len(s) else 0.0
        desc["y_max"] = float(s.max()) if len(s) else 0.0
    else:
        desc["y_span_ratio"] = 1.0
    return desc


def _cond_ok(spec_value, actual) -> bool:
    if isinstance(spec_value, bool):
        return bool(actual) is spec_value
    if isinstance(spec_value, str) and re.match(r"^(>=|<=|==|>|<)\s*-?\d+(\.\d+)?$", spec_value):
        op, num = re.match(r"^(>=|<=|==|>|<)\s*(-?\d+(?:\.\d+)?)$", spec_value).groups()
        actual_f, num_f = float(actual), float(num)
        return {
            ">=": actual_f >= num_f,
            "<=": actual_f <= num_f,
            "==": abs(actual_f - num_f) < 1e-9,
            ">": actual_f > num_f,
            "<": actual_f < num_f,
        }[op]
    return actual == spec_value


def select_chart(desc: dict, rules: dict) -> dict:
    decisions = []
    if desc.get("explicit_numeric_x") and (desc.get("n_numeric") or 0) >= 2:
        if (desc.get("n_numeric") or 0) >= 3 and (desc.get("n_rows") or 0) >= 8:
            reason = ("explicit x and y fields from task/case define a numeric scatter; "
                      "the third numeric measure is encoded as a colourbar and the declared x is retained")
            if desc.get("n_nominal"):
                reason = ("explicit x and y fields define a numeric scatter; the nominal factor is encoded "
                          "as a colour/series split and the declared x is retained")
            decisions.append({"rule": "scatter_colour_third", "clause": "explicit_numeric_x",
                              "expected": True, "actual": True, "pass": True})
            return {"chart": "scatter_colour", "rule": "scatter_colour_third",
                    "reason": reason, "trace": decisions}
        reason = ("explicit x and y fields from task/case define the numeric scatter axes; "
                  "both axes stay linear and distinct")
        if desc.get("n_nominal"):
            reason = ("explicit x and y fields define a numeric scatter; the nominal factor is encoded "
                      "as a colour/series split so the declared x axis is not replaced")
        decisions.append({"rule": "scatter_xy", "clause": "explicit_numeric_x",
                          "expected": True, "actual": True, "pass": True})
        return {"chart": "scatter", "rule": "scatter_xy", "reason": reason, "trace": decisions}
    for rule in rules["chart_selection"]["rules"]:
        ok = True
        for key, expected in rule["when"].items():
            actual = desc.get(key)
            hit = _cond_ok(expected, actual)
            decisions.append({"rule": rule["id"], "clause": key, "expected": expected, "actual": actual, "pass": hit})
            if not hit:
                ok = False
                break
        if ok:
            chart_name = rule["chart"]
            reason = rule["reason"]
            if rule["id"] == "multiline_time" and desc.get("time_numeric"):
                # Numeric time points with a nominal group belong to the line
                # family; keep the multiline series behaviour in build_spec.
                chart_name = "line"
                reason = "numeric time series split by <=6 groups: shared x axis, one line per group"
            return {"chart": chart_name, "rule": rule["id"], "reason": reason, "trace": decisions}
    return {"chart": "histogram", "rule": "fallback", "reason": "no rule matched", "trace": decisions}


# --------------------------------------------------------------------------- #
# 4. Statistics that the figure shows
# --------------------------------------------------------------------------- #


def _dispersion(values: np.ndarray, ana: dict,
                override: str | None = None) -> tuple[float, float, float, str]:
    """Centre plus the two bounds that the whisker will span.

    An explicit task-level request for SD, SEM or IQR wins over the automatic
    Shapiro-based choice; without such a request the existing rule is unchanged.
    """
    if override == "sd":
        centre = float(np.mean(values))
        spread = float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
        return centre, centre - spread, centre + spread, "sd"
    if override == "sem":
        centre = float(np.mean(values))
        spread = float(np.std(values, ddof=1) / np.sqrt(len(values))) if len(values) > 1 else 0.0
        return centre, centre - spread, centre + spread, "sem"
    if override == "iqr":
        centre = float(np.median(values))
        q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
        return centre, q1, q3, "iqr"
    normal = True
    if len(values) >= ana["normality"]["min_n"]:
        try:
            normal = stats.shapiro(values).pvalue >= ana["normality"]["alpha"]
        except Exception:  # noqa: BLE001 - degenerate input falls back to non-parametric
            normal = False
    else:
        normal = False
    if normal:
        centre = float(np.mean(values))
        sem = float(np.std(values, ddof=1) / np.sqrt(len(values))) if len(values) > 1 else 0.0
        return centre, centre - sem, centre + sem, "sem"
    centre = float(np.median(values))
    q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
    return centre, q1, q3, "iqr"


def group_summary(df: pd.DataFrame, y: str, keys: list[str], ana: dict,
                  force_mean: bool = False, dispersion_override: str | None = None) -> list[dict]:
    out = []
    for name, block in df.groupby(keys, sort=False):
        name = name if isinstance(name, tuple) else (name,)
        values = block[y].dropna().to_numpy(dtype=float)
        if values.size == 0:
            continue
        if force_mean:
            centre = float(np.mean(values))
            sem = float(np.std(values, ddof=1) / np.sqrt(values.size)) if values.size > 1 else 0.0
            lo, hi, kind = centre - sem, centre + sem, "sem"
        else:
            centre, lo, hi, kind = _dispersion(values, ana, dispersion_override)
        out.append(
            {
                "levels": [str(v) for v in name],
                "n": int(values.size),
                "centre": round(centre, 6),
                "lower": round(min(lo, centre), 6),
                "upper": round(max(hi, centre), 6),
                "dispersion": kind,
            }
        )
    out.sort(key=lambda r: [_natural_key(v) for v in r["levels"]])
    return out


def _pval(p: float) -> float:
    """Keep six significant digits: rounding a tiny p to 0.0 hides how strong it is."""
    if p is None:
        return None
    text = f"{float(p):.6g}"
    return float(text)


def _bh(pvals: list[float]) -> list[float]:
    m = len(pvals)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: pvals[i])
    adjusted = [0.0] * m
    running = 1.0
    for rank, idx in enumerate(reversed(order), start=1):
        rank_pos = m - rank + 1
        running = min(running, pvals[idx] * m / rank_pos)
        adjusted[idx] = min(1.0, running)
    return adjusted


def significance(df: pd.DataFrame, y: str, level_col: str, ana: dict, group_col: str | None = None) -> dict:
    cfg = ana["significance"]
    levels = natural_sort(df[level_col].dropna())
    if not cfg["enabled"] or len(levels) < 2 or len(levels) > cfg["max_comparisons"]:
        return {"enabled": False, "reason": "disabled or level count outside range", "pairs": []}
    control = levels[0] if cfg["control"] == "first_level" else cfg["control"].split(":", 1)[1]
    if control not in levels:
        control = levels[0]
    pairs, pvals = [], []
    for lvl in levels:
        if lvl == control:
            continue
        a = df.loc[df[level_col].astype(str) == lvl, y].dropna().to_numpy(dtype=float)
        b = df.loc[df[level_col].astype(str) == control, y].dropna().to_numpy(dtype=float)
        if a.size < cfg["min_group_n"] or b.size < cfg["min_group_n"]:
            pairs.append({"a": lvl, "b": control, "n_a": int(a.size), "n_b": int(b.size),
                          "method": "skipped", "p": None, "p_adj": None, "untested": True,
                          "note": "n below minimum"})
            pvals.append(1.0)
            continue
        normal = all(
            stats.shapiro(v).pvalue >= ana["normality"]["alpha"] if len(v) >= ana["normality"]["min_n"] else False
            for v in (a, b)
        )
        if normal:
            res = stats.ttest_ind(a, b, equal_var=False)
            method = cfg["test_normal"]
        else:
            res = stats.mannwhitneyu(a, b, alternative="two-sided")
            method = cfg["test_nonnormal"]
        p = float(res.pvalue)
        pairs.append({"a": lvl, "b": control, "n_a": int(a.size), "n_b": int(b.size),
                      "method": method, "p": _pval(p), "p_adj": None})
        pvals.append(p)
    adj = _bh(pvals)
    for pair, q in zip(pairs, adj):
        pair["p_adj"] = _pval(float(q))
    letters = {control: "a"}
    nxt = ord("b")
    for pair in pairs:
        if pair.get("untested"):
            continue
        if pair["p_adj"] is None:
            continue
        if pair["p_adj"] < cfg["alpha"]:
            letters[pair["a"]] = chr(nxt)
            nxt += 1
        else:
            letters[pair["a"]] = "a"
    return {
        "enabled": True,
        "control": control,
        "correction": cfg["correction"],
        "alpha": cfg["alpha"],
        "pairs": pairs,
        "letters": dict(sorted(letters.items())),
        "legend_text": "shared letter = not significantly different from control (BH-adjusted); "
        "no letter = not tested (n below minimum)",
    }


# --------------------------------------------------------------------------- #
# 5. Spec assembly
# --------------------------------------------------------------------------- #


def fd_edges(values: np.ndarray) -> list[float]:
    """Freedman-Diaconis bin edges, clamped to 5..40 bins.

    Written once and reused by the renderer and by qc.py so the bin count on the
    figure can be re-derived from the raw data during audit.
    """
    values = np.asarray(values, dtype=float)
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
    return [round(float(e), 6) for e in np.linspace(values.min(), values.max(), bins + 1)]


def _axes_spec(desc: dict, chart: str, y_meta: dict, ana: dict, x_meta: dict | None, log_y: bool | None) -> dict:
    span = desc.get("y_span_ratio", 1.0)
    auto_log = (
        log_y is None
        and span >= ana["axis"]["auto_log_span_ratio"]
        and desc.get("y_min", 0) > 0
        and ana["axis"]["auto_log_min_positive"]
    )
    use_log = bool(log_y) if log_y is not None else bool(auto_log)
    zero_base = chart in ana["axis"]["zero_baseline_charts"] and not use_log
    pad = ana["axis"]["y_pad_frac"]
    ymin, ymax = desc.get("y_min", 0.0), desc.get("y_max", 1.0)
    if zero_base:
        # Bars are measured from zero, but a zero baseline must never clip negative
        # values: the axis has to contain the data or the bars below zero disappear.
        lower = 0.0 if ymin >= 0 else round(ymin * (1 + pad), 6)
        limits = [lower, round(ymax * (1 + ana["axis"]["y_top_headroom_frac"]), 6)]
    elif use_log:
        limits = [round(max(ymin * (1 - pad), ymin / 2 if ymin > 0 else ymin), 6), round(ymax * (1 + pad), 6)]
    else:
        span_v = ymax - ymin
        limits = [round(ymin - span_v * pad, 6), round(ymax + span_v * pad, 6)]
    return {
        "x": {
            "field": (x_meta or {}).get("key"),
            "label": _label(x_meta) if x_meta else "",
            "scale": (
                "linear" if desc.get("time_numeric") and x_meta and x_meta.get("type") == "time"
                else "datetime" if desc.get("has_time")
                else "linear" if x_meta and x_meta.get("type") == "numeric"
                else "categorical"
            ),
            "limits": None,
            "tick_rotation_deg": 0,
        },
        "y": {
            "field": y_meta["key"],
            "label": _label(y_meta),
            "scale": "log" if use_log else "linear",
            "limits": limits,
            "zero_baseline": zero_base,
            "log_reason": (
                "auto: data span ratio %.1f >= %.1f" % (span, ana["axis"]["auto_log_span_ratio"])
                if auto_log
                else ("declared" if use_log else None)
            ),
        },
    }


def _label(meta: dict | None) -> str:
    if not meta:
        return ""
    label = meta["raw_label"].strip()
    if meta.get("unit") and meta["unit"] not in label:
        label = f"{label} ({meta['unit']})"
    return label


def _role_inference(meta: list[dict], roles: dict, chart_type: str, chart: dict,
                    df: pd.DataFrame) -> dict:
    """Record why each source field got its role, not only the final mapping."""
    role_by_key = {}
    for role_name in ("x", "y", "color", "facet"):
        meta_item = None
        if role_name == "x":
            meta_item = None
        role_by_key.setdefault(role_name, [])
    chosen = {}
    for name in ("y", "x_explicit", "x_nominal", "group", "facet", "time"):
        item = roles.get(name)
        if isinstance(item, dict) and item.get("key"):
            chosen[item["key"]] = "x" if name == "x_explicit" else name
    for item in roles.get("extra_numeric") or []:
        chosen.setdefault(item["key"], "extra_numeric")
    forced = roles.get("forced") or {}
    fields = []
    for col in meta:
        key = col["key"]
        role = chosen.get(key, "unused")
        if key in set(v for v in forced.values() if isinstance(v, str)):
            basis = "explicit_case_or_task_field"
        elif role == "time":
            basis = f"time_semantic:type={col.get('type')},time_kind={col.get('time_kind', 'calendar')}"
        elif role == "y":
            basis = f"numeric_measure_priority:type={col.get('type')},n_unique={col.get('n_unique')},unit={col.get('unit', '')}"
        elif role in ("x_nominal", "group", "facet"):
            basis = (f"nominal_structure:type={col.get('type')},n_unique={col.get('n_unique')},"
                     f"chart={chart_type},rule={chart.get('rule')}")
        elif role == "extra_numeric":
            basis = (f"numeric_axis_or_colour:type={col.get('type')},n_unique={col.get('n_unique')},"
                     f"axis_binding={forced.get('axis_binding', 'rule')}")
        else:
            basis = f"not_used_by_chart_family:{chart_type}"
        fields.append({
            "field": key, "raw_label": col.get("raw_label"), "type": col.get("type"),
            "unit": col.get("unit", ""), "role": role, "basis": basis,
        })
    return {
        "policy_source": "rules/field_conventions.yaml + explicit case/task fields",
        "chart_type": chart_type, "chart_rule": chart.get("rule"),
        "axis_binding": forced.get("axis_binding"), "fields": fields,
    }


def build_spec(
    df: pd.DataFrame,
    meta: list[dict],
    roles: dict,
    desc: dict,
    chart: dict,
    rules: dict,
    case_id: str,
    profile: str,
    flags: dict,
) -> dict:
    conv, ana = rules["field_conventions"], rules["analysis"]
    y_meta = roles["y"]
    chart_type = chart["chart"]
    # Integer/numeric time points are temporal by meaning. Keep the line-family
    # legacy contract (`line`), while preserving the
    # multiline series behaviour when a nominal group is present.
    multiline_rule = chart.get("rule") == "multiline_time"
    if chart_type == "multiline" and multiline_rule and (roles.get("time") or {}).get("time_kind") == "numeric":
        chart_type = "line"
    time_meta, nom_meta, grp_meta = roles["time"], roles["x_nominal"], roles["group"]
    extras = roles["extra_numeric"]
    x_explicit = roles.get("x_explicit")
    threshold = conv["facets"]["threshold_levels"]

    # Field roles are resolved per chart family. A time axis always takes the
    # time column, and a high-cardinality factor becomes a facet instead of a
    # colour ramp, because nine hues are not separable in print.
    x_meta, color_meta, facet_meta = None, None, roles["facet"]
    numeric_x = False
    if chart_type in ("line", "multiline"):
        x_meta = time_meta
        # A single nominal factor is the series split for a multi-line chart; with
        # two factors the second one splits and the first facets.
        multi_series = chart_type == "multiline" or multiline_rule
        color_meta = (grp_meta or nom_meta) if multi_series else None
        if multi_series and grp_meta is None:
            facet_meta = None
        if nom_meta is not None and nom_meta["n_unique"] > threshold and grp_meta is not None:
            facet_meta = nom_meta
            color_meta = None
    elif chart_type in ("bar", "bar_error", "hbar", "violin"):
        x_meta = nom_meta
    elif chart_type in ("grouped_bar", "heatmap"):
        x_meta = nom_meta
        color_meta = grp_meta
    elif chart_type == "heatmap_time":
        x_meta = time_meta
        color_meta = None
        facet_meta = None
    elif chart_type in ("scatter", "scatter_colour"):
        x_meta = x_explicit or (extras[0] if extras else (time_meta or nom_meta))
        numeric_x = True
        if grp_meta is not None and grp_meta.get("type") == "nominal":
            color_meta = grp_meta
        elif x_explicit is not None:
            remaining = [c for c in extras if c.get("key") not in
                         (x_meta.get("key") if x_meta else None, y_meta.get("key") if y_meta else None)]
            if chart_type == "scatter_colour" and remaining:
                color_meta = remaining[0]
        elif chart_type == "scatter_colour" and len(extras) > 1:
            color_meta = extras[1]
    elif chart_type == "histogram":
        x_meta = None

    exp = dict(rules["export_spec"]["profiles"][profile])
    exp.update({"formats": rules["export_spec"]["formats"]["vector"] + rules["export_spec"]["formats"]["raster"]})

    encoding = {
        "x": {"field": x_meta["key"] if x_meta else None, "type": (x_meta or {}).get("type")},
        "y": {"field": y_meta["key"], "type": "numeric", "unit": y_meta.get("unit", "")},
    }
    if chart_type == "heatmap_time" and nom_meta is not None:
        encoding["row"] = {"field": nom_meta["key"], "type": "nominal", "label": _label(nom_meta)}
    if color_meta is not None and color_meta.get("type") == "nominal":
        levels = natural_sort(df[color_meta["key"]])
        palette = [series_style(i, rules) for i in range(len(levels))]
        encoding["color"] = {
            "field": color_meta["key"],
            "type": "nominal",
            "levels": levels,
            "mapping": {
                lvl: {"colour": palette[i]["colour"], "marker": palette[i]["marker"]}
                for i, lvl in enumerate(levels)
            },
        }
    elif color_meta is not None:
        s = df[color_meta["key"]].dropna()
        encoding["color"] = {
            "field": color_meta["key"],
            "type": "continuous",
            "range": [round(float(s.min()), 6), round(float(s.max()), 6)],
            "cmap": rules["palette"]["sequential"],
        }

    panel = {"mode": "single", "by": None, "grid": None}
    if facet_meta is not None and chart_type in ("line", "multiline"):
        levels = natural_sort(df[facet_meta["key"]])
        cols = min(conv["facets"]["max_cols"], max(1, len(levels)))
        panel = {
            "mode": "facet_wrap",
            "by": facet_meta["key"],
            "levels": levels,
            "grid": [int(np.ceil(len(levels) / cols)), cols],
            "share_y": conv["facets"]["share_y"],
        }

    annotations = {"error_bar": None, "significance": None, "n_labels": {}, "panel_labels": panel["mode"] != "single"}
    summary = []
    summary_charts = ("bar", "bar_error", "hbar", "grouped_bar", "line", "multiline", "violin",
                      "heatmap", "heatmap_time")
    if y_meta is not None and chart_type in summary_charts:
        keys = []
        if panel["mode"] != "single" and panel.get("by"):
            keys.append(panel["by"])
        if chart_type == "heatmap_time":
            # The heatmap-time cell is indexed by (row level, time point); this is
            # the same order as axes.y / axes.x and is recomputed by verify_figure.py.
            if nom_meta is not None:
                keys.append(nom_meta["key"])
            if x_meta is not None:
                keys.append(x_meta["key"])
        else:
            if x_meta is not None:
                keys.append(x_meta["key"])
            if color_meta is not None and color_meta.get("type") == "nominal" and chart_type in (
                "grouped_bar", "multiline", "heatmap", "line"
            ):
                keys.append(color_meta["key"])
        summary = group_summary(df, y_meta["key"], keys, ana,
                                force_mean=chart_type in ("heatmap", "heatmap_time"),
                                dispersion_override=flags.get("dispersion")) if keys else []
        kinds = sorted({r["dispersion"] for r in summary})
        has_error_bars = (
            chart_type in ("bar_error", "hbar", "line", "multiline", "violin")
            or (chart_type == "grouped_bar" and any(r["n"] > 1 for r in summary))
        )
        if has_error_bars:
            annotations["error_bar"] = {
                "kind": kinds[0] if kinds else "sem",
                "definition": ana["dispersion"]["definition_text"].get(kinds[0] if kinds else "sem", ""),
                "values": [
                    {"levels": r["levels"], "lower": r["lower"], "upper": r["upper"], "n": r["n"]}
                    for r in summary
                ],
            }
        annotations["n_labels"] = {"/".join(r["levels"]): r["n"] for r in summary}

    if y_meta is not None and chart_type in ("bar", "bar_error", "grouped_bar"):
        sig = significance(df, y_meta["key"], x_meta["key"], ana)
        annotations["significance"] = sig

    if y_meta is not None and chart_type == "histogram":
        values = df[y_meta["key"]].dropna().to_numpy(dtype=float)
        edges = fd_edges(values)
        annotations["bins"] = {
            "rule": "freedman-diaconis, clamped to 5..40 bins",
            "edges": [round(float(e), 6) for e in edges],
            "count": int(len(edges) - 1),
        }

    axes = _axes_spec(desc, chart_type, y_meta, ana, x_meta, flags.get("log_y"))
    if numeric_x and x_meta is not None:
        xv = df[x_meta["key"]].dropna().to_numpy(dtype=float)
        if xv.size:
            pad = ana["axis"]["y_pad_frac"]
            span_x = float(xv.max() - xv.min()) or 1.0
            axes["x"]["limits"] = [round(float(xv.min()) - span_x * pad, 6),
                                   round(float(xv.max()) + span_x * pad, 6)]
            axes["x"]["label"] = _label(x_meta)
        axes["x"]["scale"] = "linear"

    if chart_type in ("heatmap", "heatmap_time"):
        cell_values = df[y_meta["key"]].dropna().to_numpy(dtype=float)
        # Renderer rows: nominal x for two-way heatmap, row field for time heatmap.
        # Renderer columns: colour/group field for two-way heatmap, time for time heatmap.
        row_meta = nom_meta if chart_type == "heatmap_time" else x_meta
        axes["y"] = {
            "field": (row_meta or {}).get("key"),
            "label": _label(row_meta),
            "scale": "categorical",
            "limits": None,
            "zero_baseline": False,
        }
        if chart_type == "heatmap_time":
            axes["x"] = {
                "field": x_meta["key"],
                "label": _label(x_meta),
                "scale": "linear" if desc.get("time_numeric") else "datetime",
                "limits": None,
                "tick_rotation_deg": 0,
            }
        else:
            axes["x"] = {
                "field": (color_meta or {}).get("key"),
                "label": _label(color_meta),
                "scale": "categorical",
                "limits": None,
                "tick_rotation_deg": 0,
            }
        axes["color"] = {
            "label": _label(y_meta),
            "limits": [round(float(cell_values.min()), 6), round(float(cell_values.max()), 6)],
            "cmap": rules["palette"]["sequential"],
            "outline_pt": rules["palette"]["colorbar"]["outline_pt"],
        }

    if y_meta is not None and chart_type in ("heatmap", "heatmap_time"):
        row_f, col_f = axes["y"]["field"], axes["x"]["field"]
        filled = int(df.dropna(subset=[y_meta["key"]]).groupby([row_f, col_f]).ngroups)
        full = int(df[row_f].nunique() * df[col_f].nunique())
        annotations["missing_cells"] = {"missing": int(max(full - filled, 0)), "total": full,
                                       "render": "grey fill, never blank white"}

    if chart_type == "histogram":
        # A histogram puts the measured quantity on x and the bin count on y, so the
        # unit travels with x. Labelling the count axis "Count" is enough; it never
        # carries a unit.
        axes["x"]["field"] = y_meta["key"]
        axes["x"]["label"] = _label(y_meta)
        axes["x"]["scale"] = "linear"
        axes["x"]["limits"] = list(axes["y"]["limits"])
        axes["y"]["field"] = None
        axes["y"]["label"] = "Count"
        axes["y"]["scale"] = "linear"
        axes["y"]["zero_baseline"] = True
        bins = annotations.get("bins") or {}
        heights = np.histogram(df[y_meta["key"]].dropna().to_numpy(dtype=float),
                               bins=np.asarray(bins.get("edges", []), dtype=float))[0] if bins.get("edges") else None
        top = float(heights.max()) if heights is not None and heights.size else 1.0
        axes["y"]["limits"] = [0.0, round(top * (1 + ana["axis"]["y_top_headroom_frac"]), 6)]

    if chart_type == "violin":
        if x_meta is None:
            # One distribution: the single violin is the whole sample, so the tick is
            # the variable itself and n is that sample size.
            axes["x"]["label"] = "sample"
            annotations["n_labels"] = {"all": int(df[y_meta["key"]].notna().sum())}
            annotations["single_distribution"] = True

    legend = {"show": legend_show(chart_type, color_meta),
              "title": _label(color_meta) if color_meta else None,
              "entries": encoding.get("color", {}).get("levels", []) if legend_show(chart_type, color_meta) else []}

    role_by_key = {}
    for role_name, role_meta in (("x", x_meta), ("y", y_meta), ("color", color_meta), ("facet", facet_meta)):
        if role_meta is not None:
            role_by_key[role_meta["key"]] = role_name
    data_dictionary = [
        {
            "key": m["key"], "raw_label": m.get("raw_label"), "unit": m.get("unit", ""),
            "type": m.get("type"), "role": role_by_key.get(m["key"]),
            "n_unique": m.get("n_unique"), "n_missing": m.get("n_missing"),
        }
        for m in meta
    ]
    unused_columns = [entry["key"] for entry in data_dictionary if entry.get("role") is None]
    axis_mapping = {
        "x": {
            "field": x_meta["key"] if x_meta else None,
            "label": _label(x_meta) if x_meta else "",
            "unit": (x_meta or {}).get("unit", ""),
            "type": (x_meta or {}).get("type"),
            "scale": axes["x"].get("scale"),
            "limits": axes["x"].get("limits"),
        },
        "y": {
            "field": y_meta["key"] if y_meta else None,
            "label": _label(y_meta) if y_meta else "",
            "unit": (y_meta or {}).get("unit", ""),
            "type": "numeric",
            "scale": axes["y"].get("scale"),
            "limits": axes["y"].get("limits"),
        },
    }

    spec = {
        "spec_version": "1.0",
        "case_id": case_id,
        "source": {
            "path": desc.get("source_path"),
            "sha256": desc.get("source_sha256"),
            "rows_read": int(desc.get("rows_read", len(df))),
            "rows_used": int(desc["n_rows"]),
            "columns": [m["key"] for m in meta],
        },
        "structure": {
            "chart_family": _family(chart_type),
            "descriptors": {k: v for k, v in desc.items() if k not in ("source_path", "source_sha256", "rows_read")},
            "roles": {
                "x": x_meta["key"] if x_meta else None,
                "y": y_meta["key"] if y_meta else None,
                "color": color_meta["key"] if color_meta else None,
                "facet": facet_meta["key"] if facet_meta else None,
                "group": grp_meta["key"] if grp_meta else None,
                "explicit_x": x_explicit["key"] if x_explicit else None,
                "dropped_empty": roles["dropped"],
                "unused_columns": unused_columns,
                "forced": roles.get("forced", {}),
            },
            "role_inference": _role_inference(meta, roles, chart_type, chart, df),
        },
        "unused_columns": unused_columns,
        "chart": {"type": chart_type, "rule": chart["rule"], "reason": chart["reason"], "trace": chart["trace"]},
        "encoding": encoding,
        "axes": axes,
        "panel": panel,
        "legend": legend,
        "annotations": annotations,
        "summary": summary,
        "export": exp,
        "labels": {
            "x": axes["x"]["label"],
            "y": axes["y"]["label"],
            "color": _label(color_meta) if color_meta else None,
            "caption": _caption(chart_type, y_meta, x_meta, color_meta, annotations, desc),
        },
        "provenance": {
            "rules": sorted(rules.keys()),
            "float_format": ana["determinism"]["float_format"],
            "seed": ana["determinism"]["seed"],
            "generated_by": "figure_spec.py",
        },
        "data_dictionary": data_dictionary,
        "axis_mapping": axis_mapping,
    }
    return spec


def legend_show(chart_type: str, color_meta) -> bool:
    if not color_meta:
        return False
    if color_meta.get("type") == "nominal":
        return chart_type in ("multiline", "line", "scatter_colour", "scatter", "grouped_bar")
    return chart_type in ("multiline", "line", "scatter_colour", "grouped_bar")


def _family(chart_type: str) -> str:
    return {
        "bar": "categorical",
        "bar_error": "categorical",
        "hbar": "categorical",
        "grouped_bar": "categorical_two_way",
        "heatmap": "categorical_two_way",
        "line": "temporal",
        "multiline": "temporal",
        "scatter": "relational",
        "scatter_colour": "relational",
        "violin": "distribution",
        "histogram": "distribution",
    }.get(chart_type, "other")


def _caption(chart_type, y_meta, x_meta, color_meta, annotations, desc) -> str:
    y_label = y_meta["raw_label"] if y_meta else "value"
    if chart_type in ("heatmap", "heatmap_time"):
        text = f"{y_label} across levels and time points; cell colour is the mean of n observations."
        miss = annotations.get("missing_cells")
        if miss and miss["missing"]:
            text += f" Grey cells have no observation ({miss['missing']} of {miss['total']})."
    else:
        parts = [f"{chart_type.replace('_', ' ')} of {y_label}"]
        if x_meta:
            parts.append(f"by {x_meta['raw_label']}")
        if color_meta:
            parts.append(f"split by {color_meta['raw_label']}")
        text = " ".join(parts) + "."
    eb = annotations.get("error_bar")
    if eb:
        text += f" Marks show {eb['definition']}."
    sig = annotations.get("significance")
    if sig and sig.get("enabled"):
        text += f" Differences vs {sig['control']} tested with BH-adjusted pairwise tests (alpha={sig['alpha']})."
    text += " " + _n_phrase(annotations, desc)
    return text


def _n_phrase(annotations: dict, desc: dict) -> str:
    """Caption must stand alone: spell the sample size out instead of pointing elsewhere."""
    eb = annotations.get("error_bar") or {}
    pairs = eb.get("values") or []
    if pairs and all("n" in p for p in pairs):
        items = [f"{'/'.join(map(str, p['levels']))} n={p['n']}" for p in pairs]
        if len(items) <= 4:
            return "Sample size: " + ", ".join(items) + "."
        ns = [p["n"] for p in pairs]
        return f"Sample size: {len(pairs)} levels, n={min(ns)}-{max(ns)}." if min(ns) != max(ns) \
            else f"Sample size: n={ns[0]} per level ({len(pairs)} levels)."
    single = annotations.get("n_labels") or {}
    if single.get("all"):
        return f"Sample size: n={single['all']}."
    rows = int(desc.get("n_rows", 0) or 0)
    return f"Sample size: n={rows} rows."


def _requested_dispersion(task_text: str) -> str | None:
    """Honour an explicit dispersion wording in task.md; otherwise keep the rule default."""
    text = (task_text or "").casefold()
    if not text:
        return None
    if re.search(r"(?:\bsd\b|标准差|standard\s+deviation)", text):
        return "sd"
    if re.search(r"(?:sem\b|标准误|standard\s+error)", text):
        return "sem"
    if re.search(r"(?:\biqr\b|四分位距|interquartile)", text):
        return "iqr"
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="build figure_spec.json from a raw table")
    ap.add_argument("--data", required=True)
    ap.add_argument("--case-id", default="case")
    ap.add_argument("--out", required=True)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--part-of-whole", action="store_true")
    ap.add_argument("--log-y", action="store_true")
    ap.add_argument("--value-field", default=None, help="column the case asks about")
    ap.add_argument("--group-field", default=None, help="column the case groups by")
    ap.add_argument("--x-field", default=None, help="explicit scatter x column")
    ap.add_argument("--y-field", default=None, help="explicit scatter y column")
    ap.add_argument("--facet-field", default=None, help="explicit facet/panel column")
    ap.add_argument("--task", default=None, help="task.md used for axis semantics")
    ap.add_argument("--rules", default=None)
    args = ap.parse_args(argv)

    from run_case import _validate_input
    invalid = _validate_input(Path(args.data))
    if invalid is not None:
        payload = {"ok": False, "error": invalid["code"], "detail": invalid.get("detail")}
        write_json(Path(args.out), payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 2

    rules = load_rules(args.rules)
    profile = args.profile or rules["export_spec"]["default_profile"]
    df, read_log = read_table(Path(args.data))
    df, meta = normalise_headers(df, rules["field_conventions"])
    df, meta = infer_types(df, meta, rules["field_conventions"])
    roles = assign_roles(df, meta, rules["field_conventions"])
    forced = _apply_field_intent(roles, meta, args.value_field, args.group_field, args.facet_field,
                                  x_field=args.x_field, y_field=args.y_field)
    task_text = ""
    if args.task and Path(args.task).is_file():
        try:
            task_text = Path(args.task).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            task_text = ""
    scatter_forced = apply_scatter_axis_intent(
        roles, meta, rules["field_conventions"], task_text=task_text,
        x_field=args.x_field, y_field=args.y_field,
    )
    if isinstance(scatter_forced, dict) and scatter_forced.get("error"):
        payload = {"ok": False, "error": "axis_field_invalid",
                   "detail": scatter_forced["error"].get("detail"),
                   "missing_fields": scatter_forced["error"].get("missing_fields", []),
                   "code": scatter_forced["error"].get("code")}
        write_json(Path(args.out), payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 4
    forced.update(scatter_forced)
    roles["forced"] = forced
    if roles["y"] is None:
        payload = {"ok": False, "error": "no numeric measure column found", "columns": [m["key"] for m in meta]}
        write_json(Path(args.out), payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 3
    flags = {"part_of_whole": args.part_of_whole, "log_y": True if args.log_y else None,
             "dispersion": _requested_dispersion(task_text)}
    desc = build_descriptors(df, roles, rules["field_conventions"], rules["analysis"], flags)
    desc["source_path"] = str(Path(args.data).resolve())
    desc["source_sha256"] = hashlib.sha256(Path(args.data).read_bytes()).hexdigest()
    desc["rows_read"] = int(len(df))
    chart = select_chart(desc, rules)
    spec = build_spec(df, meta, roles, desc, chart, rules, args.case_id, profile, flags)
    spec["source"]["read_log"] = read_log
    spec["source"]["columns_meta"] = meta
    write_json(Path(args.out), spec)
    print(json.dumps({"ok": True, "chart": chart["chart"], "rule": chart["rule"], "spec": str(Path(args.out))},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())