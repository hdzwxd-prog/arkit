"""toy scorer:  python -I score.py --tier K --solution DIR --out FILE      (standard library only, well under a second)

1. Hash gate: every file the score depends on and every code file under eval/ is compared with eval/HASHES.json.
   A mismatch gives hash_ok=false, primary.value=null and exit code 2; nothing is scored.  This catches drift only
   (the manifest sits in the package); the binding score is the orchestrator's own run on a fresh unpack.
2. File mode only: reads DIR/points.json = {"points": [[x, y], ...]}.  No code from DIR is imported or executed.
3. primary = the smallest distance between two of the points (higher is better).  A missing or malformed answer
   scores 0, which is worse than any set of distinct points, and is listed in input_errors.
isolation = "I" iff the interpreter runs with -I (required for the binding re-score).
"""
import argparse
import json
import sys
from pathlib import Path


def _guard_imports(eval_dir: Path):
    """Modules in eval/ are imported ONLY from .py source: bytecode caches are never read (a forged __pycache__/*.pyc
    would otherwise run), extension modules there are not importable, and no bytecode is written."""
    import importlib.machinery as IM
    sys.dont_write_bytecode = True
    root = eval_dir.resolve()

    class _SourceOnly(IM.SourceFileLoader):
        def path_stats(self, path):
            raise OSError("bytecode disabled for package code")

    def _hook(path):
        try:
            rp = Path(path).resolve()
        except Exception:  # noqa: BLE001
            raise ImportError(path) from None
        if rp == root or root in rp.parents:
            return IM.FileFinder(path, (_SourceOnly, [".py"]))
        raise ImportError(path)

    sys.path_hooks.insert(0, _hook)
    sys.path_importer_cache.clear()


_guard_imports(Path(__file__).resolve().parent)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", type=int, required=True, choices=sorted(C.N_POINTS))
    ap.add_argument("--solution", required=True, help="directory holding points.json")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = {"problem": C.PROBLEM, "tier": a.tier,
           "primary": {"name": "min_pairwise_distance", "value": None, "better": "higher"},
           "hash_ok": False, "isolation": "I" if sys.flags.isolated else "E"}
    try:
        want = json.loads((C.EVAL / "HASHES.json").read_text(encoding="utf-8"))
        bad, unlisted = C.check_hashes(want)
    except (OSError, ValueError) as e:
        bad, unlisted = {"eval/HASHES.json": f"unreadable: {e}"}, []
    if bad or unlisted:
        res["hash_mismatch"] = {"changed": bad, "unlisted": unlisted}
        rc = 2
    else:
        n, errors = C.N_POINTS[a.tier], []
        try:
            value = C.min_distance(C.load_points(a.solution, n))
        except ValueError as e:
            value, errors = C.PENALTY, [str(e)]
        res["hash_ok"] = True
        res["primary"]["value"] = value
        res["secondary"] = {"feasible_rate": 0.0 if errors else 1.0, "n_points": n,
                            "ratio_to_reference": value / C.REFERENCE[a.tier]}
        res["input_errors"] = errors
        rc = 0
    Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())
