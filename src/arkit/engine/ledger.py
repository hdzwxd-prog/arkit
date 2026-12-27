"""Usage ledger: one line per agent call in <project>/.arkit/usage.jsonl."""
from __future__ import annotations

from pathlib import Path

from .. import util

FIELDS = ("t", "plan", "step", "cap", "role", "key", "cli", "model", "status", "seconds",
          "input", "cache_create", "cache_read", "output", "cost_usd")


def ledger_path(project) -> Path:
    return project.state / "usage.jsonl"


def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def record(project, *, plan: str, step: str, cap: str, role: str, key: str, result: dict, cli: str = "") -> dict:
    """Append one agent call. `result` is the adapter's AgentResult."""
    u = result.get("usage") or {}
    cost = u.get("cost_usd")
    row = {"t": util.now(), "plan": plan, "step": step, "cap": cap, "role": role, "key": key,
           "cli": result.get("cli") or cli, "model": result.get("model") or "",
           "status": result.get("status") or "error", "seconds": round(float(result.get("seconds") or 0), 1),
           **{k: _int(u.get(k)) for k in util.USAGE_KEYS},
           "cost_usd": float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None}
    util.jappend(ledger_path(project), row)
    return row


def rows(project, plan: str | None = None) -> list[dict]:
    return [r for r in util.jlines(ledger_path(project)) if plan is None or r.get("plan") == plan]


def empty() -> dict:
    return {"calls": 0, "input": 0, "cache_create": 0, "cache_read": 0, "output": 0, "effective": 0,
            "cost_usd": None, "seconds": 0.0}


def add(total: dict, row: dict) -> dict:
    """Add one ledger row (or an AgentResult usage dict) into a totals dict, in place."""
    total["calls"] += 1
    for k in util.USAGE_KEYS:
        total[k] += _int(row.get(k))
    total["effective"] = int(round(util.eff_tokens(total)))
    total["seconds"] = round(total.get("seconds", 0.0) + float(row.get("seconds") or 0), 1)
    c = row.get("cost_usd")
    if isinstance(c, (int, float)) and not isinstance(c, bool):
        total["cost_usd"] = round((total["cost_usd"] or 0.0) + c, 6)
    return total


def total(project, plan: str | None = None) -> dict:
    t = empty()
    for r in rows(project, plan):
        add(t, r)
    return t


def table(project, plan: str | None = None, by=("plan", "step", "role")) -> list[dict]:
    """Totals grouped by the given ledger fields, in order of first appearance (for `arkit usage`)."""
    groups: dict[tuple, dict] = {}
    for r in rows(project, plan):
        k = tuple(r.get(f, "") for f in by)
        add(groups.setdefault(k, {**dict(zip(by, k)), **empty()}), r)
    return list(groups.values())
