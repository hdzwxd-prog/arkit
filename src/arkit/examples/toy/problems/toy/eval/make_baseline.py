"""toy: write the baseline answers (same format as a route's solution) and their SOURCES.json.  Run once by the
package author, then run make_hashes.py.  Baseline = the best plain rectangular grid: no parameter is left to tune,
so a route cannot present the tuning of one scalar as progress.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

GRIDS = {0: [[i / 3, j / 2] for j in range(3) for i in range(4)],           # 4 x 3 grid, 12 points, spacing 1/3
         1: [[i / 2, j / 2] for j in range(3) for i in range(3)][:7]}       # 3 x 3 grid without two points, spacing 1/2


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1), encoding="utf-8", newline="\n")


for k, pts in GRIDS.items():
    d = C.EVAL / f"baseline_t{k}"
    dump(d / "points.json", {"points": pts})
    dump(d / "SOURCES.json", {"tier": k, "method": "plain rectangular grid", "code": "eval/make_baseline.py",
                              "value": C.min_distance([tuple(p) for p in pts])})
    print(f"tier {k}: {len(pts)} points, min distance {C.min_distance([tuple(p) for p in pts])!r}")
# The tier-0 baseline once more where a reader looks first: <package>/baseline/solution/.
dump(C.PKG / "baseline" / "solution" / "points.json", {"points": GRIDS[0]})
