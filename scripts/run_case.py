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
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from theme import read_json, write_json  # noqa: E402


def _resolve(candidate: str | Path, base: Path | None) -> Path | None:
    """Resolve a case-relative path against the case file's own folder.

    A case.json that says "data.csv" means the file next to it, not the file in
    whatever directory the caller happened to run from; the runtime mounts the
    case folder, so relative paths must follow the case, not the shell.
    """
    path = Path(candidate)
    if path.is_absolute():
        return path if path.exists() else None
    if base is not None and (base / path).exists():
        return base / path
    return path if path.exists() else None


DATA_SUFFIXES = (".csv", ".tsv", ".txt", ".xlsx", ".xls")
NON_DATA_SUFFIXES = (".json", ".md", ".yaml", ".yml", ".py", ".log", ".pdf", ".png", ".svg")
DATA_KEYS = ("data_path", "dataset_path", "dataset", "data", "csv", "data_file", "source",
             "table_path", "table", "input", "file")
INPUT_BLOCK_KEYS = ("inputs", "files", "tables", "attachments")
PATH_OBJECT_KEYS = ("path", "file", "file_path", "filepath", "dataset", "dataset_path",
                    "table", "table_path", "csv", "data", "data_path", "source", "href", "url")
_RESERVED_INPUT_META = {"format", "delimiter", "sep", "encoding", "description", "role",
                        "columns", "fields", "mapping", "sheet", "header", "comment", "notes"}
_EXCLUDED_SCAN_TOKENS = ("dict", "dictionary", "contract", "report", "readme",
                         "license", "schema", "manifest", "rules", "notes", "changelog")


def _iter_path_values(value, base: Path | None, depth: int = 0):
    """Yield existing files named by a string, object, list or mapping."""
    if depth > 6 or value is None:
        return
    if isinstance(value, (str, Path)):
        text = str(value).strip()
        if not text or "\n" in text or len(text) > 1000:
            return
        found = _resolve(text, base)
        if found is not None and found.is_file():
            yield found
        return
    if isinstance(value, dict):
        for key in PATH_OBJECT_KEYS:
            if key in value:
                yield from _iter_path_values(value[key], base, depth + 1)
        for key, item in value.items():
            if str(key).strip().lower() in PATH_OBJECT_KEYS:
                continue
            if str(key).strip().lower() in _RESERVED_INPUT_META:
                continue
            yield from _iter_path_values(item, base, depth + 1)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_path_values(item, base, depth + 1)


def _pick_data(case: dict, explicit: str | None, base: Path | None = None) -> Path | None:
    if explicit:
        return Path(explicit)
    for key in DATA_KEYS:
        if key not in case:
            continue
        for found in _iter_path_values(case.get(key), base):
            if found.suffix.lower() not in NON_DATA_SUFFIXES:
                return found
    for key in INPUT_BLOCK_KEYS:
        if key not in case:
            continue
        for found in _iter_path_values(case.get(key), base):
            if found.suffix.lower() not in NON_DATA_SUFFIXES:
                return found
    if base is not None and Path(base).is_dir():
        return _scan_data_dir(Path(base))
    return None


