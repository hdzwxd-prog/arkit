"""Offline stand-in for the triage, verify, blind, synthesize and critic agents.  It reads the race directory as a
real session would and writes minimal but valid reports, so the whole capability and the artifact check run
without any model.

Conventions of the stand-in: a route claim whose id starts with "X" is left out by the triage (it must then show up
as not_checked); a claim with status "refuted" gets a counterexample; the first other claim of each route is
load-bearing and gets a blind packet.

Test hooks, read from <race>/mock_finalize.json (absent = a well-behaved run):
  {"blind": "gap_found" | "disagrees",     the referee's verdict (default agrees)
   "synth_bad_number": "once" | "always",  the synthesizer changes a score; "once" = it puts it back when told
   "critic": "bad_number" | "upgrade" | "drop_claim" | "break_json",
   "skip_finalize_check": true}            the numeric checker reports the contract's finalize checks as not done
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from arkit.agents.mock import MARK


def _j(p, d=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return d


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def _reply(call: dict, obj: dict) -> str:
    if call.get("reply_path"):
        _w(Path(call["reply_path"]), json.dumps(obj, ensure_ascii=False))
    return json.dumps(obj, ensure_ascii=False)


def _claims(race: Path) -> dict:
    out = {}
    for d in sorted((race / "routes").iterdir()) if (race / "routes").is_dir() else []:
        cl = _j(d / "claims.json", [])
        out[d.name] = [c for c in cl if isinstance(c, dict) and c.get("id")] if isinstance(cl, list) else []
    return out


def _triage(call: dict, race: Path) -> str:
    ids = [f"{rid}/{c['id']}" for rid, cl in _claims(race).items() for c in cl if not str(c["id"]).startswith("X")]
    clusters = [{"key": "theory", "file": "check_theory.md",
                 "prompt": "Check these claims: " + ", ".join(ids) + ". Proof text: routes/<route>/work/. "
                           "Counterexample search: random feasible points with the evaluator's own model."}] if ids else []
    return _reply(call, {"problem_brief": "Offline example: one design metric, lower is better; scores in scores/.", "clusters": clusters})


def _verify(call: dict, fin: Path, race: Path, hooks: dict) -> str:
    key = str(call["key"]).split(".", 1)[1]
    if key == "numeric":
        rows = [{"route": rid, "id": "BEST", "short": f"best solution of {rid} re-scored", "counterexample": "n/a",
                 "bound_vs_experiment": "n/a", "proof_read": "n/a", "verdict": "confirmed", "level_final": "numeric",
                 "note": "re-scored from a fresh copy", "blind_packet": ""} for rid in _claims(race)]
        m = re.search(r"contract (\S+)/contract\.json", str(call.get("task") or ""))
        c = _j(Path(m.group(1)) / "contract.json", {}) if m else {}
        asked = (c.get("objective") or {}).get("finalize_check") or []
        checks = [{"item": str(x), "status": "not_done" if hooks.get("skip_finalize_check") else "done",
                   "note": "offline mock"} for x in asked]
        _w(fin / "check_numeric.md", "# 数值核对（离线示例）\n\n各路线的最好解已重评，与评分文件一致。\n")
        _w(fin / "check_numeric_data" / "per_instance.json", json.dumps({"note": "offline mock", "routes": sorted(_claims(race))}))
        return _reply(call, {"report_path": "check_numeric.md", "claims": rows, "finalize_checks": checks, "headline": "numbers reproduce"})
    rows = []
    for rid, cl in _claims(race).items():
        first = True
        for c in cl:
            if str(c["id"]).startswith("X"):
                continue
            refuted = str(c.get("status")) == "refuted"
            packet = ""
            if first and not refuted:
                packet = (f"Claim {rid}/{c['id']}: {c.get('statement')}\nAssumptions: {c.get('assumptions') or 'as stated'}.\n"
                          "Proof. " + "The residual is a convex quadratic in the parameters, so the stationary point is its minimum. " * 3
                          + f"\nMOCK-BLIND:{hooks.get('blind') or 'agrees'}")
                first = False
            rows.append({"route": rid, "id": str(c["id"]), "short": str(c.get("statement"))[:80],
                         "counterexample": "fail" if refuted else "pass", "bound_vs_experiment": "n/a",
                         "proof_read": "wrong" if refuted else "sound", "verdict": "refuted" if refuted else "confirmed",
                         "level_final": str(c.get("level") or ""), "note": "offline mock", "blind_packet": packet})
    _w(fin / f"check_{key}.md", "# 核查报告（离线示例）\n\n" + "\n".join(f"- {r['route']}/{r['id']}: {r['verdict']}" for r in rows) + "\n")
    return _reply(call, {"report_path": f"check_{key}.md", "claims": rows, "headline": f"{len(rows)} claims read"})


def _blind(call: dict) -> str:
    m = re.search(r"MOCK-BLIND:(\w+)", str(call.get("task") or ""))
    v = m.group(1) if m and m.group(1) in ("agrees", "gap_found", "disagrees") else "agrees"
    return _reply(call, {"verdict": v, "key_point": "re-derived the stationary point" if v == "agrees" else "the convexity step is not justified"})


def _synth(call: dict, fin: Path, hooks: dict) -> str:
    s = _j(fin / "summary.json")
    fix = str(call["key"]).endswith(".fix")
    if fix and hooks.get("synth_bad_number") != "always":
        good = _j(fin / ".arkit" / "mock_backup.json")
        for k in ("routes", "best", "baseline"):
            s[k] = good[k]
    elif not fix:
        s["title"] = "最小二乘直线把残差降到基线的一半以下"
        for c in s["claims"]:
            c["kind"] = "design" if c["id"] == "BEST" else "structural"
            c["note"] = (c.get("note") or "") + "（综合者已读报告）"
        s["open_issues"].append("示例题：算例很少，结论不代表一般情形")
        if hooks.get("synth_bad_number"):
            _w(fin / ".arkit" / "mock_backup.json", json.dumps(s, ensure_ascii=False))
            s["best"]["value"] = s["best"]["value"] * 0.5            # a nicer number than the evaluator gave
            s["routes"][0]["value"] = s["routes"][0]["value"] * 0.5
        _w(fin / "handoff.md", f"# 交接说明（离线示例）\n\n> {MARK}：模拟运行，内容是合成的，不是研究结果。\n\n## 问题\n给几组点各拟合一条直线。\n\n## 主要结果\n"
                               f"最优路线 {s['best']['rid']}，主指标 {s['best']['value']}。\n\n## 不要声称\n见文末程序清单。\n")
    _w(fin / "summary.json", json.dumps(s, ensure_ascii=False, indent=1))
    return _reply(call, {"summary": "1 写了标题\n2 补了结论说明\n3 写了 handoff.md\n4 数字未改\n5 完"})


def _critic(call: dict, fin: Path, hooks: dict) -> str:
    s, how = _j(fin / "summary.json"), hooks.get("critic")
    if how == "bad_number":
        s["baseline"]["per_tier"]["0"] = s["baseline"]["per_tier"]["0"] * 2
        s["title"] = s["title"] + "（审校）"
    elif how == "upgrade":
        for c in s["claims"]:
            c["verdict"] = "confirmed"
    elif how == "drop_claim":
        s["claims"] = s["claims"][:1]
    if how == "break_json":
        _w(fin / "summary.json", "{ this is not JSON")
    else:
        _w(fin / "summary.json", json.dumps(s, ensure_ascii=False, indent=1))
    h = fin / "handoff.md"
    _w(h, h.read_text(encoding="utf-8") + "\n## 审校记录\n\n- 抽查了数字，未发现不一致。\n")
    return _reply(call, {"fixes": ["核对了 handoff.md 的数字"], "residual": []})


def respond(call: dict) -> str:
    key, wd = str(call.get("key") or ""), Path(call["workdir"])
    if key.startswith("blind."):
        return _blind(call)
    fin, race = wd, wd.parent
    hooks = _j(race / "mock_finalize.json", {}) or {}
    if key == "triage":
        return _triage(call, race)
    if key.startswith("verify."):
        return _verify(call, fin, race, hooks)
    if key.startswith("synth"):
        return _synth(call, fin, hooks)
    if key.startswith("critic"):
        return _critic(call, fin, hooks)
    raise ValueError(f"finalize mock: unknown call key {key!r}")
