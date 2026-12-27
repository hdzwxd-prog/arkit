"""Artifact kind `problem`: a frozen problem package `problems/<pid>/`.

The package is what a race trusts: a contract, route cards, the problem text and a frozen evaluator.  This module
holds the rules both sides share (which files are hashed, how a score is taken) so that the builder, the checker
and the finalizer cannot drift apart.  Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from arkit import util

DESC_ZH = ("题目包 problems/<pid>/：合同 contract.json、路线卡 routes.json、题面 problem.md、冻结评测器 eval/score.py "
           "与哈希清单 eval/HASHES.json；基线解在 baseline/solution/。检查：文件齐全、竞赛要读的合同字段、哈希一致、"
           "基线解能用 python -I eval/score.py 评分且与合同里的基线值一致。")

REQUIRED_FILES = ("contract.json", "routes.json", "problem.md", "eval/score.py", "eval/HASHES.json")
TIERS = ("strong", "standard", "cheap")          # model tiers; model names never appear in a package
ROUTE_KINDS = ("baseline", "domain", "cross", "new")
BUDGET_INTS = ("rounds_max", "round_minutes", "tokens_per_round", "tokens_per_problem", "max_parallel")
BINARY_SUFFIXES = (".pyc", ".pyo", ".so", ".pyd")  # never allowed under eval/: a forged one would be executed
RID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
# outside package_sha256: what the orchestrator owns or may edit during a race, notes, scratch, route output
_UNSHIPPED_DIRS = ("routes/", "work/", "lit/", ".arkit/")   # .arkit/: agent reply files of the builder
_UNSHIPPED_FILES = ("contract.json", "routes.json", "design.md")


# ---------------------------------------------------------------- small io helpers

def read_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_text(path: Path, text: str) -> None:
    util.write_text(path, text.replace("\r\n", "\n"))


def write_json(path: Path, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=1) + "\n")


def is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# ---------------------------------------------------------------- hashing

def sha256(path: Path) -> str:
    """sha256 with CRLF normalised to LF, so a Windows and a Linux checkout agree."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _files(root: Path):
    for p in sorted(root.rglob("*")):
        if p.is_file():
            yield p, p.relative_to(root).as_posix()


def eval_files(pkg: Path) -> list[str]:
    """Everything the score may depend on: every file under eval/ except the manifest itself, caches and logs."""
    out = []
    for _, rel in _files(Path(pkg)):
        if not rel.startswith("eval/") or rel == "eval/HASHES.json":
            continue
        if "__pycache__" in rel.split("/") or rel.endswith(".log"):
            continue
        out.append(rel)
    return out


def eval_hashes(pkg: Path) -> dict:
    return {rel: sha256(Path(pkg) / rel) for rel in eval_files(pkg)}


def package_files(pkg: Path) -> list[str]:
    out = []
    for _, rel in _files(Path(pkg)):
        if rel.startswith(_UNSHIPPED_DIRS) or rel in _UNSHIPPED_FILES:
            continue
        if "__pycache__" in rel.split("/") or rel.endswith(".log"):
            continue
        out.append(rel)
    return out


def package_hashes(pkg: Path) -> dict:
    return {rel: sha256(Path(pkg) / rel) for rel in package_files(pkg)}


def forbidden_code(pkg: Path) -> list[str]:
    """Bytecode and extension modules under eval/ (a planted one would run inside the evaluator)."""
    return [rel for _, rel in _files(Path(pkg))
            if rel.startswith("eval/") and (rel.endswith(BINARY_SUFFIXES) or "__pycache__" in rel.split("/"))]


CODE_SUFFIXES = (".py", ".pth")


