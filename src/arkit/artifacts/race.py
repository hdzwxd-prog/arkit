"""Kind `race`: the directory of one route race, runs/<pid>/ (produced by the capability solve).

What makes a race usable downstream is that its numbers are the orchestrator's. Everything under runs/<pid>/ is
writable by the route agents (same user, same machine), so this check does not take a file's word for it:
  * every score file must be vouched for by state.json (route of the race, tier, value, digest of the kept solution);
  * and, when the orchestrator's seal is found, by the seal: sha256 of every file it wrote under scores/, kept in
    its own step directory (.arkit/plans/<plan>/steps/<step>/solve_seal.json), where routes have no business;
  * the contract fields and route cards that define the result must still be what the race started with.
A race copied out of its project has no seal; then only the state.json checks apply.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

DESC_ZH = "路线竞赛目录 runs/<pid>/：state.json（各路线已结束）、routes/<rid>/ 交付物、编排器写的 scores/"

NEED = ("STATE.md", "journal.jsonl", "claims.json", "patches.json")
SEAL = "solve_seal.json"
SCORE_RE = re.compile(r"^score_t(-?\d+)_(.+)\.json$")
SEALED_RE = re.compile(r"^(score|bc)_t-?\d+_.+\.json$")
EDITABLE = ("budget",)          # the only part of contract.json a running race lets its owner change


def _load(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def file_sha(p: Path) -> str | None:
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    except OSError:
        return None


def tree_digest(d: Path) -> str | None:
    """digest of a solution directory: relative names and contents of its regular files"""
    d = Path(d)
    if not d.is_dir():
        return None
    h = hashlib.sha256()
    for f in sorted(x for x in d.rglob("*") if x.is_file()):
        h.update(f.relative_to(d).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


# ---------------------------------------------------------------- the one acceptance rule of a binding score
def accepted(score) -> tuple[float | None, str | None]:
    """(value, None) when an evaluator output counts, else (None, why). Same rule as arkit.artifacts.problem.score:
    hash_ok strictly true, isolation "I" (the evaluator saw python -I), primary.value a finite number."""
    prim = score.get("primary") if isinstance(score, dict) else None
    if not isinstance(prim, dict):
        return None, "evaluator output has no primary object"
    if score.get("hash_ok") is not True:
        return None, "evaluator reported hash_ok != true: score rejected"
    if score.get("isolation") != "I":
        return None, 'evaluator did not report isolation "I" (it must run under python -I): score rejected'
    v = prim.get("value")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None, "evaluator gave no finite primary.value"
    return v, None


# ---------------------------------------------------------------- what a race locks at its start
def canon(o) -> str:
    return json.dumps(o, sort_keys=True, ensure_ascii=False)


def locked(contract: dict) -> dict:
    """the part of contract.json that defines the result: everything except the budget"""
    return {k: v for k, v in contract.items() if k not in EDITABLE}


def route_map(routes_json) -> dict[str, dict] | None:
    rs = routes_json.get("routes") if isinstance(routes_json, dict) else None
    if not isinstance(rs, list):
        return None
    return {str(r.get("rid")): r for r in rs if isinstance(r, dict)}


def lock_drift(seal: dict, contract, routes_json) -> list[str]:
    """What differs between the sealed contract / route entries and the files now. New and removed routes are not
    drift (the owner may add or drop routes between runs); a changed entry of a sealed route is."""
    out = []
    if not isinstance(contract, dict):
        out.append("contract.json: unreadable")
    else:
        was, now = seal.get("contract") or {}, locked(contract)
        out += [f"contract.json: {k}" for k in sorted(set(was) | set(now)) if canon(was.get(k)) != canon(now.get(k))]
    now = route_map(routes_json)
    if now is None:
        out.append("routes.json: unreadable")
    else:
        out += [f"routes.json: {rid}" for rid, r in (seal.get("routes") or {}).items() if rid in now and canon(now[rid]) != canon(r)]
    return out


def find_root(path: Path, project=None) -> Path | None:
    root = getattr(project, "root", None)
    if root:
        return Path(root).resolve()
    return next((p for p in Path(path).resolve().parents if (p / ".arkit").is_dir()), None)


def find_seal(path: Path, project=None) -> dict | None:
    """the newest orchestrator seal of this race among the project's step directories, or None"""
    path, root = Path(path).resolve(), find_root(path, project)
    plans = root / ".arkit" / "plans" if root else None
    if not plans or not plans.is_dir():
        return None
    best = None
    for f in plans.glob(f"*/steps/*/{SEAL}"):
        s = _load(f)
        if isinstance(s, dict) and isinstance(s.get("race"), str) and (root / s["race"]).resolve() == path:
            if best is None or f.stat().st_mtime > best[0]:
                best = (f.stat().st_mtime, {**s, "_root": str(root)})
    return best[1] if best else None


def contract_changes(path: Path, project=None) -> list[str]:
    """Fields of the problem package's contract.json and route entries of routes.json changed since the race started
    (empty when nothing changed or when the race has no seal). For any consumer that reads the contract again."""
    seal = find_seal(path, project)
    if not seal or not isinstance(seal.get("problem"), str):
        return []
    pkg = (Path(seal["_root"]) / seal["problem"]).resolve()
    if not (pkg / "contract.json").is_file():
        return []
    return lock_drift(seal, _load(pkg / "contract.json"), _load(pkg / "routes.json"))


