"""Worked example of a frozen evaluator:  python -I -B eval/score.py --tier K --solution DIR --out FILE

The example problem: for every instance (points x_j, y_j in eval/scen_tier<K>.json) submit a straight line
y = a*x + b; primary = mean over instances of the root-mean-square residual, lower is better.

What every evaluator must keep from this file:
1. Hash gate first: eval/HASHES.json against the files; on a mismatch hash_ok=false, primary.value=null, exit 2.
2. File mode only: it reads DATA files from DIR (here DIR/answer.json = {"<instance id>": {"a": .., "b": ..}}),
   never imports or runs anything from DIR, and recomputes the metric itself with its own model.
3. A missing, malformed or infeasible answer gets a fixed PENALTY worse than any feasible one; the run still
   ends with a number.
4. Output fields the orchestrator reads: primary {name, value, better}, tier, hash_ok, isolation, secondary.
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path


def _guard_imports(eval_dir: Path) -> None:
    """Modules in eval/ are imported ONLY from .py source: byte-code caches are never read (a forged one would run
    inside the evaluator), extension modules there are not importable, no byte code is written."""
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
sys.path.append(str(Path(__file__).resolve().parent))   # python -I does not put the script directory on sys.path
import _common as C  # noqa: E402

NAME = "mean RMS residual of the submitted line"
BETTER = "lower"
PENALTY = 1.0e3          # worse than any finite line on these instances
MAX_BYTES = 1_000_000    # a larger answer file is malformed
MAX_ABS = 1.0e6


def _num(z) -> bool:
    return isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z) and abs(z) <= MAX_ABS


def load_answer(sol: Path) -> dict:
    """Pure JSON parsing; raises ValueError with a reason."""
    p = sol / "answer.json"
    if p.is_symlink() or not p.is_file():
        raise ValueError("answer.json is missing")
    if p.stat().st_size > MAX_BYTES:
        raise ValueError("answer.json is too large")
    try:
        d = json.loads(p.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(f"answer.json is not valid JSON: {str(e)[:120]}") from None
    if not isinstance(d, dict):
        raise ValueError("answer.json must be an object {instance id: {a, b}}")
    return d


def residual(inst: dict, ans) -> float:
    if not isinstance(ans, dict) or not _num(ans.get("a")) or not _num(ans.get("b")):
        raise ValueError("needs finite numbers a and b")
    a, b = float(ans["a"]), float(ans["b"])
    return math.sqrt(sum((a * x + b - y) ** 2 for x, y in zip(inst["xs"], inst["ys"])) / len(inst["xs"]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", type=int, required=True)
    ap.add_argument("--solution", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    t0 = time.time()
    res = {"primary": {"name": NAME, "value": None, "better": BETTER}, "tier": a.tier, "isolation": C.isolation()}
    gate = C.check_hashes()
    if not gate["ok"]:
        C.write_result(a.out, dict(res, hash_ok=False, hash_detail=gate))
        sys.exit(2)
    scen = C.EVAL / f"scen_tier{a.tier}.json"
    if not scen.is_file():
        C.write_result(a.out, dict(res, hash_ok=True, error=f"no instances for tier {a.tier}"))
        sys.exit(3)
    instances = json.loads(scen.read_text(encoding="utf-8"))["instances"]
    errors, per = {}, []
    try:
        answer = load_answer(Path(a.solution))
    except ValueError as e:
        answer, errors["_file"] = {}, str(e)
    for inst in instances:
        try:
            v, ok = residual(inst, answer.get(inst["id"])), True
        except ValueError as e:
            v, ok = PENALTY, False
            errors[inst["id"]] = str(e)
        per.append({"id": inst["id"], "value": v, "feasible": ok})
    res["primary"]["value"] = sum(p["value"] for p in per) / len(per)
    res.update(hash_ok=True, n_instances=len(per), per_instance=per, input_errors=errors,
               secondary={"feasible_rate": sum(p["feasible"] for p in per) / len(per),
                          "worst_instance": max(p["value"] for p in per)},
               wall_seconds=round(time.time() - t0, 3))
    C.write_result(a.out, res)
    print(f"tier {a.tier}: primary={res['primary']['value']:.6g} feasible={res['secondary']['feasible_rate']:.2f} "
          f"isolation={res['isolation']}")


if __name__ == "__main__":
    main()