def verify_manifest(pkg: Path, want, label: str) -> list[str]:
    """Check a {package-relative path: sha256} manifest.  Every listed file must exist and match; every code file
    under eval/ must be listed (an unlisted module would be importable by the evaluator).  Data files that the
    evaluator does not read need not be listed, so packages built by hand with a narrower manifest stay valid."""
    pkg = Path(pkg)
    if isinstance(want, dict) and isinstance(want.get("files"), dict):
        want = want["files"]
    if not isinstance(want, dict) or not want:
        return [f"{label} 不是非空的 {{路径: sha256}} 对象"]
    out, listed = [], set()
    for rel, h in want.items():
        f = next((x for x in (pkg / rel, pkg / "eval" / rel) if x.is_file()), None)
        if f is None:
            out.append(f"{label}：清单里的文件不存在 {rel}")
            continue
        listed.add(f.relative_to(pkg).as_posix())
        # the kit hashes with CRLF folded to LF; a manifest made with plain sha256 is accepted too
        if not isinstance(h, str) or h.lower() not in (sha256(f), hashlib.sha256(f.read_bytes()).hexdigest()):
            out.append(f"{label}：哈希不一致 {rel}")
    for rel in eval_files(pkg):
        if rel.endswith(CODE_SUFFIXES) and rel not in listed:
            out.append(f"{label}：eval/ 下的代码文件不在清单里 {rel}")
    return out


# ---------------------------------------------------------------- scoring

def tier_ids(contract: dict) -> list[int]:
    out = []
    for t in contract.get("tiers") or []:
        if isinstance(t, dict) and isinstance(t.get("tier"), int) and not isinstance(t.get("tier"), bool):
            out.append(t["tier"])
    return out


def baseline_solutions(pkg: Path, contract: dict) -> dict[int, Path]:
    """tier -> directory of the baseline solution (same file format as a route submission).

    `contract.baseline.solution` may map tiers to package-relative paths; otherwise baseline/solution/ belongs to the
    first tier and baseline/solution_t<K>/ (or, in hand-built packages, eval/baseline_t<K>/) to tier K."""
    pkg = Path(pkg)
    tiers = tier_ids(contract)
    out: dict[int, Path] = {}
    declared = (contract.get("baseline") or {}).get("solution")
    if isinstance(declared, dict):
        for k, rel in declared.items():
            # contract.json is not covered by the hashes: a declared path may only name a directory of the package
            if str(k).lstrip("-").isdigit() and isinstance(rel, str) and (pkg / rel).is_dir() \
                    and (pkg / rel).resolve().is_relative_to(pkg.resolve()):
                out[int(k)] = pkg / rel
    if tiers and tiers[0] not in out and (pkg / "baseline" / "solution").is_dir():
        out[tiers[0]] = pkg / "baseline" / "solution"
    for k in tiers:
        for d in (pkg / "baseline" / f"solution_t{k}", pkg / "eval" / f"baseline_t{k}"):
            if k not in out and d.is_dir():
                out[k] = d
    return out


def _copy_fresh(pkg: Path, dst: Path) -> None:
    for p, rel in _files(Path(pkg)):
        if rel.startswith(("routes/", "work/", ".arkit/")) or "__pycache__" in rel.split("/"):
            continue
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst / rel)


