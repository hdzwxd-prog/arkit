"""toy problem: shared helpers.  STANDARD LIBRARY ONLY, imported before anything else so the hash gate runs first.

Copy this file as the skeleton of a new evaluator: only N_POINTS, score_files(), load_points() and min_distance()
are about this particular problem; the hashing part is the same for every package.
"""
import hashlib
import json
import math
from pathlib import Path

EVAL = Path(__file__).resolve().parent
PKG = EVAL.parent
PROBLEM = "toy"
N_POINTS = {0: 12, 1: 7}     # tier -> number of points to place
# Best values known in the literature (a witness that there is room above the baseline; not binding, never a score).
REFERENCE = {0: math.sqrt(34.0) / 15.0, 1: 4.0 - 2.0 * math.sqrt(3.0)}
MAX_BYTES = 100_000          # a solution file larger than this is malformed
PENALTY = 0.0                # missing or malformed answer: worse than any set of distinct points
CODE_SUFFIXES = (".py", ".pth", ".pyc", ".pyo", ".so", ".pyd")


def sha256(p) -> str:
    """sha256 of the file with CRLF normalised to LF, so a Windows and a Linux checkout agree."""
    return hashlib.sha256(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def score_files() -> list:
    """Files the primary score depends on (relative to PKG)."""
    return ["eval/_common.py", "eval/score.py"] + [f"eval/baseline_t{k}/points.json" for k in sorted(N_POINTS)]


def guarded_code() -> list:
    """Every code file under eval/: all are hashed and an unlisted one is a mismatch (a planted module would be
    importable by the scorer).  __pycache__ is ignored because score.py imports package modules from source only."""
    return [p.relative_to(PKG).as_posix() for p in sorted(EVAL.rglob("*"))
            if p.is_file() and p.suffix in CODE_SUFFIXES and "__pycache__" not in p.parts]


def current_hashes() -> dict:
    return {f: sha256(PKG / f) for f in sorted(set(score_files() + guarded_code()))}


def package_files() -> list:
    """Every file of the package except what the orchestrator owns or edits (contract.json, routes.json, design.md),
    notes (lit/), scratch (work/, routes/), caches and logs."""
    out = []
    for p in sorted(PKG.rglob("*")):
        rel = p.relative_to(PKG).as_posix()
        if (not p.is_file() or rel.startswith(("routes/", "work/", "lit/")) or "__pycache__" in rel
                or rel.endswith(".log") or rel in ("contract.json", "routes.json", "design.md")):
            continue
        out.append(rel)
    return out


def check_hashes(want: dict):
    """-> (bad {file: sha256 found or None}, unlisted [files the score depends on that the manifest does not list])"""
    bad = {}
    for f, h in want.items():
        try:
            got = sha256(PKG / f)
        except OSError:
            got = None
        if got != h:
            bad[f] = got
    return bad, [f for f in sorted(set(score_files() + guarded_code())) if f not in want]


def load_points(sol_dir, n: int) -> list:
    """Read <sol_dir>/points.json = {"points": [[x, y], ...]} with exactly n points in the closed unit square.
    Pure JSON parsing: nothing from the solution directory is imported or executed.  Raises ValueError."""
    p = Path(sol_dir) / "points.json"
    if p.is_symlink() or not p.is_file():
        raise ValueError("points.json is missing")
    if p.stat().st_size > MAX_BYTES:
        raise ValueError("points.json is too large")
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"points.json is not valid JSON: {str(e)[:120]}") from None
    pts = d.get("points") if isinstance(d, dict) else None
    if not isinstance(pts, list) or len(pts) != n:
        raise ValueError(f'"points" must be a list of exactly {n} pairs')
    out = []
    for i, q in enumerate(pts):
        ok = (isinstance(q, list) and len(q) == 2 and all(
            isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z) and 0.0 <= z <= 1.0 for z in q))
        if not ok:
            raise ValueError(f"point {i} is not a pair of finite numbers in [0, 1]")
        out.append((float(q[0]), float(q[1])))
    return out


def min_distance(pts) -> float:
    return min(math.hypot(a[0] - b[0], a[1] - b[1]) for i, a in enumerate(pts) for b in pts[i + 1:])
