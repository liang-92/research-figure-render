"""Six-way packaging audit: file count, size, binary, symlink, credentials, frontmatter.

Run it on the package before every submission. Anything it flags is something the
platform will reject, or something a reviewer will read as carelessness.

    python scripts/compliance_check.py --root . --out compliance.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from theme import write_json  # noqa: E402

LIMITS = {"max_files": 50, "max_file_bytes": 500 * 1024, "max_total_bytes": 2 * 1024 * 1024,
          "max_skill_bytes": 8 * 1024}

CREDENTIAL_PATTERNS = [
    (r"\bsk-[A-Za-z0-9]{16,}\b", "openai-style secret key"),
    (r"\bgh[pousr]_[A-Za-z0-9]{20,}\b", "github token"),
    (r"\bAKIA[0-9A-Z]{16}\b", "aws access key id"),
    (r"(?i)\bapi[_-]?key\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]", "hard-coded api key"),
    (r"(?i)\bpassword\s*[:=]\s*['\"][^'\"]{6,}['\"]", "hard-coded password"),
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key block"),
]

SKIP_DIRS = {".git", "outputs", ".pytest_cache", "node_modules"}
FORBIDDEN = {"_t", "_tmp", "work", "__pycache__"}


def iter_files(root: Path):
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.is_file() or path.is_symlink():
            yield path


def scan(root: Path) -> dict:
    files = list(iter_files(root))
    findings = {"file_count": 0, "total_bytes": 0, "binary": [], "symlinks": [], "credentials": [],
                "too_large": [], "non_utf8": [], "long_lines": [], "forbidden": []}
    total = 0
    for path in files:
        rel = str(path.relative_to(root)).replace("\\", "/")
        if set(rel.split("/")) & FORBIDDEN:
            findings["forbidden"].append({"path": rel})
        if path.is_symlink():
            findings["symlinks"].append({"path": rel, "target": os.readlink(path)})
            continue
        size = path.stat().st_size
        total += size
        findings["file_count"] += 1
        if size > LIMITS["max_file_bytes"]:
            findings["too_large"].append({"path": rel, "bytes": size})
        blob = path.read_bytes()
        if b"\x00" in blob[:4096]:
            findings["binary"].append({"path": rel, "bytes": size})
            continue
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError:
            findings["non_utf8"].append({"path": rel})
            continue
        for pattern, label in CREDENTIAL_PATTERNS:
            if re.search(pattern, text):
                findings["credentials"].append({"path": rel, "kind": label})
        for line_no, line in enumerate(text.splitlines(), start=1):
            if len(line) > 5000:
                findings["long_lines"].append({"path": rel, "line": line_no, "chars": len(line)})
    findings["total_bytes"] = total
    return findings


def frontmatter_check(root: Path) -> dict:
    skill = root / "SKILL.md"
    if not skill.exists():
        return {"ok": False, "reason": "SKILL.md missing"}
    blob = skill.read_text(encoding="utf-8", errors="replace")
    size = skill.stat().st_size
    fm = {}
    if blob.startswith("---"):
        end = blob.find("\n---", 3)
        block = blob[3:end] if end != -1 else ""
        for line in block.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                fm[key.strip()] = value.strip()
    return {
        "ok": bool(fm.get("name") and fm.get("description")) and size <= LIMITS["max_skill_bytes"],
        "has_frontmatter": blob.startswith("---"),
        "name": fm.get("name"),
        "description_chars": len(fm.get("description", "")),
        "bytes": size,
        "max_bytes": LIMITS["max_skill_bytes"],
        "extra_keys": sorted(set(fm) - {"name", "description"}),
    }


def evaluate(root: Path) -> dict:
    findings = scan(root)
    fm = frontmatter_check(root)
    checks = []

    def add(cid, name, ok, detail, severity="P0"):
        checks.append({"id": cid, "name": name, "status": "pass" if ok else "fail", "detail": detail,
                       "severity": severity})

    add("file_count", f"text files <= {LIMITS['max_files']}", findings["file_count"] <= LIMITS["max_files"],
        {"count": findings["file_count"]})
    add("per_file_size", f"each file <= {LIMITS['max_file_bytes'] // 1024} KB",
        not findings["too_large"], {"offenders": findings["too_large"]})
    add("total_size", "package total <= 2 MB", findings["total_bytes"] <= LIMITS["max_total_bytes"],
        {"bytes": findings["total_bytes"]})
    add("no_binary", "no binary payloads", not findings["binary"], {"offenders": findings["binary"]})
    add("no_base64_blobs", "no base64-sized single lines", not findings["long_lines"],
        {"offenders": findings["long_lines"]}, severity="P1")
    add("utf8", "every text file decodes as UTF-8", not findings["non_utf8"], {"offenders": findings["non_utf8"]})
    add("no_symlink", "no symbolic links", not findings["symlinks"], {"offenders": findings["symlinks"]})
    add("no_workdirs", "no _t, _tmp, work or __pycache__ inside the package",
        not findings["forbidden"], {"offenders": findings["forbidden"]})
    add("no_credentials", "no embedded keys or passwords", not findings["credentials"],
        {"offenders": findings["credentials"]})
    add("frontmatter", "SKILL.md has name + description and stays under 8 KB", fm["ok"], fm)
    failed = [c for c in checks if c["status"] == "fail"]
    return {
        "root": ".",
        "total_bytes": findings["total_bytes"],
        "checks": checks,
        "findings": findings,
        "frontmatter": fm,
        "p0": [c["id"] for c in failed if c["severity"] == "P0"],
        "p1": [c["id"] for c in failed if c["severity"] == "P1"],
        "verdict": "pass" if not failed else "fail",
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="package compliance audit")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default="compliance.json")
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args(argv)
    report = evaluate(Path(args.root).resolve())
    write_json(Path(args.out), report)
    print(json.dumps({"ok": report["verdict"] == "pass", "p0": report["p0"], "p1": report["p1"],
                      "files": report["findings"]["file_count"],
                      "total_kb": round(report["findings"]["total_bytes"] / 1024, 1)}, ensure_ascii=False))
    if args.strict and report["verdict"] != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())