def score(pkg: Path, solution: Path, tier: int, *, timeout_s: int = 1800, python: str | None = None) -> dict:
    """One binding score: the evaluator runs with `python -I` from a fresh copy of the package in a temporary
    directory the solution's author never wrote to.  Returns
    {"ok", "value", "why", "rc", "data" (the evaluator's JSON or None), "seconds"}; never raises for a bad result."""
    import time
    t0 = time.time()
    res = {"ok": False, "value": None, "why": "", "rc": None, "data": None, "seconds": 0.0}
    with tempfile.TemporaryDirectory(prefix="arkit_score_") as d:
        fresh = Path(d) / "pkg"
        _copy_fresh(Path(pkg), fresh)
        sol = Path(d) / "solution"
        if Path(solution).is_dir():
            shutil.copytree(solution, sol, symlinks=False, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            sol.mkdir()
        out = Path(d) / "score.json"
        env = dict(os.environ)
        # one thread per process: numerical libraries otherwise multiply the load by the core count
        for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
            env[k] = "1"
        env["PYTHONUTF8"] = "1"
        argv = [python or sys.executable, "-I", "-B", str(fresh / "eval" / "score.py"),
                "--tier", str(int(tier)), "--solution", str(sol), "--out", str(out)]
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        try:
            p = subprocess.run(argv, cwd=str(fresh), env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=timeout_s, **kw)
            res["rc"] = p.returncode
            tail = (p.stderr or p.stdout or b"").decode("utf-8", errors="replace").strip()[-400:]
        except subprocess.TimeoutExpired:
            res["why"] = f"evaluator timed out after {timeout_s} s"
            return res
        except OSError as e:
            res["why"] = f"evaluator could not start: {e}"
            return res
        finally:
            res["seconds"] = round(time.time() - t0, 2)
        try:
            data = read_json(out)
        except (OSError, ValueError):
            res["why"] = f"evaluator wrote no readable result (rc={res['rc']}): {tail}"
            return res
    res["data"] = data
    prim = data.get("primary") if isinstance(data, dict) else None
    value = prim.get("value") if isinstance(prim, dict) else None
    if data.get("hash_ok") is not True:
        res["why"] = "hash_ok is not true (the evaluator files differ from eval/HASHES.json)"
    elif data.get("isolation") != "I":
        res["why"] = 'isolation is not "I" (the evaluator must report that it ran with python -I)'
    elif not is_num(value):
        res["why"] = f"primary.value is not a finite number (rc={res['rc']}): {tail}"
    else:
        res.update(ok=True, value=float(value))
    return res


def same_value(a: float, b: float, noise: float = 0.0) -> bool:
    return abs(a - b) <= max(float(noise or 0.0), 1e-9 * max(abs(a), abs(b)), 1e-12)


# ---------------------------------------------------------------- the check

def check_contract(contract, *, frozen: bool = True) -> list[str]:
    """The fields the race reads.  `frozen=False` is the builder's view before it stamps package_sha256."""
    if not isinstance(contract, dict):
        return ["contract.json 不是 JSON 对象"]
    out = []
    if not (contract.get("pid") or contract.get("quest_id")):
        out.append("contract.json 缺 pid")
    if not str(contract.get("essence_zh") or contract.get("essence") or "").strip():
        out.append("contract.json 缺 essence_zh（不可改的问题本质）")
    obj = contract.get("objective")
    if not isinstance(obj, dict):
        out.append("contract.json 缺 objective")
        obj = {}
    if not str(obj.get("metric") or "").strip():
        out.append("contract.objective.metric 为空（主指标的文字定义）")
    if obj.get("better") not in ("lower", "higher"):
        out.append('contract.objective.better 必须是 "lower" 或 "higher"')
    if not is_num(obj.get("noise")) or obj.get("noise", 0) < 0:
        out.append("contract.objective.noise 必须是非负数（小于它的差别不算改进）")
    tiers = contract.get("tiers")
    ids = tier_ids(contract)
    if not isinstance(tiers, list) or not tiers or len(ids) != len(tiers) or len(set(ids)) != len(ids):
        out.append("contract.tiers 必须是非空列表，每项有互不相同的整数 tier")
    base = contract.get("baseline")
    per = base.get("per_tier") if isinstance(base, dict) else None
    if not isinstance(per, dict) or not per:
        out.append('contract.baseline.per_tier 缺失（形如 {"0": 基线值}）')
    else:
        for k, v in per.items():
            if not str(k).lstrip("-").isdigit() or int(k) not in ids:
                out.append(f"contract.baseline.per_tier 的键 {k!r} 不是合同里的 tier")
            elif not is_num(v):
                out.append(f"contract.baseline.per_tier[{k!r}] 不是有限数")
        if ids and str(ids[0]) not in per:
            out.append(f"contract.baseline.per_tier 缺第一个 tier（{ids[0]}）的基线值")
    bud = contract.get("budget")
    if not isinstance(bud, dict):
        out.append("contract.json 缺 budget")
    else:
        for k in BUDGET_INTS:
            v = bud.get(k)
            if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
                out.append(f"contract.budget.{k} 必须是正整数")
        for role, m in (bud.get("models") or {}).items():
            if not isinstance(m, dict) or m.get("tier") not in TIERS:
                out.append(f"contract.budget.models.{role}.tier 必须是 {' | '.join(TIERS)}")
            elif m.get("model"):
                out.append(f"contract.budget.models.{role} 不能写模型名，只写 tier")
    if frozen and not isinstance(contract.get("package_sha256"), dict):
        out.append("contract.json 没有 package_sha256：题目包还没冻结（build 的最后一步写入）")
    return out


def check_routes(routes) -> list[str]:
    rs = routes.get("routes") if isinstance(routes, dict) else None
    if not isinstance(rs, list) or not rs:
        return ['routes.json 必须形如 {"routes": [...]}，且至少一条路线']
    out, seen = [], set()
    for i, r in enumerate(rs):
        if not isinstance(r, dict):
            out.append(f"routes.json 第 {i + 1} 条不是对象")
            continue
        rid = r.get("rid")
        if not isinstance(rid, str) or not RID_RE.match(rid):
            out.append(f"routes.json 第 {i + 1} 条的 rid 不合法（字母数字开头，只含字母数字、-、_）")
        elif rid.lower() in seen or rid.lower() == "baseline":
            out.append(f"routes.json 的 rid {rid} 重复或与 baseline 冲突")
        else:
            seen.add(rid.lower())
        if not str(r.get("title_zh") or r.get("title") or "").strip():
            out.append(f"routes.json 路线 {rid} 缺 title_zh")
        if not str(r.get("card_zh") or r.get("card") or "").strip():
            out.append(f"routes.json 路线 {rid} 缺 card_zh（思路、第一个实验、成功标准、争取的结论）")
        if r.get("kind") not in ROUTE_KINDS:
            out.append(f"routes.json 路线 {rid} 的 kind 必须是 {' | '.join(ROUTE_KINDS)}")
        if r.get("tier") is not None and r.get("tier") not in TIERS:
            out.append(f"routes.json 路线 {rid} 的 tier 必须是 {' | '.join(TIERS)}")
        if r.get("model"):
            out.append(f"routes.json 路线 {rid} 不能写模型名，只写 tier")
    return out


def check(path: Path, project=None, *, frozen: bool = True, run_eval: bool = True) -> list[str]:
    """Problems of the package at `path` (empty list = valid)."""
    pkg = Path(path)
    if not pkg.is_dir():
        return [f"题目包目录不存在：{pkg}"]
    out = [f"缺文件 {rel}" for rel in REQUIRED_FILES if not (pkg / rel).is_file()]
    contract = routes = None
    if (pkg / "contract.json").is_file():
        try:
            contract = read_json(pkg / "contract.json")
        except ValueError as e:
            out.append(f"contract.json 不是合法 JSON：{e}")
    if (pkg / "routes.json").is_file():
        try:
            routes = read_json(pkg / "routes.json")
        except ValueError as e:
            out.append(f"routes.json 不是合法 JSON：{e}")
    if contract is not None:
        out += check_contract(contract, frozen=frozen)
    if routes is not None:
        out += check_routes(routes)
    if (pkg / "problem.md").is_file() and not (pkg / "problem.md").read_text(encoding="utf-8", errors="replace").strip():
        out.append("problem.md 是空的")

    out += [f"eval/ 下不允许字节码或扩展模块：{rel}" for rel in forbidden_code(pkg)]
    hashes_ok = False
    if (pkg / "eval" / "HASHES.json").is_file():
        try:
            bad = verify_manifest(pkg, read_json(pkg / "eval" / "HASHES.json"), "eval/HASHES.json")
            out += bad
            hashes_ok = not bad
        except ValueError as e:
            out.append(f"eval/HASHES.json 不是合法 JSON：{e}")
    if frozen and isinstance(contract, dict) and isinstance(contract.get("package_sha256"), dict):
        out += verify_manifest(pkg, contract["package_sha256"], "contract.package_sha256")

    # the baseline must go through the same door as every route: python -I, fresh copy, hash gate
    if run_eval and hashes_ok and isinstance(contract, dict) and (pkg / "eval" / "score.py").is_file():
        per = (contract.get("baseline") or {}).get("per_tier") or {}
        noise = (contract.get("objective") or {}).get("noise") or 0.0
        for tier, sol in sorted(baseline_solutions(pkg, contract).items()):
            r = score(pkg, sol, tier)
            if not r["ok"]:
                out.append(f"基线解（tier {tier}）过不了评测器：{r['why']}")
            elif is_num(per.get(str(tier))) and not same_value(r["value"], per[str(tier)], noise if is_num(noise) else 0):
                out.append(f"基线解（tier {tier}）复评得 {r['value']:.6g}，合同写的是 {per[str(tier)]:.6g}，差别超过噪声")
    return out