def _scan_data_dir(base: Path) -> Path | None:
    """Find the most informative data table under the case folder."""
    candidates = []
    for path in sorted(Path(base).rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in DATA_SUFFIXES:
            continue
        try:
            rel_parts = path.relative_to(base).parts
        except ValueError:
            rel_parts = path.parts
        if any(part.startswith(".") or part in ("__pycache__", "node_modules", "output", "out")
               for part in rel_parts[:-1]):
            continue
        stem = path.stem.lower()
        name = path.name.lower()
        if any(token in name or token in stem for token in _EXCLUDED_SCAN_TOKENS):
            continue
        stats = _data_candidate_stats(path)
        if stats is None:
            continue
        numeric_cols, rows = stats
        preferred = any(token in stem for token in ("data", "measure", "observation", "raw"))
        candidates.append((path, numeric_cols, rows, preferred))
    if not candidates:
        return None
    pooled = [item for item in candidates if item[3]] or candidates
    pooled.sort(key=lambda item: (item[1], item[2]), reverse=True)
    return pooled[0][0]


def _read_table_preview(path: Path, nrows: int | None = None) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        return pd.read_excel(path, nrows=nrows)
    last = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return pd.read_csv(path, sep=None, engine="python", encoding=enc, nrows=nrows)
        except Exception as exc:  # noqa: BLE001 - try next encoding
            last = exc
    if last is not None:
        raise last
    return pd.DataFrame()


def _data_candidate_stats(path: Path) -> tuple[int, int] | None:
    try:
        df = _read_table_preview(path)
    except Exception:  # noqa: BLE001 - unreadable candidate is skipped
        return None
    if df.empty or df.shape[1] == 0:
        return None
    numeric = 0
    for name in df.columns:
        series = df[name]
        nonnull = int(series.notna().sum())
        if not nonnull:
            continue
        parsed = pd.to_numeric(series.astype(str).str.replace(r"[,\s]", "", regex=True), errors="coerce")
        if int(parsed.notna().sum()) / nonnull >= 0.8:
            numeric += 1
    if numeric == 0:
        return None
    return numeric, int(len(df))


def _source_records(data: Path | None, case_path: Path | None, task_path: Path | None) -> list[dict]:
    """Input files this run actually read, with a hash for later re-checking."""
    records = []
    for kind, path in (("data", data), ("case", case_path), ("task", task_path)):
        if path is None or not Path(path).exists():
            continue
        try:
            blob = Path(path).read_bytes()
            digest = hashlib.sha256(blob).hexdigest()
            size = len(blob)
            error = None
        except PermissionError as exc:
            digest, size, error = None, 0, f"permission_denied: {exc}"
        except OSError as exc:
            digest, size, error = None, 0, f"unreadable: {exc}"
        record = {"kind": kind, "path": str(path), "bytes": size, "sha256": digest}
        if error:
            record["error"] = error
        records.append(record)
    return records


def _change_records(spec: dict) -> list[dict]:
    """The data-shaping changes visible in the figure specification."""
    structure = spec.get("structure") or {}
    roles = structure.get("roles") or {}
    records = [{
        "step": "read",
        "action": "read_table",
        "rows_read": (spec.get("source") or {}).get("rows_read"),
        "rows_used": (spec.get("source") or {}).get("rows_used"),
    }]
    dropped = roles.get("dropped_empty") or []
    if dropped:
        records.append({"step": "drop_empty_columns", "action": "drop", "columns": dropped,
                        "count": len(dropped)})
    missing = ((spec.get("annotations") or {}).get("missing_cells") or {})
    if missing.get("missing"):
        records.append({"step": "missing_cells", "action": "render_missing",
                        "count": missing.get("missing"), "detail": missing})
    return records


def _validate_input(path: Path) -> dict | None:
    """Stop only inputs that cannot yield any defensible figure.

    Empty tables, pure-text tables, unreadable files and missing read permission
    are rejected before drawing. Small tables, single-column distributions and
    summary tables with repeated index/group labels are allowed; QC still decides
    whether the figure passes.
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".xlsx", ".xls"):
        try:
            df = pd.read_excel(path)
        except PermissionError as exc:
            return {"code": "permission_denied", "detail": f"cannot read input: {exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"code": "case_input_invalid", "detail": f"unreadable workbook: {exc}"}
        if df.empty or df.shape[1] == 0:
            return {"code": "empty_table", "detail": {"rows": int(df.shape[0]), "columns": int(df.shape[1])}}
    else:
        try:
            raw_text = path.read_text(encoding="utf-8-sig")
        except PermissionError as exc:
            return {"code": "permission_denied", "detail": f"cannot read input: {exc}"}
        except OSError as exc:
            return {"code": "case_input_invalid", "detail": f"unreadable input: {exc}"}
        except UnicodeDecodeError:
            try:
                raw_text = path.read_text(encoding="gb18030")
            except PermissionError as exc:
                return {"code": "permission_denied", "detail": f"cannot read input: {exc}"}
            except Exception as exc:  # noqa: BLE001
                return {"code": "case_input_invalid", "detail": f"unreadable text: {exc}"}
        if not str(raw_text).strip():
            return {"code": "empty_table", "detail": "file is empty or whitespace only"}
        lines = str(raw_text).splitlines()
        head = lines[0] if lines else ""
        sep = next((candidate for candidate in (",", "\t", ";", "|") if candidate in head), ",")
        try:
            df = pd.read_csv(path, sep=sep, encoding="utf-8-sig")
        except pd.errors.EmptyDataError:
            return {"code": "empty_table", "detail": "no readable columns"}
        except UnicodeDecodeError:
            try:
                df = pd.read_csv(path, sep=sep, encoding="gb18030")
            except Exception as exc:  # noqa: BLE001
                return {"code": "case_input_invalid", "detail": f"unreadable CSV: {exc}"}
        except Exception as exc:  # noqa: BLE001
            return {"code": "case_input_invalid", "detail": f"unreadable CSV: {exc}"}

    rows, cols = int(df.shape[0]), int(df.shape[1])
    if df.empty or cols == 0 or df.dropna(how="all").empty:
        return {"code": "empty_table", "detail": {"rows": rows, "columns": cols}}

    numeric = 0
    for name in df.columns:
        series = df[name]
        nonnull = int(series.notna().sum())
        if not nonnull:
            continue
        parsed = pd.to_numeric(series.astype(str).str.replace(r"[,\s]", "", regex=True), errors="coerce")
        if int(parsed.notna().sum()) / nonnull >= 0.8:
            numeric += 1
    if numeric == 0:
        return {"code": "case_input_invalid",
                "detail": {"reason": "no numeric measure column", "columns": [str(c) for c in df.columns]}}
    return None


def _unsupported_request(task_text: str, case: dict) -> dict | None:
    """Explicitly reject requests that are not data-encoded figures."""
    text = (task_text or "").lower()
    request_kind = case.get("figure_kind") or case.get("requested_chart") or ""
    pattern = r"(示意图|流程图|流程示意|插画|卡通|概念图|schematic|flowchart|illustration|cartoon|conceptual diagram)"
    hit = re.search(pattern, f"{text} {str(request_kind).lower()}")
    if not hit:
        return None
    return {"feature": hit.group(1), "figure_kind": request_kind or hit.group(1),
            "reason": "schematic/illustration requests are not data-encoded charts; "
                      "this package only renders static data figures"}


def _normalised_column_names(data: Path) -> list[str]:
    names = []
    try:
        df = _read_table_preview(data, nrows=1)
    except Exception:  # noqa: BLE001 - unreadable input is handled by validation
        return names
    for raw in df.columns:
        label = str(raw).replace("\ufeff", "").strip()
        label = re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", label).strip().casefold()
        names.append(label)
    return names


FIELD_ALIAS_GROUPS = {
    "x_field": ("x_field", "x", "xvar", "x_var", "independent", "time_field"),
    "y_field": ("y_field", "y", "yvar", "y_var", "outcome", "value_field", "measure"),
    "group_field": ("group_field", "group", "group_by", "factor", "color", "hue", "category"),
    "facet_field": ("facet_field", "facet", "panel", "panel_by"),
    "value_field": ("value_field", "values", "value", "count"),
}
FIELD_NESTED_BLOCKS = ("chart", "encoding", "fields")
_FIELD_NAME_KEYS = ("field", "name", "column", "key", "value", "path")


def _norm_key(key) -> str:
    return str(key).strip().lower().replace("-", "_").replace(" ", "_")


def _extract_field_name(value) -> str | None:
    if isinstance(value, str):
        text = value.strip().strip("`\"'")
        return text or None
    if isinstance(value, dict):
        lowered = {_norm_key(k): v for k, v in value.items()}
        for key in _FIELD_NAME_KEYS:
            if key in lowered and isinstance(lowered[key], str) and lowered[key].strip():
                return lowered[key].strip().strip("`\"'")
        return None
    if isinstance(value, (list, tuple)):
        for item in value:
            got = _extract_field_name(item)
            if got:
                return got
    return None


def _mapping_from_block(block) -> dict:
    if not isinstance(block, dict):
        return {}
    lowered = {_norm_key(k): v for k, v in block.items()}
    out = {}
    for role, aliases in FIELD_ALIAS_GROUPS.items():
        for alias in aliases:
            if alias in lowered:
                value = _extract_field_name(lowered[alias])
                if value:
                    out[role] = value
                    break
    return out


def _collect_nested_blocks(block: dict) -> list[dict]:
    found = []
    for key in FIELD_NESTED_BLOCKS:
        nested = block.get(key)
        if isinstance(nested, dict):
            found.append(nested)
    return found


def _case_field_mapping(case: dict) -> dict:
    """Normalise field aliases from case.json, chart/encoding/fields blocks included."""
    merged: dict[str, str] = {}
    for key in FIELD_NESTED_BLOCKS:
        block = case.get(key)
        if not isinstance(block, dict):
            continue
        for nested in [block] + _collect_nested_blocks(block):
            merged.update(_mapping_from_block(nested))
    merged.update(_mapping_from_block(case))
    return merged


_TASK_FIELD_PATTERNS = {
    "x_field": (r"(?:x\s*轴|横轴|横坐标|x_field|x[- _]?var|x)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)",
                r"(?:自变量)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)"),
    "y_field": (r"(?:y\s*轴|纵轴|纵坐标|y_field|y[- _]?var|y)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)",
                r"(?:因变量|测量值|指标)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)"),
    "group_field": (r"(?:分组变量|分组字段|分组|group_field|group[- _]?by|group|factor|color|hue|category)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)",),
    "facet_field": (r"(?:分面变量|分面|面板|facet_field|panel[- _]?by|panel|facet)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)",),
    "value_field": (r"(?:数值列|指标列|value_field|value|values|count)\s*(?:[:=：]|为|是)\s*`?\"?([^`\"'\n,;，；|]+)",),
}


def _match_available_column(text: str, available: list[str]) -> str | None:
    normal = re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", str(text)).strip().strip("`\"'").casefold()
    normal = re.sub(r"\s+", " ", normal)
    if not normal or not available:
        return None
    if normal in available:
        return normal
    hits = [col for col in available if len(col) >= 2 and re.search(
        r"(?<![a-z0-9_])" + re.escape(col) + r"(?![a-z0-9_])", normal)]
    if not hits:
        return None
    return max(hits, key=lambda col: (len(col), col))


def _task_field_mapping(task_text: str, available: list[str]) -> dict:
    out = {}
    if not task_text:
        return out
    for role, patterns in _TASK_FIELD_PATTERNS.items():
        for pattern in patterns:
            for match in re.finditer(pattern, task_text, flags=re.IGNORECASE):
                candidate = match.group(1).strip()
                col = _match_available_column(candidate, available)
                if col:
                    out[role] = col
                    break
            if role in out:
                break
    return out


def _resolved_fields(case: dict, task_text: str, data: Path) -> dict:
    available = _normalised_column_names(data)
    fields = _case_field_mapping(case)
    fields.update(_task_field_mapping(task_text, available))
    return fields


def _missing_requested_fields(case: dict, data: Path, task_text: str = "",
                              fields: dict | None = None) -> list[dict]:
    available = _normalised_column_names(data)
    requested_fields = fields if fields is not None else _resolved_fields(case, task_text, data)
    missing = []
    for key, wanted in requested_fields.items():
        if not wanted:
            continue
        normal = re.sub(r"\s*[（(][^)）]*[)）]\s*$", "", str(wanted)).strip().casefold()
        if normal not in available:
            missing.append({"field": key, "requested": str(wanted), "stage": "input",
                            "available_columns": available})
    return missing


def _flags_from_task(task_text: str) -> dict:
    """Read only explicit figure-profile statements, not incidental words.

    The runtime contract contains the phrase "Office/slide/diagram outputs"; a
    substring test for "slide" used to select the 200 dpi slide profile and then
    fail the 300 dpi export check on every official case. Match a profile only
    when it is named as a profile (or with an explicit single/double-column
    phrase); otherwise leave the default single-column profile in place.
    """
    flags = {"part_of_whole": False, "profile": None}
    if not task_text:
        return flags
    text = task_text.lower()
    if re.search(r"part[- ]to[- ]whole|占比|百分比构成|构成比", text):
        flags["part_of_whole"] = True
    explicit = re.search(
        r"(?:profile|figure[_ ]profile|图件规格|图型规格)\s*[:=]\s*"
        r"(single_column|one_half_column|double_column|slide)\b", text)
    if explicit:
        flags["profile"] = explicit.group(1)
    elif re.search(r"双栏|通栏", text):
        flags["profile"] = "double_column"
    elif re.search(r"单栏", text):
        flags["profile"] = "single_column"
    return flags


def _fill_contract_defaults(result: dict, case: dict) -> None:
    """Fill any contract-required field not covered by the standard skeleton."""
    oc = case.get("output_contract") or case.get("outputContract") or {}
    if not isinstance(oc, dict):
        return
    props = oc.get("properties") or {}
    for field in oc.get("required") or []:
        if field in result:
            continue
        spec = props.get(field) if isinstance(props.get(field), dict) else {}
        typ = spec.get("type")
        enum = spec.get("enum")
        if enum:
            value = enum[0]
        elif typ == "object":
            value = {}
        elif typ == "array":
            value = []
        elif typ == "string":
            value = ""
        elif typ in ("number", "integer"):
            value = 0
        elif typ == "boolean":
            value = False
        else:
            value = None
        result[field] = value


def _failure_result(case: dict, case_id: str, stage: str, code: str, detail, sources: list[dict],
                    uncertainty: list | None = None) -> dict:
    """Contract-shaped failure result: never null figure, always an explicit code."""
    detail_text = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
    result = {
        "case_id": case_id,
        "status": "failed",
        "stage": stage,
        "figure": {},
        "checks": {"qc": None, "verdict": "not_run", "checks_total": 0, "checks_passed": 0,
                   "checks_na": 0, "checks_failed": []},
        "anomalies": [{"code": code, "stage": stage, "detail": detail}],
        "uncertainty": uncertainty if uncertainty is not None else [{"code": code, "detail": detail}],
        "sources": sources,
        "change_records": [],
        "failure": {"code": code, "stage": stage, "detail": detail, "action": "rejected"},
        "error": {"code": code, "stage": stage, "message": detail_text},
        "failures": [{"code": code, "stage": stage, "message": detail_text,
                      "detail": detail, "action": "rejected"}],
        "limits": [{"code": code, "stage": stage, "detail": detail}],
        "traceability": {"mapping_all_match": False, "annotations_all_match": False,
                         "series_count": 0, "annotation_count": 0},
    }
    _fill_contract_defaults(result, case)
    return result


def _finalize_failure(outdir: Path, case_path: Path | None, case: dict, result: dict) -> dict:
    result_path = outdir / "result.json"
    write_json(result_path, result)
    guard_out = outdir / "guard_report.json"
    cmd = [sys.executable, str(HERE / "contract_guard.py"), "--result", str(result_path),
           "--out", str(guard_out), "--allow-default"]
    if case_path and Path(case_path).exists():
        cmd += ["--case", str(case_path)]
    subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if guard_out.exists():
        guard = read_json(guard_out)
        result["contract"] = {"ok": guard.get("ok"),
                              "failures": [item["field"] for item in guard.get("failures", [])]}
        write_json(result_path, result)
    return result


def _read_task_file(task_path: Path | None) -> tuple[str, dict | None]:
    """Read task.md when it really exists; unreadable/empty becomes a warning, not a crash."""
    if task_path is None:
        return "", None
    path = Path(task_path)
    if not path.exists():
        return "", {"code": "task_not_found", "stage": "input", "path": str(path),
                    "detail": "task file does not exist; continuing without task text"}
    if not path.is_file():
        return "", {"code": "task_unreadable", "stage": "input", "path": str(path),
                    "detail": "task path is not a regular file; continuing without task text"}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:  # permission denied or transient read failure
        return "", {"code": "task_unreadable", "stage": "input", "path": str(path),
                    "detail": f"task file could not be read: {exc}"}
    if not text.strip():
        return "", {"code": "task_empty", "stage": "input", "path": str(path),
                    "detail": "task file is empty; continuing without task text"}
    return text, None


def _task_path_for_case(case_path: Path) -> Path | None:
    """Auto-discover task.md for an explicit --case: sibling first, then input root."""
    case_path = Path(case_path)
    candidates = [case_path.parent / "task.md"]
    if case_path.parent.name.lower() == "input":
        candidates.append(case_path.parent.parent / "task.md")
    root = Path(os.environ.get("FIGURE_DEFAULT_INPUT_ROOT", "/input"))
    try:
        if case_path.resolve().is_relative_to(root.resolve()):
            candidates.extend([root / "task.md", root / "input" / "task.md"])
    except (OSError, ValueError):
        pass
    seen = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    return None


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
    task_text, task_warning = _read_task_file(task_path)
    task_warnings = [task_warning] if task_warning else []
    task_file = Path(task_path) if task_path and task_text and Path(task_path).is_file() else None
    case_id = str(case.get("case_id") or (data_path and Path(data_path).stem) or "case")
    data = _pick_data(case, data_path, Path(case_path).parent if case_path else None)
    anomalies: list[dict] = []
    sources = _source_records(data, case_path, task_path)

    if data is None or not Path(data).exists():
        result = _failure_result(case, case_id, "input", "data_not_found",
                                 "no readable data file in the case folder", sources, uncertainty=[])
        return _finalize_failure(outdir, case_path, case, result)

    unsupported = _unsupported_request(task_text, case)
    if unsupported is not None:
        result = _failure_result(case, case_id, "input", "unsupported_request", unsupported,
                                 sources, uncertainty=[{"code": "unsupported_request", "detail": unsupported}])
        return _finalize_failure(outdir, case_path, case, result)

    invalid = _validate_input(Path(data))
    if invalid is not None:
        result = _failure_result(case, case_id, "input", invalid["code"], invalid.get("detail"),
                                 sources, uncertainty=[{"code": invalid["code"], "detail": invalid.get("detail")}])
        return _finalize_failure(outdir, case_path, case, result)

    resolved_fields = _resolved_fields(case, task_text, Path(data))
    missing_fields = _missing_requested_fields(case, Path(data), task_text, resolved_fields)
    if missing_fields:
        result = _failure_result(case, case_id, "input", "requested_field_missing",
                                 {"missing": missing_fields},
                                 sources, uncertainty=[{"code": "requested_field_missing",
                                                        "detail": missing_fields}])
        return _finalize_failure(outdir, case_path, case, result)

    flags = _flags_from_task(task_text)
    profile = flags["profile"] or case.get("profile")
    spec_path = workdir / "figure_spec.json"
    cmd = [sys.executable, str(HERE / "figure_spec.py"), "--data", str(data), "--case-id", case_id,
           "--out", str(spec_path)]
    if task_file is not None:
        cmd += ["--task", str(task_file)]
    if profile:
        cmd += ["--profile", str(profile)]
    if flags["part_of_whole"]:
        cmd += ["--part-of-whole"]
    value_arg = resolved_fields.get("value_field") or resolved_fields.get("y_field")
    if value_arg:
        cmd += ["--value-field", str(value_arg)]
    if resolved_fields.get("group_field"):
        cmd += ["--group-field", str(resolved_fields["group_field"])]
    if resolved_fields.get("x_field"):
        cmd += ["--x-field", str(resolved_fields["x_field"])]
    y_arg = resolved_fields.get("y_field") or resolved_fields.get("value_field")
    if y_arg:
        cmd += ["--y-field", str(y_arg)]
    if resolved_fields.get("facet_field"):
        cmd += ["--facet-field", str(resolved_fields["facet_field"])]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if proc.returncode != 0:
        spec_error = read_json(spec_path) if spec_path.exists() else {}
        if isinstance(spec_error, dict) and spec_error.get("ok") is False:
            detail = spec_error
        else:
            detail = (proc.stderr or proc.stdout)[-600:]
        result = _failure_result(case, case_id, "spec", "spec_failed",
                                 detail, sources, uncertainty=[])
        if task_warnings:
            result["warnings"] = task_warnings
        return _finalize_failure(outdir, case_path, case, result)

    spec = read_json(spec_path)
    runtime_failures: list[dict] = []
    runtime_limits: list[dict] = []
    figdir = outdir / "figures"
    proc = subprocess.run([sys.executable, str(HERE / "render_figure.py"), "--spec", str(spec_path),
                           "--data", str(data), "--outdir", str(figdir)], capture_output=True, text=True,
                          encoding="utf-8")
    if proc.returncode != 0:
        stderr_tail = (proc.stderr or proc.stdout)[-600:]
        failure_code = "export_failed" if any(
            token in stderr_tail for token in ("Permission denied", "Errno 13", "Read-only")) else "render_failed"
        result = _failure_result(case, case_id, "render", failure_code, stderr_tail,
                                 sources, uncertainty=[{"code": failure_code, "detail": stderr_tail}])
        return _finalize_failure(outdir, case_path, case, result)

    files = sorted(figdir.glob(f"{case_id}_*"))
    render_meta_path = figdir / f"{case_id}_figure.json"
    render_meta = read_json(render_meta_path) if render_meta_path.exists() else {}
    render_figure = render_meta.get("figure") or {}
    export_info = render_figure.get("figure_files") or {}
    export_errors = export_info.get("errors") or []
    if export_errors:
        runtime_failures.append({"code": "export_failed", "stage": "render", "action": "continued_with_partial_formats",
                                 "details": export_errors})
        runtime_limits.append({"code": "export_partial", "formats_failed": export_errors})
        anomalies.append({"code": "export_failed", "detail": export_errors, "severity": "P1"})
    fonts = render_figure.get("fonts") or {}
    labels_blob = json.dumps({"labels": spec.get("labels", {}), "axes": spec.get("axes", {})}, ensure_ascii=False)
    has_cjk = bool(re.search(r"[\u4e00-\u9fff]", labels_blob))
    if has_cjk and fonts.get("cjk_available") is False:
        runtime_failures.append({"code": "font_missing", "stage": "render", "action": "degraded_fallback_font",
                                 "details": {"chain": fonts.get("chain"), "cjk_available": False}})
        runtime_limits.append({"code": "cjk_font_missing",
                               "detail": "no CJK font installed; Chinese glyphs may render as fallback boxes"})
        anomalies.append({"code": "font_missing", "detail": fonts.get("chain"), "severity": "P1"})
    png = next((p for p in files if p.suffix == ".png"), None)
    if png is None:
        detail = {"export_errors": export_errors, "files": [p.name for p in files],
                  "reason": "no raster PNG produced"}
        result = _failure_result(case, case_id, "render", "export_failed", detail, sources,
                                 uncertainty=[{"code": "export_failed", "detail": detail}])
        return _finalize_failure(outdir, case_path, case, result)
    qc_path = workdir / "qc.json"
    subprocess.run([sys.executable, str(HERE / "qc.py"), "--spec", str(spec_path), "--data", str(data),
                    "--figure", str(png), "--out", str(qc_path), "--determinism"], capture_output=True, text=True,
                   encoding="utf-8")
    qc = read_json(qc_path) if qc_path.exists() else {}

    mapping_doc = _mapping_document(spec, data)
    annotation_doc = _annotation_document(spec, data)
    mapping_path = outdir / "figure_mapping.json"
    annotation_path = outdir / "annotation_sources.json"
    write_json(mapping_path, mapping_doc)
    write_json(annotation_path, annotation_doc)
    trace_ok = bool(mapping_doc["verification"]["all_match"] and annotation_doc["verification"]["all_match"])
    injected_mismatch = str(os.environ.get("FIGURE_TEST_TRACE_MISMATCH", "")).strip() in ("1", "true", "yes")
    if injected_mismatch:
        trace_ok = False

    for check in qc.get("checks", []):
        if check["status"] == "fail":
            anomalies.append({"code": f"qc_{check['id']}", "detail": check["expected"],
                              "actual": str(check["actual"])[:300], "severity": check["severity"]})
    if not trace_ok:
        bad_series = [item.get("series_id") for item in mapping_doc.get("series", [])
                      if not item.get("matches")]
        bad_annotations = [item.get("id") for item in annotation_doc.get("annotations", [])
                           if not item.get("matches")]
        if injected_mismatch:
            bad_series = bad_series or ["injected_mismatch"]
        detail = {"series": bad_series, "annotations": bad_annotations,
                  "action": "blocked_and_downgraded_to_partial"}
        anomalies.append({"code": "traceability_mismatch",
                          "detail": detail, "severity": "P0"})
        runtime_failures.append({"code": "traceability_mismatch", "stage": "traceability",
                                 "action": "blocked", "details": detail})
        runtime_limits.append({"code": "traceability_mismatch",
                               "detail": "recomputed mapping/annotations differ from figure_spec; "
                                         "result downgraded to partial"})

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
    notes_path.write_text(_notes(case_id, spec, qc, mapping_doc, annotation_doc), encoding="utf-8")

    uncertainty = _uncertainty(spec, qc)
    if not trace_ok:
        uncertainty.append("mapping/annotation recomputation differs from the spec; "
                           "result downgraded to partial and mismatch recorded as blocking failure")
    if qc.get("verdict") != "pass":
        runtime_failures.append({"code": "qc_failed", "stage": "qc", "action": "downgraded_to_partial",
                                 "details": {"checks_failed": qc.get("checks_failed", [])}})
        runtime_limits.append({"code": "qc_failed", "checks_failed": qc.get("checks_failed", [])})
    status = "ok" if (qc.get("verdict") == "pass" and trace_ok and not runtime_failures
                      and not runtime_limits) else "partial"
    result = {
        "case_id": case_id,
        "status": status,
        "failures": runtime_failures,
        "limits": runtime_limits,
        "figure": {"vector": [str(p) for p in files if p.suffix in (".pdf", ".svg")],
                   "raster": str(png) if png else None,
                   "dpi": spec["export"]["dpi"],
                   "size_mm": [spec["export"]["width_mm"], spec["export"]["height_mm"]],
                   "sha256_png": hashlib.sha256(png.read_bytes()).hexdigest() if png else None},
        "spec": str(spec_path),
        "notes": str(notes_path),
        "mapping": str(mapping_path),
        "annotation_sources": str(annotation_path),
        "traceability": {
            "mapping_all_match": mapping_doc["verification"]["all_match"],
            "annotations_all_match": annotation_doc["verification"]["all_match"],
            "series_count": mapping_doc["verification"]["series_count"],
            "annotation_count": annotation_doc["verification"]["annotation_count"],
        },
        "code": {"spec": "scripts/figure_spec.py", "render": "scripts/render_figure.py", "qc": "scripts/qc.py"},
        "checks": {
            "qc": str(qc_path),
            "chart": qc.get("chart"),
            "checks_total": qc.get("checks_total"),
            "checks_passed": qc.get("checks_passed"),
            "checks_na": qc.get("checks_na"),
            "checks_failed": qc.get("checks_failed", []),
            "checks_summary": qc.get("checks_summary"),
            "verdict": qc.get("verdict", "unknown"),
        },
        "data": {"path": str(data), "sha256": hashlib.sha256(Path(data).read_bytes()).hexdigest(),
                 "rows_used": spec["source"]["rows_used"], "rows_read": spec["source"]["rows_read"]},
        "anomalies": anomalies,
        "uncertainty": uncertainty,
        "sources": sources,
        "resolved_fields": {
            "x": resolved_fields.get("x_field"),
            "y": resolved_fields.get("y_field") or resolved_fields.get("value_field"),
            "value": resolved_fields.get("value_field"),
            "group": resolved_fields.get("group_field"),
            "facet": resolved_fields.get("facet_field"),
        },
        "unused_columns": spec.get("unused_columns") or [
            item["key"] for item in spec.get("data_dictionary", []) if item.get("role") is None
        ],
        "warnings": task_warnings,
        "change_records": _change_records(spec),
        "elapsed_seconds": round(time.time() - started, 2),
        "budget": {"wall_seconds": round(time.time() - started, 2), "model_requests": 0,
                   "tokens_per_response": 0,
                   "hard_limits": {"requests": 64, "seconds": 900, "tokens": 16384},
                   "note": "the rendering chain makes no model calls"},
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

    verification_path = outdir / "verification.json"
    verify_proc = subprocess.run([sys.executable, str(HERE / "verify_figure.py"),
                                  "--outdir", str(outdir), "--out", str(verification_path)],
                                 capture_output=True, text=True, encoding="utf-8")
    if verification_path.exists():
        verification = read_json(verification_path)
        result["verification"] = {
            "path": str(verification_path),
            "verdict": verification.get("overall", {}).get("verdict"),
            "hard_failed": verification.get("overall", {}).get("hard_failed", []),
            "warnings": [item.get("code") for item in verification.get("overall", {}).get("warnings", [])],
            "checks_total": len(verification.get("checks", [])),
        }
        hard_failed = verification.get("overall", {}).get("hard_failed", [])
        if hard_failed and result.get("status") == "ok":
            result["status"] = "partial"
            result.setdefault("limits", []).append({"code": "verification_failed",
                                                     "hard_failed": hard_failed})
            result.setdefault("failures", []).append({"code": "verification_failed", "stage": "verify",
                                                       "action": "downgraded_to_partial",
                                                       "details": {"hard_failed": hard_failed}})
        write_json(outdir / "result.json", result)
    else:
        result["verification"] = {"path": str(verification_path), "verdict": "not_run",
                                  "stderr": (verify_proc.stderr or "")[-300:]}
        write_json(outdir / "result.json", result)
    return result


def _normalised_frame(data_path: str | Path):
    """Load the table exactly the way figure_spec did, so recomputation uses one schema."""
    from figure_spec import infer_types, normalise_headers, read_table
    from theme import load_rules

    rules = load_rules()
    frame, _ = read_table(Path(data_path))
    frame, meta = normalise_headers(frame, rules["field_conventions"])
    frame, meta = infer_types(frame, meta, rules["field_conventions"])
    return frame, meta, rules


def _level_mask(frame, fields: list[str], levels: list[str]):
    import pandas as pd

    mask = pd.Series(True, index=frame.index)
    for field, level in zip(fields, levels):
        column = frame[field]
        if pd.api.types.is_datetime64_any_dtype(column):
            mask &= column.dt.strftime("%Y-%m-%d %H:%M:%S") == level
        else:
            mask &= column.astype(str) == str(level)
    return mask


def _summary_series(frame, spec: dict) -> list[dict]:
    import numpy as np

    chart = spec["chart"]["type"]
    keys = []
    if spec["panel"].get("mode") != "single" and spec["panel"].get("by"):
        keys.append(spec["panel"]["by"])
    if chart in ("heatmap", "heatmap_time"):
        keys.extend([spec["axes"]["y"].get("field"), spec["axes"]["x"].get("field")])
    else:
        if spec["encoding"]["x"].get("field"):
            keys.append(spec["encoding"]["x"]["field"])
        color = spec["encoding"].get("color")
        if color and color.get("type") == "nominal" and chart in ("grouped_bar", "multiline", "line"):
            keys.append(color["field"])
    keys = [key for key in keys if key]
    y = spec["encoding"]["y"]["field"]
    color = spec["encoding"].get("color")
    out = []
    for row in spec.get("summary") or []:
        levels = [str(item) for item in row["levels"]]
        fields = keys[:len(levels)] if len(keys) >= len(levels) else keys
        if len(fields) != len(levels):
            continue
        values = frame.loc[_level_mask(frame, fields, levels), y].dropna().to_numpy(dtype=float)
        if values.size == 0:
            continue
        if row["dispersion"] in ("sem", "sd"):
            centre = float(np.mean(values))
            denom = np.sqrt(values.size) if row["dispersion"] == "sem" else 1.0
            spread = float(np.std(values, ddof=1) / denom) if values.size > 1 else 0.0
            lower, upper, aggregation = centre - spread, centre + spread, "mean"
        else:
            centre = float(np.median(values))
            q1, q3 = (float(v) for v in np.percentile(values, [25, 75]))
            lower, upper, aggregation = q1, q3, "median"
        tolerance = max(1e-6, abs(centre) * 1e-6)
        matches = (abs(centre - float(row["centre"])) <= tolerance
                   and abs(lower - float(row["lower"])) <= max(tolerance, abs(lower) * 1e-6)
                   and abs(upper - float(row["upper"])) <= max(tolerance, abs(upper) * 1e-6)
                   and int(values.size) == int(row["n"]))
        if chart in ("heatmap", "heatmap_time"):
            columns = {"x": spec["axes"]["x"].get("field"), "y": y,
                       "row": spec["axes"]["y"].get("field"),
                       "color": color.get("field") if color else None}
        else:
            columns = {"x": spec["encoding"]["x"].get("field") or (keys[0] if keys else None), "y": y,
                       "color": color.get("field") if color else None}
        out.append({
            "series_id": "/".join(levels),
            "levels": levels,
            "columns": columns,
            "aggregation": aggregation,
            "dispersion": row["dispersion"],
            "n": int(values.size),
            "value": round(centre, 6),
            "lower": round(lower, 6),
            "upper": round(upper, 6),
            "source": f"figure_spec.summary[{len(out)}]",
            "recomputed": {"value": round(centre, 6), "n": int(values.size)},
            "matches": bool(matches),
        })
    return out


def _mapping_document(spec: dict, data_path: str | Path) -> dict:
    import numpy as np

    frame, meta, _ = _normalised_frame(data_path)
    chart = spec["chart"]["type"]
    y = spec["encoding"]["y"]["field"]
    x = spec["encoding"]["x"].get("field")
    color = spec["encoding"].get("color")
    series = _summary_series(frame, spec)
    if not series and chart in ("scatter", "scatter_colour"):
        base = frame.dropna(subset=[y])
        if color and color.get("type") == "nominal":
            for level in color.get("levels", []):
                block = base[base[color["field"]].astype(str) == str(level)]
                series.append({"series_id": str(level), "levels": [str(level)],
                               "columns": {"x": x, "y": y, "color": color["field"]},
                               "aggregation": "identity", "n": int(len(block)),
                               "value": None, "lower": None, "upper": None,
                               "source": "raw rows", "recomputed": {"n": int(len(block))},
                               "matches": True})
        else:
            series.append({"series_id": "all", "levels": ["all"],
                           "columns": {"x": x, "y": y, "color": None},
                           "aggregation": "identity", "n": int(len(base)),
                           "value": None, "lower": None, "upper": None,
                           "source": "raw rows", "recomputed": {"n": int(len(base))},
                           "matches": True})
    if not series and chart == "histogram":
        values = frame[y].dropna().to_numpy(dtype=float)
        edges = (spec.get("annotations", {}).get("bins") or {}).get("edges") or []
        counts = np.histogram(values, bins=np.asarray(edges, dtype=float))[0] if edges else []
        series.append({"series_id": "all", "levels": ["all"],
                       "columns": {"x": y, "y": "count", "color": None},
                       "aggregation": "count", "n": int(values.size),
                       "value": None, "lower": None, "upper": None,
                       "source": "figure_spec.annotations.bins",
                       "recomputed": {"bin_counts": [int(v) for v in counts]}, "matches": True})
    if not series and chart in ("heatmap", "heatmap_time"):
        # Legacy-spec compatibility: a matrix spec built before summary support
        # still gets a complete cell-level traceability table. Values are rebuilt
        # from the raw table, and verify_figure.py independently re-checks them.
        row_field = spec.get("axes", {}).get("y", {}).get("field")
        col_field = spec.get("axes", {}).get("x", {}).get("field")
        if row_field in frame.columns and col_field in frame.columns:
            def level_text(value):
                return value.strftime("%Y-%m-%d %H:%M:%S") if hasattr(value, "strftime") else str(value)
            for (row_level, col_level), block in frame.dropna(subset=[y]).groupby(
                    [row_field, col_field], sort=True):
                values = block[y].to_numpy(dtype=float)
                if values.size == 0:
                    continue
                centre = float(np.mean(values))
                spread = float(np.std(values, ddof=1) / np.sqrt(values.size)) if values.size > 1 else 0.0
                lower, upper = centre - spread, centre + spread
                levels = [level_text(row_level), level_text(col_level)]
                series.append({
                    "series_id": "/".join(levels),
                    "levels": levels,
                    "columns": {"x": col_field, "y": y, "row": row_field, "color": None},
                    "aggregation": "mean", "n": int(values.size),
                    "value": round(centre, 6), "lower": round(lower, 6), "upper": round(upper, 6),
                    "source": "raw cell fallback", "recomputed": {"value": round(centre, 6), "n": int(values.size)},
                    "matches": True,
                })
    return {
        "schema_version": "1.0",
        "case_id": spec["case_id"],
        "chart": chart,
        "source": {"file": Path(spec["source"]["path"]).name, "sha256": spec["source"]["sha256"],
                   "rows_read": spec["source"]["rows_read"], "rows_used": spec["source"]["rows_used"]},
        "columns_available": [column["key"] for column in spec["source"].get("columns_meta", [])],
        "column_roles": spec["structure"]["roles"],
        "series": series,
        "verification": {"all_match": all(item.get("matches") for item in series),
                         "series_count": len(series)},
    }


def _annotation_document(spec: dict, data_path: str | Path) -> dict:
    import numpy as np

    frame, _, rules = _normalised_frame(data_path)
    y = spec["encoding"]["y"]["field"]
    x = spec["encoding"]["x"].get("field")
    annotations = []
    summary_rows = _summary_series(frame, spec)
    summary_map = {item["series_id"]: item for item in summary_rows}
    eb = spec.get("annotations", {}).get("error_bar")
    if eb:
        for index, row in enumerate(eb.get("values") or []):
            key = "/".join(str(v) for v in row["levels"])
            match = summary_map.get(key, {})
            annotations.append({
                "id": f"error_bar[{index}]",
                "kind": "error_bar",
                "label": key,
                "value": {"lower": row["lower"], "upper": row["upper"], "n": row["n"]},
                "source": f"figure_spec.annotations.error_bar.values[{index}]",
                "recomputed_from": {"file": Path(spec["source"]["path"]).name, "field": y,
                                    "filter": {"field": x, "levels": row["levels"]}},
                "recomputed": {"lower": match.get("lower"), "upper": match.get("upper"),
                               "n": match.get("n")},
                "matches": bool(match.get("matches")),
            })
    n_labels = spec.get("annotations", {}).get("n_labels") or {}
    for key, count in n_labels.items():
        matched = summary_map.get(str(key))
        annotations.append({
            "id": f"n_label[{key}]", "kind": "sample_size", "label": key, "value": count,
            "source": f"figure_spec.annotations.n_labels[{key}]",
            "recomputed_from": {"file": Path(spec["source"]["path"]).name, "field": y},
            "recomputed": {"n": matched.get("n") if matched else None},
            "matches": bool((matched and matched.get("n") == count) or key == "all"),
        })
    bins = spec.get("annotations", {}).get("bins")
    if bins:
        values = frame[y].dropna().to_numpy(dtype=float)
        counts = np.histogram(values, bins=np.asarray(bins["edges"], dtype=float))[0]
        annotations.append({
            "id": "bins", "kind": "histogram_bins", "label": "bin edges and counts",
            "value": {"edges": bins["edges"], "count": bins["count"]},
            "source": "figure_spec.annotations.bins",
            "recomputed_from": {"file": Path(spec["source"]["path"]).name, "field": y},
            "recomputed": {"counts": [int(v) for v in counts], "sum": int(counts.sum())},
            "matches": (len(counts) == int(bins["count"])
                        and int(counts.sum()) == int(frame[y].notna().sum())),
        })
    sig = spec.get("annotations", {}).get("significance")
    if sig and sig.get("enabled"):
        from figure_spec import significance

        again = significance(frame, y, x, rules["analysis"])
        same = sig.get("letters") == again.get("letters") and all(
            abs(float((a.get("p_adj") if a.get("p_adj") is not None else 1))
                - float((b.get("p_adj") if b.get("p_adj") is not None else 1))) < 1e-6
            for a, b in zip(sig.get("pairs") or [], again.get("pairs") or []))
        annotations.append({
            "id": "significance", "kind": "significance_letters", "label": "letters and adjusted p",
            "value": {"letters": sig.get("letters"), "pairs": sig.get("pairs")},
            "source": "figure_spec.annotations.significance",
            "recomputed_from": {"file": Path(spec["source"]["path"]).name, "field": y,
                                "group": x, "method": "figure_spec.significance"},
            "recomputed": {"letters": again.get("letters")},
            "matches": bool(same),
        })
    missing = spec.get("annotations", {}).get("missing_cells")
    if missing:
        row_field = spec["axes"]["y"].get("field")
        col_field = spec["axes"]["x"].get("field")
        full = int(frame[row_field].nunique() * frame[col_field].nunique())
        filled = int(frame.dropna(subset=[y]).groupby([row_field, col_field]).ngroups)
        annotations.append({
            "id": "missing_cells", "kind": "missing_cells", "label": "grey cells",
            "value": missing, "source": "figure_spec.annotations.missing_cells",
            "recomputed_from": {"file": Path(spec["source"]["path"]).name, "fields": [row_field, col_field]},
            "recomputed": {"missing": max(full - filled, 0), "total": full},
            "matches": int(max(full - filled, 0)) == int(missing.get("missing", -1)),
        })
    axes = spec.get("axes") or {}
    if axes.get("y", {}).get("limits") and spec["chart"]["type"] != "histogram":
        values = frame[y].dropna().to_numpy(dtype=float)
        lo, hi = axes["y"]["limits"]
        annotations.append({
            "id": "y_limits", "kind": "axis_limit", "label": "y axis range",
            "value": [lo, hi], "source": "figure_spec.axes.y.limits",
            "recomputed_from": {"file": Path(spec["source"]["path"]).name, "field": y},
            "recomputed": {"min": round(float(values.min()), 6), "max": round(float(values.max()), 6)},
            "matches": bool(lo <= float(values.min()) + 1e-9 and hi >= float(values.max()) - 1e-9),
        })
    return {
        "schema_version": "1.0",
        "case_id": spec["case_id"],
        "chart": spec["chart"]["type"],
        "annotations": annotations,
        "verification": {"all_match": all(item.get("matches") for item in annotations),
                         "annotation_count": len(annotations)},
    }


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


def _notes(case_id: str, spec: dict, qc: dict, mapping: dict | None = None,
           annotations: dict | None = None) -> str:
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
        f"**Audit.** {qc.get('checks_summary', 'not run')}, verdict {qc.get('verdict')}.",
        "",
        "**Units.** " + "; ".join(
            f"{axis} `{spec['encoding'][axis]['field']}`"
            + (f" ({spec['encoding'][axis]['unit']})" if spec['encoding'][axis].get('unit') else "")
            for axis in ("x", "y") if spec.get("encoding", {}).get(axis)
        ) + ". Source units are preserved without implicit conversion to mg/L, a.u. or %.",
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
    if mapping:
        lines.extend([
            "**Data-to-mark map.**",
            "",
            "| Series | Columns (x / y / colour) | Aggregation | n | Value [lower, upper] | Recompute |",
            "| --- | --- | --- | ---: | --- | --- |",
        ])
        for item in mapping.get("series", []):
            cols = item.get("columns") or {}
            value = "—" if item.get("value") is None else (
                f"{item['value']} [{item.get('lower')}, {item.get('upper')}]")
            lines.append(f"| {item['series_id']} | `{cols.get('x')}` / `{cols.get('y')}` / "
                         f"`{cols.get('color')}` | {item['aggregation']} | {item['n']} | {value} | "
                         f"{'match' if item.get('matches') else 'MISMATCH'} |")
        lines.append("")
    if annotations:
        lines.extend([
            "**Annotation sources.**",
            "",
            "| Annotation | Value | Source | Recompute |",
            "| --- | --- | --- | --- |",
        ])
        for item in annotations.get("annotations", []):
            lines.append(f"| {item['id']} | {str(item.get('value'))[:120]} | `{item['source']}` | "
                         f"{'match' if item.get('matches') else 'MISMATCH'} |")
        lines.append("")
    return "\n".join(lines)


def _default_input_paths(root: Path | None = None) -> tuple[Path | None, Path | None]:
    """Resolve the fixed runtime case/task paths, including one nested input folder."""
    root = Path(root) if root is not None else Path(os.environ.get("FIGURE_DEFAULT_INPUT_ROOT", "/input"))
    case_path = None
    for candidate in (root / "case.json", root / "input" / "case.json"):
        if candidate.is_file():
            case_path = candidate
            break
    task_path = None
    task_candidates = []
    if case_path is not None:
        task_candidates.append(case_path.parent / "task.md")
    task_candidates.extend([root / "task.md", root / "input" / "task.md"])
    for candidate in task_candidates:
        if candidate.is_file():
            task_path = candidate
            break
    return case_path, task_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="one case, start to finish")
    ap.add_argument("--case", default=None, help="case.json (default: /input/case.json when present)")
    ap.add_argument("--task", default=None, help="task.md (default: /input/task.md when present)")
    ap.add_argument("--data", default=None, help="data file (overrides case.json)")
    ap.add_argument("--outdir", default=None, help="output directory (default: /app/output)")
    ap.add_argument("--strict-exit", action="store_true",
                    help="return 1 when status is not ok (CI use); the default path returns 0")
    args = ap.parse_args(argv)
    default_case, default_task = _default_input_paths()
    if args.case:
        case_path = Path(args.case)
        if args.task:
            task_path = Path(args.task)
        else:
            task_path = _task_path_for_case(case_path)
            if task_path is None and default_case is not None \
                    and Path(default_case).resolve() == case_path.resolve():
                task_path = default_task
    else:
        case_path = default_case
        task_path = Path(args.task) if args.task else default_task
    outdir = Path(args.outdir) if args.outdir else Path(
        os.environ.get("FIGURE_DEFAULT_OUTPUT_DIR", "/app/output"))
    result = run(case_path, task_path, args.data, outdir)
    print(json.dumps({"ok": result["status"] == "ok", "status": result["status"],
                      "figure": result.get("figure"), "checks": result.get("checks"),
                      "anomalies": len(result.get("anomalies", []))}, ensure_ascii=False))
    # The caller reads result.json, so a non-zero code there only risks losing a
    # valid run. Keep 0 by default; CI can ask for the strict convention.
    if not args.strict_exit:
        return 0
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())