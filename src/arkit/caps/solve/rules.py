"""Stop rules of the race: per route (declared done, round cap, stall above the noise level) and per problem
(effective-token budget, good_enough). Pure functions on the state dict; the caller holds the lock."""
from __future__ import annotations

DEFAULT_BUDGET = {"rounds_max": 6, "new_route_bonus_rounds": 2, "round_minutes": 35, "tokens_per_round": 400000,
                  "tokens_per_problem": 8000000, "checkpoint_every": 2, "stall_rounds": 2, "max_parallel": 4}


def budget(contract: dict, params: dict | None = None) -> dict:
    """contract.budget over the defaults; a non-zero plan parameter overrides the contract"""
    b = {**DEFAULT_BUDGET, **(contract.get("budget") or {})}
    p = params or {}
    for key, name in (("rounds_max", "rounds_max"), ("max_parallel", "max_parallel"),
                      ("tokens_per_problem", "tokens_max"), ("round_minutes", "round_minutes")):
        if p.get(name):
            b[key] = p[name]
    return b


def eff(u: dict) -> float:
    """effective tokens: cache reads are cheap"""
    g = lambda k: u.get(k) or 0
    return g("input") + g("cache_create") + 0.1 * g("cache_read") + g("output")


def improved(new, old, noise, better) -> bool:
    """True if `new` beats `old` by more than the evaluator noise"""
    if new is None or old is None:
        return new is not None and old is None
    return (new - old > noise) if better == "higher" else (old - new > noise)


def total_tokens(S: dict) -> float:
    return sum(x.get("tokens_eff", 0) for r in S["routes"].values() for x in r.get("hist", [])) + S.get("_review_eff", 0)


def max_rounds(contract: dict, route: dict, params: dict | None = None) -> int:
    b = budget(contract, params)
    return b["rounds_max"] + (b["new_route_bonus_rounds"] if route.get("kind") in ("cross", "new") else 0)


def stop_idle(S: dict, why: str) -> list[str]:
    hit = []
    for rid, r in S["routes"].items():
        if r["st"] in ("idle", "review"):
            r.update(st="done", why=why)
            hit.append(rid)
    return hit


def decide(contract: dict, route: dict, S: dict, params: dict | None = None) -> list[str]:
    """natural stop / cap / stall / checkpoint / problem budget for the route that just finished a round.
    Mutates S; returns log lines."""
    rs = S["routes"][route["rid"]]
    h, n, b, obj, logs = rs["hist"], rs["round"], budget(contract, params), contract["objective"], []
    noise, better = obj.get("noise", 0), obj.get("better", "lower")
    k = max(1, int(b["stall_rounds"]))
    if h[-1].get("status") == "done" and not h[-1]["err"]:
        rs.update(st="done", why="智能体宣布完成")
    elif n >= rs["max_rounds"]:
        rs.update(st="done", why="轮数上限")
    elif len(h) >= max(3, k + 1):
        ref, ax = h[-k - 1], obj.get("second_axis") or {}
        mg = ax.get("min_gain") or 0.01
        # a bound that no script can verify is a claim, not progress: the contract may switch it off
        use_bound = bool(ax) and ax.get("counts_as_progress", True)
        same = lambda x: str(x.get("tier")) == str(ref.get("tier"))   # only same-tier scores are comparable
        prog = any((same(x) and improved(x.get("score"), ref.get("score"), noise, better)) or not same(x)
                   or (use_bound and improved(x.get("bound_gain"), ref.get("bound_gain"), mg / 2, "higher")) for x in h[-k:])
        if not prog and str(h[-1].get("pending", "0")) in ("0", "", "None") \
                and not any((x.get("levels") or []) != (ref.get("levels") or []) for x in h[-k:]):
            rs.update(st="done", why=f"连续 {k} 轮无超过噪声的改进、无待验证假设、结构等级不变")
    if rs["st"] == "done":
        return [f"STOP {route['rid']} {rs['why']}"]
    if n % max(1, int(b["checkpoint_every"])) == 0 and route.get("guidance") == "strong":
        rs["st"] = "review"
    tot = total_tokens(S)
    if tot > b["tokens_per_problem"]:
        stop_idle(S, "整题 token 上限")
        logs.append(f"STOP ALL tokens_per_problem {tot:.0f} > {b['tokens_per_problem']}")
    return logs


def good_enough(contract: dict, S: dict, value, base, params: dict | None = None) -> list[str]:
    """Problem-level stop: once the best binding tier-0 score beats the tier-0 baseline by >= rel_improvement and no
    route has raised that global best by more than the noise during the last plateau_route_rounds finished
    route-rounds, every route stops. `value`: this round's binding tier-0 score or None."""
    ge = budget(contract, params).get("good_enough")
    if not ge:
        return []
    obj = contract["objective"]
    noise, better = obj.get("noise", 0), obj.get("better", "lower")
    g = S.setdefault("_ge", {"best": None, "since": 0})
    if value is not None and improved(value, g["best"], noise, better):
        g.update(best=value, since=0)
    else:
        g["since"] += 1
    if base in (None, 0) or g["best"] is None:
        return []
    rel = (base - g["best"]) / abs(base) if better == "lower" else (g["best"] - base) / abs(base)
    g["rel"] = round(rel, 4)
    if rel >= ge.get("rel_improvement", 1e9) and g["since"] >= ge.get("plateau_route_rounds", 0):
        stop_idle(S, f"整题够好：tier0 相对基线改进 {rel:.1%}，最近 {g['since']} 个路线轮无新高")
        return [f"STOP ALL good_enough {g}"]
    return []
