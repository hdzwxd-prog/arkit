"""Evaluator helpers shared by every package.  STANDARD LIBRARY ONLY: score.py imports this before anything else,
so the hash gate runs before any third-party code.

Keep this file as it is; put what belongs to your problem into score.py and your own model modules.
"""
import hashlib
import json
import sys
from pathlib import Path

EVAL = Path(__file__).resolve().parent
PKG = EVAL.parent
BINARY_SUFFIXES = (".pyc", ".pyo", ".so", ".pyd")


def sha256(p) -> str:
    """sha256 of the file with CRLF normalised to LF, so a Windows and a Linux checkout agree."""
    return hashlib.sha256(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def hashed_files() -> list:
    """Every file under eval/ except the manifest, caches and logs: code, instances, constants.  Whatever the score
    depends on must live under eval/, so that one manifest covers it."""
    out = []
    for p in sorted(EVAL.rglob("*")):
        rel = p.relative_to(PKG).as_posix()
        if not p.is_file() or rel == "eval/HASHES.json" or "__pycache__" in p.parts or rel.endswith(".log"):
            continue
        out.append(rel)
    return out


def current_hashes() -> dict:
    return {f: sha256(PKG / f) for f in hashed_files()}


def check_hashes() -> dict:
    """-> {"ok": bool, "mismatch": [...], "unlisted": [...], "binary": [...]}.  Catches drift only: the manifest
    sits in the package, so the binding check is the orchestrator's fresh copy of its own package."""
    try:
        want = json.loads((EVAL / "HASHES.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "mismatch": ["eval/HASHES.json unreadable"], "unlisted": [], "binary": []}
    have = current_hashes()
    mismatch = sorted(f for f in want if have.get(f) != want[f])
    unlisted = sorted(f for f in have if f not in want)
    binary = sorted(f for f in have if f.endswith(BINARY_SUFFIXES))
    return {"ok": not (mismatch or unlisted or binary), "mismatch": mismatch, "unlisted": unlisted, "binary": binary}


def isolation() -> str:
    """"I" iff the interpreter runs with -I (no user site, no PYTHON* variables, no script directory on sys.path)."""
    return "I" if sys.flags.isolated else "E"


def write_result(out, result: dict) -> None:
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
