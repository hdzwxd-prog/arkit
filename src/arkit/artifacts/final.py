"""Artifact kind `final`: runs/<pid>/final/ as left by the capability `finalize`.

summary.json has ONE schema (SPEC section 8).  Its numbers are not an agent's to write: every one of them is
recomputable from the orchestrator's score files in final/scores/, and this module holds the rules for that
(which tier a route is reported on, which route is best, how the improvement is signed) so that the capability
that writes the summary and the checker that accepts it cannot drift apart.  Standard library only.

final/scores/ holds two sorts of score file, both carrying the orchestrator mark: a verbatim copy of the race's
file (runs/<pid>/scores/, compared here whenever that directory is next door), or the finalizer's own re-score
(`_orch.rescored_by == "finalize"`) where the race's file could not be reproduced.  The second sort cannot be
re-verified without running the evaluator, so a final that contains one is never accepted with verdict pass.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

DESC_ZH = ("定稿目录 runs/<pid>/final/：summary.json（固定格式，数字全部来自编排器的评分文件）、handoff.md、"
           "scores/score_t<层>_<路线>.json 与 score_t<层>_baseline.json；可带 verify_results.json（核查与盲审结论）。"
           "检查：格式、每个数字与评分文件一致、评分文件带编排器标记且与竞赛目录 scores/ 里的同名文件一致"
           "（定稿时程序重评改写过的文件只能配 partial 或 fail）、最优路线与改进幅度算得对、"
           "结论的判定没有超过核查结果允许的上限。")

SUMMARY_KEYS = ("pid", "title", "paradigm", "primary", "baseline", "routes", "best", "claims", "verdict", "open_issues")
ROUTE_KEYS = ("rid", "engine", "tier", "value", "rounds", "stop")
BEST_KEYS = ("rid", "tier", "value", "improvement_rel")
CLAIM_KEYS = ("id", "statement", "level", "status", "verdict")
# claim verdicts, weakest first; a verdict may be lowered by a later reader, never raised above its ceiling
CLAIM_VERDICTS = ("refuted", "gap", "not_checked", "plausible", "reproduced", "confirmed")
RANK = {v: i for i, v in enumerate(CLAIM_VERDICTS)}
VERDICTS = ("pass", "partial", "fail")
SCORE_RE = re.compile(r"^score_t(-?\d+)_(.+)\.json$")
RESCORED_BY = "finalize"      # _orch.rescored_by of a score file the finalizer wrote from its own re-score


def _j(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def is_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def same(a, b) -> bool:
    """Equality for summary fields: numbers up to float printing, everything else exactly."""
    if is_num(a) and is_num(b):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return type(a) is type(b) and a == b if not (a is None or b is None) else a is b


# ---------------------------------------------------------------- numbers from the score files

def score_files(scores_dir: Path) -> list[dict]:
    """One row per score_t<tier>_<rid>.json: {"name", "tier", "rid", "value" (float|None), "marked" (written by the
    orchestrator), "rescored" (written by the finalizer from its own re-score), "readable"}."""
    out = []
    d = Path(scores_dir)
    for f in sorted(d.glob("score_t*_*.json")) if d.is_dir() else []:
        m = SCORE_RE.match(f.name)
        if not m or not f.is_file():
            continue
        s = _j(f)
        ok = isinstance(s, dict)
        v = (s.get("primary") or {}).get("value") if ok and isinstance(s.get("primary"), dict) else None
        orch = s.get("_orch") if ok and isinstance(s.get("_orch"), dict) else {}
        out.append({"name": f.name, "tier": int(m.group(1)), "rid": m.group(2), "value": float(v) if is_num(v) else None,
                    "marked": orch.get("by") == "orchestrator", "rescored": orch.get("rescored_by") == RESCORED_BY,
                    "readable": ok})
    return out


def read_scores(scores_dir: Path) -> dict:
    """{"baseline": {tier: value|None}, "routes": {rid: {tier: value|None}}, "foreign": [file names not written by
    the orchestrator]} from score_t<tier>_<rid>.json files."""
    out = {"baseline": {}, "routes": {}, "foreign": []}
    for x in score_files(scores_dir):
        if not x["readable"]:
            continue
        if not x["marked"]:
            out["foreign"].append(x["name"])
        if x["rid"] == "baseline":
            out["baseline"][x["tier"]] = x["value"]
        else:
            out["routes"].setdefault(x["rid"], {})[x["tier"]] = x["value"]
    return out


def route_score(tiers: dict) -> tuple:
    """(tier, value) a route is reported with: its score on the lowest tier it has an accepted score on (tier 0 is
    the original problem; results on different tiers are not comparable, so the hardest one reached counts)."""
    ok = sorted(k for k, v in tiers.items() if v is not None)
    return (ok[0], tiers[ok[0]]) if ok else (None, None)


def improvement(value, base, better: str):
    """Signed relative improvement over the baseline, positive = better; None when it cannot be formed."""
    if not is_num(value) or not is_num(base) or base == 0:
        return None
    return (base - value) / abs(base) if better == "lower" else (value - base) / abs(base)


def pick_best(routes: list[dict], baseline: dict, better: str) -> dict:
    """Best route: among the routes scored on the lowest tier anyone reached, the best value (first in order on a
    tie).  baseline: {"<tier>": value}."""
    have = [r for r in routes if is_num(r.get("value")) and r.get("tier") is not None]
    if not have:
        return {"rid": None, "tier": None, "value": None, "improvement_rel": None}
    t = min(r["tier"] for r in have)
    cand = [r for r in have if r["tier"] == t]
    b = cand[0]
    for r in cand[1:]:
        if (r["value"] < b["value"]) if better == "lower" else (r["value"] > b["value"]):
            b = r
    return {"rid": b["rid"], "tier": t, "value": b["value"], "improvement_rel": improvement(b["value"], baseline.get(str(t)), better)}


def numbers(scores: dict, order: list[str], better: str) -> dict:
    """{"baseline": {"per_tier"}, "routes": [{rid, tier, value}], "best"} from read_scores() output; `order` lists
    the route ids in the order of the summary (routes without any score file are kept, with value None)."""
    per = {str(k): v for k, v in sorted(scores["baseline"].items()) if v is not None}
    rows = []
    for rid in order:
        t, v = route_score(scores["routes"].get(rid) or {})
        rows.append({"rid": rid, "tier": t, "value": v})
    return {"baseline": {"per_tier": per}, "routes": rows, "best": pick_best(rows, per, better)}


def expected(pid: str, contract: dict, state: dict, routes_json: dict | None, scores: dict) -> dict:
    """Every field of summary.json that the capability fills and an agent may not change."""
    obj = contract.get("objective") or {}
    better = obj.get("better") if obj.get("better") in ("lower", "higher") else "lower"
    cards = {r.get("rid"): r for r in (routes_json or {}).get("routes") or [] if isinstance(r, dict)}
    sroutes = state.get("routes") or {}
    if isinstance(sroutes, list):
        sroutes = {r.get("rid"): r for r in sroutes if isinstance(r, dict)}
    order = list(sroutes)       # a score file of an id the race does not know is not a route (see finalize)
    num = numbers(scores, order, better)
    rows = []
    for x in num["routes"]:
        rs = sroutes.get(x["rid"]) or {}
        hist = rs.get("hist") if isinstance(rs.get("hist"), list) else []
        rounds = rs.get("round", rs.get("rounds", len(hist)))
        eng = rs.get("engine") or (cards.get(x["rid"]) or {}).get("engine") or "default"
        stop = rs.get("why") or rs.get("stop") or rs.get("stop_reason")
        rows.append({"rid": x["rid"], "engine": str(eng), "tier": x["tier"], "value": x["value"],
                     "rounds": int(rounds) if isinstance(rounds, int) and not isinstance(rounds, bool) else len(hist),
                     "stop": str(stop) if stop else None})
    return {"pid": pid, "paradigm": str(contract.get("paradigm") or ""),
            "primary": {"name": str(obj.get("name") or obj.get("metric") or ""), "better": better, "unit": str(obj.get("unit") or "")},
            "baseline": num["baseline"], "routes": rows, "best": num["best"]}


def diff_numbers(summary: dict, exp: dict) -> list[str]:
    """Where summary.json departs from the capability's numbers (English: the text goes back to an agent)."""
    out = []
    for k in ("pid", "paradigm"):
        if not same(summary.get(k), exp[k]):
            out.append(f"{k}: must be {exp[k]!r}, found {summary.get(k)!r}")
    for part, keys in (("primary", ("name", "better", "unit")), ("best", BEST_KEYS)):
        got = summary.get(part) if isinstance(summary.get(part), dict) else {}
        if set(got) != set(keys):
            out.append(f"{part}: must have exactly the keys {', '.join(keys)}")
        for k in keys:
            if not same(got.get(k), exp[part][k]):
                out.append(f"{part}.{k}: must be {exp[part][k]!r}, found {got.get(k)!r}")
    got = (summary.get("baseline") or {}).get("per_tier") if isinstance(summary.get("baseline"), dict) else None
    want = exp["baseline"]["per_tier"]
    if not isinstance(got, dict) or set(got) != set(want) or set(summary["baseline"]) != {"per_tier"}:
        out.append(f"baseline: must be {{\"per_tier\": {json.dumps(want)}}}")
    else:
        out += [f"baseline.per_tier[{k}]: must be {want[k]!r}, found {got[k]!r}" for k in want if not same(got[k], want[k])]
    rows = summary.get("routes")
    if not isinstance(rows, list) or [r.get("rid") if isinstance(r, dict) else None for r in rows] != [r["rid"] for r in exp["routes"]]:
        out.append("routes: must list exactly the routes " + ", ".join(r["rid"] for r in exp["routes"]) + " in this order")
    else:
        for r, w in zip(rows, exp["routes"]):
            if set(r) != set(ROUTE_KEYS):
                out.append(f"routes[{w['rid']}]: must have exactly the keys {', '.join(ROUTE_KEYS)}")
            out += [f"routes[{w['rid']}].{k}: must be {w[k]!r}, found {r.get(k)!r}" for k in ROUTE_KEYS if not same(r.get(k), w[k])]
    return out