# ---------------------------------------------------------------- the check
def _scores(d: Path, S: dict) -> list[str]:
    bad, sd = [], d / "scores"
    files = {f.name: f for f in sd.glob("score_t*_*.json")} if sd.is_dir() else {}
    routes = S.get("routes") if isinstance(S.get("routes"), dict) else {}
    base = S.get("_baseline")
    best = S.get("_scores") if isinstance(S.get("_scores"), dict) else {}

    def orch(name, rid, tier):
        j = _load(files[name])
        m = j.get("_orch") if isinstance(j, dict) else None
        if not isinstance(m, dict) or m.get("by") != "orchestrator" or str(m.get("rid")) != rid or str(m.get("tier")) != tier:
            bad.append(f"scores/{name} 不是编排器给这条路线、这一层写的评分文件（缺 _orch 标记或标记不符）")
            return None, None
        return j, m

    if not isinstance(base, dict) or not base:
        bad.append("state.json 里没有基线分数（_baseline）：竞赛没有走到评基线这一步")
        base = {}
    for k, want in base.items():
        name = f"score_t{k}_baseline.json"
        if name not in files:
            bad.append(f"scores/ 缺第 {k} 层的基线评分文件 {name}（由编排器写）")
            continue
        j, m = orch(name, "baseline", str(k))
        if j is None:
            continue
        if m.get("source") == "contract":       # copied from the contract, never re-scored: there is no hash_ok to ask for
            v = (j.get("primary") or {}).get("value") if isinstance(j.get("primary"), dict) else None
            v = v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        else:
            v, why = accepted(j)
            if v is None and want is not None:
                bad.append(f"scores/{name} 不是有效的复评结果（{why}）")
                continue
        if v != want:
            bad.append(f"scores/{name} 的基线分数（{v}）与 state.json 记的（{want}）不一致")
    n_route = 0
    for name in sorted(files):
        tier, rid = SCORE_RE.match(name).groups()
        if rid == "baseline":
            if tier not in {str(k) for k in base}:
                bad.append(f"scores/{name}：state.json 里没有这一层的基线，这个文件不是本场竞赛写的")
            continue
        ent = (best.get(rid) or {}).get(tier) if isinstance(best.get(rid), dict) else None
        if rid not in routes or not isinstance(ent, dict):
            bad.append(f"scores/{name}：state.json 里没有路线 {rid} 在第 {tier} 层的复评记录，这个文件不是编排器写的")
            continue
        j, m = orch(name, rid, tier)
        if j is None:
            continue
        v, why = accepted(j)
        if v is None:
            bad.append(f"scores/{name} 不是有效的复评结果（{why}）")
        elif v != ent.get("value"):
            bad.append(f"scores/{name} 的分数与 state.json 记的不一致")
        elif ent.get("solution_sha256") != m.get("solution_sha256") or \
                tree_digest(sd / "solutions" / f"t{tier}_{rid}") != ent.get("solution_sha256"):
            bad.append(f"scores/solutions/t{tier}_{rid} 不是这个分数对应的那份解（快照缺失或被改过）")
        else:
            n_route += 1
    for rid, per in best.items():
        for tier in (per if isinstance(per, dict) else {}):
            if f"score_t{tier}_{rid}.json" not in files:
                bad.append(f"scores/ 缺编排器的评分文件 score_t{tier}_{rid}.json")
    if not n_route and all(SCORE_RE.match(n).group(2) == "baseline" for n in files):
        bad.append("没有任何路线得到编排器复评认可的分数：这场竞赛没有可用的结果")
    return bad


def _sealed(d: Path, seal: dict) -> list[str]:
    bad, sd, want = [], d / "scores", seal.get("scores") if isinstance(seal.get("scores"), dict) else {}
    have = {f.name for f in sd.iterdir() if f.is_file() and SEALED_RE.match(f.name)} if sd.is_dir() else set()
    for name in sorted(have - set(want)):
        bad.append(f"scores/{name} 不在编排器的封存清单里：不是编排器写的")
    for name, sha in sorted(want.items()):
        if name not in have:
            bad.append(f"scores/{name} 被删掉了（编排器封存清单里有它）")
        elif file_sha(sd / name) != sha:
            bad.append(f"scores/{name} 在编排器写出之后被改过")
    return bad


def check(path: Path, project=None) -> list[str]:
    d = Path(path)
    S = _load(d / "state.json")
    if not isinstance(S, dict) or not isinstance(S.get("routes"), dict) or not S["routes"]:
        return [f"{d.name}/state.json 不存在、读不出来或没有路线"]
    bad = []
    left = [rid for rid, r in S["routes"].items() if r.get("st") != "done"]
    if left:
        bad.append("这些路线还没有结束：" + "、".join(left) + "（竞赛未跑完，或处于暂停）")
    for rid in S["routes"]:
        rd = d / "routes" / rid
        miss = [n for n in NEED if not (rd / n).is_file()] + ([] if (rd / "best").is_dir() else ["best/"])
        if miss:
            bad.append(f"routes/{rid} 缺 " + "、".join(miss))
    bad += _scores(d, S)
    seal = find_seal(d, project)
    if seal:
        bad += _sealed(d, seal)
        drift = contract_changes(d, project)
        if drift:
            bad.append("题目包的合同或路线卡在竞赛开始之后被改过（" + "、".join(drift[:8]) + "）：结果的口径已经和开赛时不同")
    return bad
