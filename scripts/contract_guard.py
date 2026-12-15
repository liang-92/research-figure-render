"""Validate result.json against the contract the platform handed down.

The platform may describe the contract in several shapes. All of them are
normalised to one field list here, so the guard can be reused across cases and so
a missing field fails loudly instead of scoring zero silently.

    python scripts/contract_guard.py --case /input/case.json --result /app/output/result.json \
        --out /app/output/guard_report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from theme import read_json, write_json  # noqa: E402

TYPE_MAP = {
    "str": "string",
    "string": "string",
    "text": "string",
    "int": "integer",
    "integer": "integer",
    "float": "number",
    "number": "number",
    "double": "number",
    "bool": "boolean",
    "boolean": "boolean",
    "dict": "object",
    "object": "object",
    "list": "array",
    "array": "array",
    "path": "path",
    "file": "path",
    "image": "path",
}


def normalise_contract(contract) -> list[dict]:
    """Accept every shape the platform uses and return [{name,type,required}]."""
    if contract is None:
        return []
    if isinstance(contract, dict) and "output_contract" in contract:
        contract = contract["output_contract"]
    if isinstance(contract, list):
        fields = []
        for item in contract:
            if isinstance(item, str):
                fields.append({"name": item, "type": "string", "required": True})
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                fields.append({
                    "name": name,
                    "type": TYPE_MAP.get(str(item.get("type", "string")).lower(), "string"),
                    "required": bool(item.get("required", True)),
                    "enum": item.get("enum"),
                })
        return [f for f in fields if f["name"]]
    if isinstance(contract, dict):
        if "properties" in contract:
            required = set(contract.get("required", list(contract["properties"].keys())))
            fields = []
            for name, spec in contract["properties"].items():
                spec = spec if isinstance(spec, dict) else {"type": str(spec)}
                fields.append({
                    "name": name,
                    "type": TYPE_MAP.get(str(spec.get("type", "string")).lower(), "string"),
                    "required": name in required,
                    "enum": spec.get("enum"),
                })
            return fields
        if "fields" in contract:
            return normalise_contract(contract["fields"])
        # plain name -> type mapping
        return [
            {"name": k, "type": TYPE_MAP.get(str(v).lower(), "string"), "required": True}
            for k, v in contract.items()
            if isinstance(v, str)
        ]
    return []


def _type_ok(value, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "path":
        return isinstance(value, str)
    return True


def validate(result: dict, fields: list[dict], base_dir: Path | None = None, check_paths: bool = False) -> dict:
    findings = []
    for field in fields:
        name = field["name"]
        present = name in result
        value = result.get(name)
        status, detail = "ok", None
        if not present:
            status, detail = ("missing" if field["required"] else "absent_optional"), "field not in result.json"
        elif field["type"] == "string" and isinstance(value, str) and not value.strip():
            status, detail = "empty", "empty string"
        elif value is None and field["required"]:
            status, detail = "null", "null value for a required field"
        elif not _type_ok(value, field["type"]):
            status, detail = "type_mismatch", f"expected {field['type']}, got {type(value).__name__}"
        elif field.get("enum") and value not in field["enum"]:
            status, detail = "enum_mismatch", f"value not in {field['enum']}"
        elif field["type"] == "path" and check_paths and isinstance(value, str):
            candidate = Path(value)
            if not candidate.is_absolute() and base_dir is not None:
                candidate = Path(base_dir) / candidate
            if not candidate.exists():
                status, detail = "path_missing", f"{candidate} does not exist"
        findings.append({"field": name, "required": field["required"], "expected": field["type"],
                         "status": status, "detail": detail})
    failures = [f for f in findings if f["status"] not in ("ok", "absent_optional")]
    return {
        "ok": not failures,
        "fields_checked": len(findings),
        "failures": failures,
        "findings": findings,
        "verdict": "pass" if not failures else "fail",
    }


DEFAULT_FIELDS = [
    {"name": "case_id", "type": "string", "required": True},
    {"name": "status", "type": "string", "required": True},
    {"name": "figure", "type": "object", "required": True},
    {"name": "checks", "type": "object", "required": True},
    {"name": "anomalies", "type": "array", "required": True},
    {"name": "uncertainty", "type": "array", "required": False},
    {"name": "sources", "type": "array", "required": True},
    {"name": "change_records", "type": "array", "required": True},
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="validate result.json against output_contract")
    ap.add_argument("--case", default=None, help="case.json that may carry output_contract")
    ap.add_argument("--contract", default=None, help="standalone contract json")
    ap.add_argument("--result", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--check-paths", action="store_true")
    ap.add_argument("--emit-schema", default=None, help="write the normalised field list and exit")
    ap.add_argument("--allow-default", action="store_true",
                    help="fall back to the built-in field list when no contract is supplied")
    args = ap.parse_args(argv)

    contract = None
    source = "none"
    if args.contract:
        contract = read_json(Path(args.contract))
        source = args.contract
    elif args.case and Path(args.case).exists():
        case = read_json(Path(args.case))
        contract = case.get("output_contract") or case.get("outputContract")
        source = args.case
    fields = normalise_contract(contract)
    if not fields:
        if not args.allow_default:
            report = {"ok": False, "verdict": "fail", "reason": "no output_contract found",
                      "source": source, "failures": [], "findings": []}
            write_json(Path(args.out), report)
            print(json.dumps({"ok": False, "error": "no output_contract found", "source": source}, ensure_ascii=False))
            return 2
        fields = DEFAULT_FIELDS
        source = "builtin-default"

    if args.emit_schema:
        write_json(Path(args.emit_schema), {"source": source, "fields": fields})
        print(json.dumps({"ok": True, "fields": len(fields), "schema": args.emit_schema}, ensure_ascii=False))
        return 0

    result = read_json(Path(args.result)) if Path(args.result).exists() else None
    if result is None:
        report = {"ok": False, "verdict": "fail", "reason": "result.json missing", "source": source,
                  "failures": [{"field": "*", "status": "missing_file"}], "findings": []}
        write_json(Path(args.out), report)
        print(json.dumps({"ok": False, "error": "result.json missing"}, ensure_ascii=False))
        return 2

    report = validate(result, fields, base_dir=Path(args.result).parent, check_paths=args.check_paths)
    report["source"] = source
    report["case_id"] = result.get("case_id")
    write_json(Path(args.out), report)
    print(json.dumps({"ok": report["ok"], "failures": [f["field"] for f in report["failures"]],
                      "checked": report["fields_checked"], "out": args.out}, ensure_ascii=False))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())