# ---------------------------------------------------------------- claim verdicts

def ceiling(row: dict | None) -> str:
    """The strongest verdict the recorded checks allow for one claim.  `row` is the claim's entry in
    verify_results.json (None = nobody examined it)."""
    if not isinstance(row, dict):
        return "not_checked"
    g = lambda k: str(row.get(k) or "not_run")  # noqa: E731
    blind = str((row.get("blind") or {}).get("verdict") or "not_run") if isinstance(row.get("blind"), dict) else "not_run"
    if g("counterexample") == "fail" or g("bound_vs_experiment") == "fail":
        return "refuted"
    if str(row.get("id")) == "BEST" or g("proof_read") == "n/a":
        return "reproduced"                      # a re-score proves a number, not a theorem
    cap = "confirmed"
    low = lambda a, b: a if RANK[a] <= RANK[b] else b  # noqa: E731
    if blind != "agrees" or "not_run" in (g("counterexample"), g("bound_vs_experiment"), g("proof_read")):
        cap = low(cap, "plausible")              # a proof nobody re-derived blind is at most plausible
    if g("proof_read") in ("gap", "wrong") or blind == "disagrees":
        cap = low(cap, "gap")
    return cap


def capped(verdict, row: dict | None) -> str:
    """`verdict` lowered to what the checks allow (an unknown verdict becomes the ceiling itself)."""
    cap = ceiling(row)
    if cap == "refuted":
        return "refuted"
    v = str(verdict or "").lower()
    if v == "confirmed" and cap == "reproduced":
        return "reproduced"
    return v if v in RANK and RANK[v] <= RANK[cap] else cap


def verify_rows(results) -> dict:
    """{(route, id): row} from the content of verify_results.json."""
    out = {}
    for cl in results if isinstance(results, list) else []:
        for c in (cl.get("claims") or []) if isinstance(cl, dict) else []:
            if isinstance(c, dict) and c.get("id") is not None:
                out[(str(c.get("route") or ""), str(c["id"]))] = c
    return out


# ---------------------------------------------------------------- the check

def check_summary(s) -> list[str]:
    """Shape of summary.json (no file access)."""
    if not isinstance(s, dict):
        return ["summary.json 不是 JSON 对象"]
    out = [f"summary.json 缺字段 {k}" for k in SUMMARY_KEYS if k not in s]
    out += [f"summary.json 有格式之外的字段 {k}（只允许 {', '.join(SUMMARY_KEYS)}）" for k in s if k not in SUMMARY_KEYS]
    if out:
        return out
    if not str(s["pid"] or "").strip() or not isinstance(s["title"], str) or not s["title"].strip():
        out.append("summary.json 的 pid、title 必须是非空字符串")
    p = s["primary"]
    if not isinstance(p, dict) or p.get("better") not in ("lower", "higher") or not str(p.get("name") or "").strip() or "unit" not in p:
        out.append('summary.primary 必须有 name、better（"lower" 或 "higher"）、unit')
    if not isinstance(s["baseline"], dict) or not isinstance(s["baseline"].get("per_tier"), dict):
        out.append('summary.baseline 必须形如 {"per_tier": {"0": 值}}')
    if not isinstance(s["routes"], list) or not s["routes"]:
        out.append("summary.routes 必须是非空列表")
    else:
        for r in s["routes"]:
            if not isinstance(r, dict) or any(k not in r for k in ROUTE_KEYS):
                out.append(f"summary.routes 的每一项必须有 {', '.join(ROUTE_KEYS)}")
                break
            if not isinstance(r["rounds"], int) or isinstance(r["rounds"], bool) or r["rounds"] < 0:
                out.append(f"summary.routes[{r.get('rid')}].rounds 必须是非负整数")
    if not isinstance(s["best"], dict) or any(k not in s["best"] for k in BEST_KEYS):
        out.append(f"summary.best 必须有 {', '.join(BEST_KEYS)}")
    if not isinstance(s["claims"], list):
        out.append("summary.claims 必须是列表")
    else:
        for i, c in enumerate(s["claims"]):
            if not isinstance(c, dict) or any(k not in c for k in CLAIM_KEYS):
                out.append(f"summary.claims 第 {i + 1} 项必须有 {', '.join(CLAIM_KEYS)}")
            elif c["verdict"] not in CLAIM_VERDICTS:
                out.append(f"summary.claims 第 {i + 1} 项的 verdict 必须是 {' | '.join(CLAIM_VERDICTS)}")
            elif not str(c["statement"] or "").strip():
                out.append(f"summary.claims 第 {i + 1} 项的 statement 为空")
    if s["verdict"] not in VERDICTS:
        out.append(f"summary.verdict 必须是 {' | '.join(VERDICTS)}")
    if not isinstance(s["open_issues"], list) or any(not isinstance(x, str) for x in s["open_issues"]):
        out.append("summary.open_issues 必须是字符串列表")
    return out


def check_score_files(fin: Path, verdict) -> list[str]:
    """Where final/scores/ departs from the orchestrator's own files: every file carries the orchestrator mark, and is
    either the race's file of the same name (same content) or a re-score by the finalizer, which rules out `pass`."""
    out, race = [], Path(fin).parent / "scores"
    for x in score_files(Path(fin) / "scores"):
        if not x["marked"]:
            out.append(f"scores/{x['name']} 不是编排器写的评分文件（没有 _orch 标记）")
        elif x["rescored"]:
            if verdict == "pass":
                out.append(f"scores/{x['name']} 是定稿时程序重评后改写的（竞赛的评分文件没能复现），summary.verdict 不能是 pass")
        elif race.is_dir():
            theirs = _j(race / x["name"])
            if theirs is None:
                out.append(f"scores/{x['name']} 在竞赛目录的 scores/ 里没有对应的评分文件")
            elif theirs != _j(Path(fin) / "scores" / x["name"]):
                out.append(f"scores/{x['name']} 与竞赛目录 scores/ 里编排器写的同名文件内容不一致")
    return out


def check(path: Path, project=None) -> list[str]:
    fin = Path(path)
    if not fin.is_dir():
        return [f"定稿目录不存在：{fin}"]
    s = _j(fin / "summary.json")
    if s is None:
        return ["summary.json 不存在或不是合法 JSON"]
    out = check_summary(s)
    if not (fin / "handoff.md").is_file() or not (fin / "handoff.md").read_text(encoding="utf-8", errors="replace").strip():
        out.append("handoff.md 不存在或是空的")
    scores = read_scores(fin / "scores")
    if not scores["baseline"]:
        out.append("scores/ 里没有 score_t<层>_baseline.json")
    if not scores["routes"]:
        out.append("scores/ 里没有任何路线的 score_t<层>_<路线>.json")
    if out:
        return out
    # every number again, from the score files alone
    rids = [r["rid"] for r in s["routes"]]
    out += [f"scores/ 里有路线 {rid} 的评分文件，但 summary.routes 没有这条路线" for rid in scores["routes"] if rid not in rids]
    out += check_score_files(fin, s["verdict"])
    num = numbers(scores, rids, s["primary"]["better"])
    got, want = s["baseline"]["per_tier"], num["baseline"]["per_tier"]
    if set(got) != set(want) or any(not same(got[k], want[k]) for k in want):
        out.append(f"summary.baseline.per_tier 与 scores/ 里的基线评分文件不一致（应为 {json.dumps(want)}）")
    for r, w in zip(s["routes"], num["routes"]):
        if not same(r["tier"], w["tier"]) or not same(r["value"], w["value"]):
            out.append(f"summary.routes[{r['rid']}] 的 tier/value（{r['tier']}, {r['value']}）与评分文件不一致（应为 {w['tier']}, {w['value']}）")
    out += [f"summary.best.{k}（{s['best'][k]}）与评分文件算出来的不一致（应为 {num['best'][k]}）"
            for k in BEST_KEYS if not same(s["best"][k], num["best"][k])]
    imp = s["best"].get("improvement_rel")
    if s["verdict"] == "pass" and not (is_num(imp) and imp > 0):
        out.append("summary.verdict 是 pass，但最优路线相对基线没有改进")
    if s["best"].get("rid") is None and s["verdict"] != "fail":
        out.append("没有任何路线拿到有效分数，summary.verdict 只能是 fail")
    # claim verdicts against the recorded checks, when the record is there
    vr = _j(fin / "verify_results.json")
    if vr is not None:
        rows = verify_rows(vr)
        for c in s["claims"]:
            row = rows.get((str(c.get("route") or ""), str(c["id"])))
            cap = ceiling(row)
            if c["verdict"] != capped(c["verdict"], row):
                out.append(f"结论 {c.get('route') or ''}/{c['id']} 的判定 {c['verdict']} 超过了核查记录允许的上限（{cap}）")
    return out
