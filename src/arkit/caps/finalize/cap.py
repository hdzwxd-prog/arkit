"""Capability finalize: a finished race becomes a verified final/ directory.

    prepare (this file: re-score every score file of the race and the baseline with python -I from a fresh copy
             of the trusted package; build final/scores/ and every number from what reproduced)
      -> triage (agent) -> verify clusters + numeric cross-check (agents, parallel) -> blind re-derivation (agents)
      -> skeleton summary.json (this file) -> synthesize (agent; numbers are checked, one repair) -> critic (agent)
      -> settle (this file: numbers, verdict ceilings, "do not claim" list, artifact check)

Division of labour: agents read proofs and write prose; the numbers of summary.json, the record of the blind
verdicts (verify_results.json) and the ceiling of every claim verdict are this file's.  Each step is memoized by
the engine, so run() can be called again after a pause or a crash.

runs/<pid>/scores/ sits next to the route directories and every route session can write there, so a score file
is a claim until this program has reproduced it: a number that a route could have written never reaches the
summary unread.  A check that failed for a reason outside the agent (login, permissions, network) stops the
step instead of being recorded as "not checked".
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from arkit import caps, util
from arkit.artifacts import final as F
from arkit.artifacts import problem as P

try:
    from arkit.engine import StepFailed
except ImportError:  # the engine package may be imported while it is still loading its own modules
    from arkit.engine.errors import StepFailed

HERE = Path(__file__).resolve().parent
LANG = {"zh": "Chinese", "en": "English"}
MARK = "<!-- arkit:finalize: everything below this line is written by the program -->"
# Sentences of the prompts that depend on the field.  A domain pack overrides them in domain/slots.json (same keys).
SLOT_DEFAULTS = {
    "domain_line": "",
    "proof_themes": "e.g. feasibility/convergence results in the new setting; why the old method fails (structural "
                    "explanation); design-performance claims",
    "secondary_examples": "feasible rate, constraint violations, robustness/sensitivity outputs if score.py produces them",
}
# Agent failures that are the checker's own (it tried and did not deliver): the claims count as not checked and the
# run goes on.  Every other status (auth, denied, transient, budget, killed ...) is the environment's: the step
# stops, and a resume calls the checker again.
RECORDABLE = ("error", "incomplete", "timeout", "too_large", "refused")
CHECK3 = ["pass", "fail", "not_run", "n/a"]
VSCHEMA = {"type": "object", "required": ["report_path", "claims", "headline"], "properties": {
    "report_path": {"type": "string"},
    "claims": {"type": "array", "items": {"type": "object", "properties": {
        "route": {"type": "string"}, "id": {"type": "string"}, "short": {"type": "string"},
        "counterexample": {"type": "string", "enum": CHECK3},
        "bound_vs_experiment": {"type": "string", "enum": CHECK3},
        "proof_read": {"type": "string", "enum": ["sound", "gap", "wrong", "not_run", "n/a"]},
        "verdict": {"type": "string", "enum": ["confirmed", "plausible", "gap", "refuted"]},
        "level_final": {"type": "string"}, "note": {"type": "string"},
        "blind_packet": {"type": "string", "description": "for load-bearing theorems only: self-contained statement + "
                         "assumptions + full proof text (pasted, no paths), empty otherwise"}},
        "required": ["route", "id", "short", "counterexample", "bound_vs_experiment", "proof_read", "verdict",
                     "level_final", "note", "blind_packet"]}},
    "finalize_checks": {"type": "array", "description": "numeric cross-check only: one entry per item the contract asks "
                        "to be done at finalize", "items": {"type": "object", "required": ["item", "status"], "properties": {
                            "item": {"type": "string"}, "status": {"type": "string", "enum": ["done", "not_done"]},
                            "note": {"type": "string"}}}},
    "headline": {"type": "string"}}}
TSCHEMA = {"type": "object", "required": ["problem_brief", "clusters"], "properties": {
    "problem_brief": {"type": "string", "description": "<=1500 chars: what is optimized/certified, metric direction, tiers, "
                      "baseline per tier, final binding scores per route, notable infra events"},
    "clusters": {"type": "array", "items": {"type": "object", "required": ["key", "file", "prompt"], "properties": {
        "key": {"type": "string"}, "file": {"type": "string"}, "prompt": {"type": "string"}}}}}}
BSCHEMA = {"type": "object", "required": ["verdict", "key_point"], "properties": {
    "verdict": {"type": "string", "enum": ["agrees", "gap_found", "disagrees"]}, "key_point": {"type": "string"}}}
S_SYNTH = {"type": "object", "required": ["summary"], "properties": {"summary": {"type": "string"}}}
S_CRITIC = {"type": "object", "required": ["fixes", "residual"], "properties": {
    "fixes": {"type": "array", "items": {"type": "string"}}, "residual": {"type": "array", "items": {"type": "string"}}}}


def _clean(s) -> str:
    """Text from files or replies that goes into a prompt: a literal slot marker would stop render()."""
    return str(s).replace("{{", "{ {").replace("}}", "} }")


def _slug(s, n: int = 32) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_")[:n] or "x"


def _pkg(project, inputs: dict) -> Path:
    if inputs.get("problem"):
        return Path(inputs["problem"]).resolve()
    return Path(project.root) / "problems" / Path(inputs["race"]).resolve().name


def check(project, inputs: dict, params: dict) -> list[str]:
    race = Path(inputs.get("race") or "")
    S = util.jload(race / "state.json")
    if not isinstance(S, dict) or not S.get("routes"):
        return [f"竞赛目录 {race.name} 里没有可读的 state.json（或没有路线）"]
    out = []
    rs = S["routes"] if isinstance(S["routes"], dict) else {}
    left = [rid for rid, r in rs.items() if isinstance(r, dict) and r.get("st") not in (None, "done")]
    if left:
        out.append("竞赛还没跑完，这些路线不是 done：" + "、".join(left))
    sc = F.read_scores(race / "scores")
    if not sc["baseline"]:
        out.append("scores/ 里没有 score_t<层>_baseline.json（应由 solve 的编排器写）")
    if not sc["routes"]:
        out.append("scores/ 里没有任何路线的评分文件 score_t<层>_<路线>.json：没有可定稿的结果")
    pkg = _pkg(project, inputs)
    if not isinstance(util.jload(pkg / "contract.json"), dict):
        out.append(f"找不到题目包的合同：{util.rel(pkg, project.root)}/contract.json（用输入 problem 指明题目包）")
    return out


class Finalize:
    def __init__(self, run):
        self.run, self.p = run, run.params
        self.race = Path(run.inputs["race"]).resolve()
        self.fin = Path(run.outputs["final"]).resolve()
        self.pid = self.race.name
        self.pkg = _pkg(run.project, run.inputs)
        self.full = bool(self.p.get("full", True))
        self.py = str(self.p.get("python") or sys.executable)
        self.zh = (getattr(run.project, "language", None) or "zh") != "en"
        self.contract = util.jload(self.pkg / "contract.json") or {}
        self.noise = float((self.contract.get("objective") or {}).get("noise") or 0.0)

    def t(self, zh: str, en: str) -> str:
        return zh if self.zh else en

    def rel(self, p: Path) -> str:
        return util.rel(p, self.race)

    # ---- prompts
    def slots(self) -> dict:
        s, dom = dict(SLOT_DEFAULTS), Path(self.run.project.domain)
        for src in (util.jload(dom / "slots.json"), self.contract.get("prompt_slots")):
            if isinstance(src, dict):
                s.update({k: str(v) for k, v in src.items() if v and isinstance(v, (str, int, float))})
        if not s["domain_line"] and (dom / "domain.md").is_file():
            lines = [x.strip() for x in (dom / "domain.md").read_text(encoding="utf-8", errors="replace").splitlines()]
            s["domain_line"] = next((x for x in lines if x and not x.startswith(("#", "---", "<!--"))), "")[:200]
        return s

    def compute_rule(self) -> str:
        try:
            from arkit import compute
            rule = compute.rule_text(self.run.project).strip()
        except Exception:  # noqa: BLE001  the rule must reach the agent even when the compute module is unavailable
            rule = ("Parallel computing (mandatory): time one or two cases first; anything that would take more than "
                    "2 minutes in series runs in parallel over the free cores; start independent computations together; "
                    "print one line per finished case and wait for the end marker `far: end` instead of sleeping.")
        return rule + " Small python checks (<2 min, <2 GB) may run directly."

    def base(self) -> str:
        pr, s = self.run.project, self.slots()
        levels = Path(pr.domain) / "proof_levels.md"
        return caps.render((HERE / "prompts" / "base.md").read_text(encoding="utf-8"), {
            "PROJECT": _clean(pr.name),
            "DOMAIN_LINE": _clean(f" (field: {s['domain_line'].rstrip('。.')})" if s["domain_line"] else ""),
            "ROUTES_DESC": _clean(
                f"paradigm {self.contract.get('paradigm') or 'not stated'}: agent routes in different research directions; "
                "routes that share a pair label got identical cards and differ only in engine or model tier (fields engine, "
                "tier, pair in routes.json). The race scored ONLY the design metric of the contract (judge re-scored); "
                "proofs/guarantees/bounds were optional bonus claims, verified here once (pass/fail) as structural "
                "conclusions, never ranked"),
            "PID": self.pid, "PKG": self.pkg.as_posix(), "RUN": self.race.as_posix(), "PY": Path(self.py).as_posix(),
            "LEVELS_LINE": (f"Proof-level scale: {levels.as_posix()}." if levels.is_file() else
                            "Proof levels: the project defines no scale; use each claim's own `level` text."),
            "COMPUTE_RULE": _clean(self.compute_rule())}).strip()

    def render(self, name: str, **kv) -> str:
        m = {"BASE": self.base(), "FIN": self.fin.as_posix(), "RUN": self.race.as_posix(), "PY": Path(self.py).as_posix(),
             "LANGUAGE": LANG.get(getattr(self.run.project, "language", None) or "zh", "Chinese"),
             **{k.upper(): _clean(v) for k, v in self.slots().items()}, **{k: _clean(v) for k, v in kv.items()}}
        return caps.render((HERE / "prompts" / f"{name}.md").read_text(encoding="utf-8"), m)

    def common(self, brief: str) -> str:
        # rendered text is inserted as a value, so its braces are never read as slots again
        return caps.render((HERE / "prompts" / "common.md").read_text(encoding="utf-8"), {
            "BASE": self.base(), "BRIEF": _clean(brief), "FIN": self.fin.as_posix(),
            "LANGUAGE": LANG.get(getattr(self.run.project, "language", None) or "zh", "Chinese")})

    # ---- steps owned by the program
    def solution_of(self, rid: str, tier: int) -> Path | None:
        """The solution behind a score file: for the baseline the one in the hash-verified package, for a route the
        copy the orchestrator kept when it scored (else the route's best/solution)."""
        if rid == "baseline":
            # resolved as the package check and the race do; another tier's solution is never scored in its place
            d = P.baseline_solutions(self.pkg, self.contract).get(tier)
            if d is None:
                return None
        else:
            d = self.race / "scores" / "solutions" / f"t{tier}_{rid}"
            d = d if d.is_dir() else self.race / "routes" / rid / "best" / "solution"
        return d if d.is_dir() else None

    def examine(self, x: dict, known: set, do: bool) -> dict:
        """What becomes of one score file of the race: copied (it carries the orchestrator mark and this program
        reproduced it), replaced (by this program's re-score) or dropped."""
        rid, tier, base = x["rid"], x["tier"], x["rid"] == "baseline"
        row = {"name": x["name"], "rid": rid, "tier": tier, "binding": x["value"], "marked": x["marked"], "rescored": None,
               "agree": None, "why": "", "source": None, "action": "dropped", "missing": bool(x.get("missing"))}

        t, nomark = self.t, self.t("没有编排器的标记", "no orchestrator mark")

        def end(action: str, why: str = "") -> dict:
            row.update(action=action, why=why)
            return row

        if not base and rid not in known:
            return end("dropped", t("不是这场竞赛的路线（state.json 里没有）", "not a route of this race (state.json)"))
        if not x["readable"] and not row["missing"]:
            return end("dropped", t("不是 JSON 对象", "not a JSON object"))
        if not do:
            return end("copied", t("没有重评（参数 rescore 关闭）", "not re-scored (parameter rescore is off)")) if x["marked"] else end("dropped", nomark)
        if x["value"] is None and not base and not row["missing"]:      # a route without an accepted score claims nothing
            return end("copied") if x["marked"] else end("dropped", nomark)
        sol = self.solution_of(rid, tier)
        if sol is None:
            if not base:
                return end("dropped", t("找不到它对应的解目录", "no solution directory found"))
            per = ((self.contract.get("baseline") or {}).get("per_tier") or {}).get(str(tier))
            if x["marked"] and (x["value"] is None or (P.is_num(per) and P.same_value(x["value"], per, self.noise))):
                return end("copied", t("题目包里没有这一层的基线解：没有重评，与合同的 baseline.per_tier 一致", "the package has no baseline solution for this tier: not re-scored, equals contract.baseline.per_tier"))
            return end("dropped", t("题目包里没有这一层的基线解，文件里的数又与合同的 baseline.per_tier 不一致", "the package has no baseline solution for this tier and the file does not match contract.baseline.per_tier"))
        res = P.score(self.pkg, sol, tier, timeout_s=int(self.p.get("score_timeout_s") or 1800), python=self.py)
        row.update(rescored=res["value"], seconds=res["seconds"],
                   source=("package:" + util.rel(sol, self.pkg)) if base else self.rel(sol))
        if res["ok"]:
            row["agree"] = x["value"] is not None and P.same_value(res["value"], x["value"], self.noise)
            if row["agree"] and x["marked"]:
                return end("copied")
            row["_data"] = res["data"]
            return end("replaced", t("评分文件不存在", "the score file is missing") if row["missing"] else ("" if x["marked"] else nomark))
        row["agree"] = x["value"] is None
        return end("copied") if row["agree"] and x["marked"] else end("dropped", res["why"] or t("评测器不接受这份解", "the evaluator did not accept the solution"))

    def prepare(self) -> dict:
        """final/scores/ and every number of the summary, from what this program could reproduce."""
        bad = P.check(self.pkg, self.run.project, run_eval=False)
        if bad:
            raise StepFailed(f"题目包 {util.rel(self.pkg, self.run.project.root)} 与冻结时不一致，不能拿它来定稿：" + "；".join(bad[:8]))
        S = util.jload(self.race / "state.json")
        if not isinstance(S, dict):
            raise StepFailed(f"{self.race.name}/state.json 读不出来")
        sroutes = S.get("routes") or {}
        known = {r.get("rid") for r in sroutes if isinstance(r, dict)} if isinstance(sroutes, list) else set(sroutes)
        src, dst = self.race / "scores", self.fin / "scores"
        files = F.score_files(src)
        missing = f"{self.race.name}/scores/ 里缺少编排器写的评分文件（score_t<层>_baseline.json 和 score_t<层>_<路线>.json）；定稿不会替它们编数字，请先让 solve 跑完"
        if not any(x["rid"] == "baseline" for x in files) or not any(x["rid"] in known for x in files):
            raise StepFailed(missing)
        do = bool(self.p.get("rescore", True))
        have = {(x["rid"], x["tier"]) for x in files}
        if do:      # a baseline file that is gone is put back from the package, not left as "no baseline"
            files += [{"name": f"score_t{k}_baseline.json", "tier": k, "rid": "baseline", "value": None, "marked": False,
                       "readable": False, "missing": True}
                      for k in P.tier_ids(self.contract) if ("baseline", k) not in have and self.solution_of("baseline", k)]
        rows = self.run.parallel([lambda x=x: self.examine(x, known, do) for x in files], max_workers=2)

        dst.mkdir(parents=True, exist_ok=True)
        for f in dst.glob("score_t*_*.json"):
            f.unlink()
        shutil.rmtree(dst / "rejected", ignore_errors=True)
        for f in sorted(src.iterdir()):
            if f.is_file() and f.suffix in (".json", ".jsonl") and not F.SCORE_RE.match(f.name):
                shutil.copyfile(f, dst / f.name)        # logs and indexes of the race: no number is read from them
        for r in rows:
            data, orig = r.pop("_data", None), src / r["name"]
            if r["action"] == "copied":
                shutil.copyfile(orig, dst / r["name"])   # verbatim: the orchestrator's file, not ours to edit
                continue
            if orig.is_file():                           # kept for the record, outside the names anyone reads
                (dst / "rejected").mkdir(exist_ok=True)
                shutil.copyfile(orig, dst / "rejected" / r["name"])
            if r["action"] == "replaced":
                util.jsave(dst / r["name"], {**data, "_orch": {
                    "by": "orchestrator", "rid": r["rid"], "tier": r["tier"], "rescored_by": F.RESCORED_BY,
                    "replaces": r["binding"], "source": r["source"],
                    "note": "the race's score file was missing, unmarked or not reproduced; this is the finalizer's own re-score"}})
        sc = F.read_scores(dst)
        if not sc["baseline"] or not sc["routes"]:
            why = "；".join(f"{r['name']}: {r['why']}" for r in rows if r["action"] == "dropped")[:800]
            raise StepFailed(f"{self.race.name}/scores/ 里没有一份{'基线' if not sc['baseline'] else '路线'}评分文件能被程序采用（{why}）；" + missing)
        exp = F.expected(self.pid, self.contract, S, util.jload(self.pkg / "routes.json"), sc)
        if do:
            at = {(r["rid"], r["tier"]): r for r in rows}
            util.jsave(self.fin / "check_numeric_data" / "rescore.json", {
                "note": "program re-score of the solution behind every score file of the race: trusted package, fresh copy, "
                        "python -I; agree = within the contract's noise of the file; action = what final/scores/ holds "
                        "(copied verbatim | replaced by this re-score | dropped)",
                "noise": self.noise, "routes": {r["rid"]: at[(r["rid"], r["tier"])] for r in exp["routes"] if (r["rid"], r["tier"]) in at},
                "baseline": {str(r["tier"]): r for r in rows if r["rid"] == "baseline"}, "files": rows})
        changed = [r["name"] for r in rows if r["action"] != "copied"]
        if changed:
            self.run.log("程序重评与竞赛目录的评分文件不一致，已改用重评值或弃用：" + "、".join(changed))
        return {"exp": exp, "rows": rows, "rescored": do}

    def route_claims(self, rid: str) -> list[dict]:
        cl = util.jload(self.race / "routes" / rid / "claims.json", [])
        if isinstance(cl, dict):
            cl = cl.get("claims") or list(cl.values())
        return [c for c in cl if isinstance(c, dict) and c.get("id") is not None] if isinstance(cl, list) else []

    def verify(self, tri: dict) -> tuple[list[dict], str]:
        """(results, tag).  Not memoized as a whole: every agent call inside is, so a second pass costs nothing,
        and a check that failed is tried again whenever the run is resumed.  `tag` names the set of failed checks;
        the steps after this one carry it in their keys, so they are redone when a retry changes the record."""
        run, full = self.run, self.full
        failed: list[str] = []
        common = self.common(tri["problem_brief"])
        tasks, seen = [], {"numeric"}
        for c in tri["clusters"][: 3 if full else 1]:
            key = _slug(c["key"])
            while key in seen:
                key += "_"
            seen.add(key)
            tasks.append({"key": key, "file": f"check_{key}.md", "prompt": c["prompt"]})   # the file name is ours, not the agent's
        tasks.append({"key": "numeric", "file": "check_numeric.md", "prompt": self.render("numeric")})

        def cluster(t: dict) -> dict:
            task = caps.render((HERE / "prompts" / "verify.md").read_text(encoding="utf-8"), {
                "COMMON": common, "FIN": self.fin.as_posix(), "FILE": t["file"], "CLUSTER_PROMPT": _clean(t["prompt"])})
            try:
                r = run.agent(f"verify.{t['key']}", "verify", task, workdir=self.fin, schema=VSCHEMA, need=[t["file"]])
            except StepFailed as e:
                if e.status not in RECORDABLE:
                    raise
                run.log(f"核查组 {t['key']} 失败，按“未核查”记录：{str(e)[:200]}")
                failed.append(f"verify.{t['key']}")
                return {"key": t["key"], "error": "agent failed", "detail": str(e)[:300]}
            # a copy: the rows are edited below, and the engine's stored reply must stay as the agent gave it
            return {"key": t["key"], "report_path": t["file"], "headline": r["headline"],
                    "claims": json.loads(json.dumps(r["claims"])), "finalize_checks": r.get("finalize_checks") or []}

        par = max(1, int(self.p.get("max_parallel") or 4))
        res = run.parallel([lambda t=t: cluster(t) for t in tasks], max_workers=par)
        packs = []
        for r in res:
            mine = [c for c in r.get("claims") or [] if len(c.get("blind_packet") or "") > 200]
            # numbered within the cluster, so the keys of one cluster do not move when another one comes back
            packs += [(i, r["key"], c) for i, c in enumerate(mine if full else mine[:2])]

        def blind(i: int, key: str, c: dict) -> dict:
            label = f"{c['route']}/{c['id']}"
            k = f"blind.{key}.{i}.{_slug(label)}"
            wd = run.dir / "blind" / _slug(k, 80)        # an empty directory: the referee gets the packet and nothing else
            try:
                b = run.agent(k, "blind", self.render("blind", LABEL=label, PACKET=c["blind_packet"]), workdir=wd, schema=BSCHEMA)
            except StepFailed as e:
                if e.status not in RECORDABLE:
                    raise
                run.log(f"盲审 {label} 失败，按“未盲审”记录：{str(e)[:200]}")
                failed.append(k)
                return {"verdict": "not_run", "key_point": "agent failed"}
            return {"verdict": b["verdict"], "key_point": b["key_point"]}

        blinds = run.parallel([lambda i=i, k=k, c=c: blind(i, k, c) for i, k, c in packs], max_workers=par)
        for (_, _, c), b in zip(packs, blinds):
            c["blind"] = b
        for r in res:
            for c in r.get("claims") or []:
                c.setdefault("blind", {"verdict": "not_run", "key_point": ""})
                c.pop("blind_packet", None)
        # written here, not by an agent: it is the only record of the blind verdicts
        util.jsave(self.fin / "verify_results.json", res)
        run.log("verify done: " + " ".join(f"{r['key']}:{len(r['claims']) if 'claims' in r else 'ERR'}" for r in res))
        tag = "." + hashlib.sha256("|".join(sorted(failed)).encode()).hexdigest()[:8] if failed else ""
        return res, tag

    def judge(self, exp: dict, res: list[dict], rows: list[dict], rescored: bool) -> tuple[str, list[str]]:
        """Overall verdict and the open issues the program can see by itself."""
        t, best, issues, soft = self.t, exp["best"], [], False
        better = exp["primary"]["better"]
        failed = [r["key"] for r in res if r.get("error")]
        if failed:
            soft = True
            issues.append(t(f"这些核查组没有完成，其中的结论等同于没查：{'、'.join(failed)}",
                            f"These check clusters did not finish; their claims count as unchecked: {', '.join(failed)}"))
        none = [r["rid"] for r in exp["routes"] if r["value"] is None]
        if none:
            issues.append(t(f"这些路线没有拿到有效分数：{'、'.join(none)}", f"Routes without an accepted score: {', '.join(none)}"))
        if not rescored:
            soft = True
            issues.append(t("没有做程序重评（参数 rescore 关闭）：数字直接取自竞赛目录的评分文件，没有经程序复现",
                            "No program re-score (parameter rescore is off): the numbers are the race's score files, not reproduced"))
        for x in rows:
            who = t("基线解", "the baseline solution") if x["rid"] == "baseline" else t(f"路线 {x['rid']} 保留的解", f"the kept solution of route {x['rid']}")
            mark = "" if x["marked"] or x["missing"] else t("，且没有编排器的标记", ", and it carries no orchestrator mark")
            if x["action"] == "replaced":
                soft = True
                issues.append(
                    t(f"竞赛目录里缺评分文件 {x['name']}，程序用{who}重评得 {x['rescored']}，已补上",
                      f"Score file {x['name']} was missing from the race; the program re-scored {who}: {x['rescored']}") if x["missing"] else
                    t(f"评分文件 {x['name']} 写的是 {x['binding']}{mark}，程序重评{who}得 {x['rescored']}；采用程序重评的值，原文件留在 scores/rejected/",
                      f"Score file {x['name']} says {x['binding']}{mark}; the program's re-score of {who} gives {x['rescored']}, which is used (original kept in scores/rejected/)"))
            elif x["action"] == "dropped":
                soft = True
                issues.append(t(f"评分文件 {x['name']}（{x['binding']}{mark}）不作数：{x['why']}；原文件留在 scores/rejected/",
                                f"Score file {x['name']} ({x['binding']}{mark}) is not used: {x['why']} (original kept in scores/rejected/)"))
            elif x["rid"] == "baseline" and rescored and x["rescored"] is None and x["binding"] is not None:
                soft = soft or x["tier"] == best["tier"]
                issues.append(t(f"第 {x['tier']} 层的基线值 {x['binding']} 没有基线解可重评，只核对了它与合同里的数一致",
                                f"The tier-{x['tier']} baseline {x['binding']} has no baseline solution to re-score; it was only compared with the contract"))
        num = next((r for r in res if r["key"] == "numeric"), {})
        asked = [str(x) for x in ((self.contract.get("objective") or {}).get("finalize_check") or []) + (self.contract.get("finalize_check") or [])]
        done = [c for c in num.get("finalize_checks") or [] if c.get("status") == "done"]
        for c in num.get("finalize_checks") or []:
            if c.get("status") != "done":
                issues.append(t(f"合同要求的定稿检查没有做：{c.get('item')}（{c.get('note') or '未说明原因'}）",
                                f"Finalize check required by the contract was not done: {c.get('item')} ({c.get('note') or 'no reason given'})"))
        if len(asked) > len(num.get("finalize_checks") or []) or (asked and num.get("error")):
            issues.append(t(f"合同要求 {len(asked)} 项定稿检查，核查者只报告做了 {len(done)} 项；其余按没做处理：" + "；".join(asked),
                            f"The contract asks for {len(asked)} finalize checks, {len(done)} were reported done; the rest count as not done: " + "; ".join(asked)))
        rows = F.verify_rows(res)
        nb = [f"{k[0]}/{k[1]}" for k, c in rows.items() if k[1] != "BEST" and c.get("proof_read") != "n/a"
              and (c.get("blind") or {}).get("verdict") == "not_run" and F.ceiling(c) != "refuted"]
        if nb:
            issues.append(t(f"这些结论没有做盲审，最多只能算 plausible：{'、'.join(nb)}",
                            f"No blind re-derivation for these claims; they are at most plausible: {', '.join(nb)}"))
        if best["rid"] is None:
            return "fail", issues + [t("没有任何路线拿到有效分数", "No route has an accepted score")]
        base = exp["baseline"]["per_tier"].get(str(best["tier"]))
        gain = None if base is None else (base - best["value"] if better == "lower" else best["value"] - base)
        if gain is None or gain <= self.noise:
            why = t(f"第 {best['tier']} 层没有基线分数，无法说明有改进", f"No baseline score on tier {best['tier']}") if gain is None else \
                t(f"最优路线 {best['rid']} 相对基线的改进没有超过评测噪声（{self.noise}）", f"Best route {best['rid']} does not beat the baseline by more than the noise ({self.noise})")
            return "fail", issues + [why]
        tiers = P.tier_ids(self.contract)
        if tiers and best["tier"] != min(tiers):
            soft = True
            issues.append(t(f"最优结果在第 {best['tier']} 层（放宽后的问题）取得，原题（第 {min(tiers)} 层）没有有效结果；不同层的结果不可比",
                            f"The best result is on tier {best['tier']} (a relaxation), not on the original problem (tier {min(tiers)})"))
        row = rows.get((best["rid"], "BEST"))
        if num.get("error") or F.ceiling(row) != "reproduced" or F.capped((row or {}).get("verdict"), row) != "reproduced":
            soft = True
            issues.append(t(f"最优路线 {best['rid']} 的分数没有被数值核查者独立复现", f"The score of the best route {best['rid']} was not reproduced by the numeric checker"))
        return ("partial" if soft else "pass"), issues

    def claims(self, exp: dict, res: list[dict]) -> list[dict]:
        rows, out, seen = F.verify_rows(res), [], set()
        own = {r["rid"]: {str(c["id"]): c for c in self.route_claims(r["rid"])} for r in exp["routes"]}
        for (rid, cid), c in rows.items():
            rc = own.get(rid, {}).get(cid, {})
            best = cid == "BEST"
            out.append({"id": cid, "route": rid,
                        "statement": str(rc.get("statement") or c.get("short") or cid),
                        "level": str(c.get("level_final") or rc.get("level") or ("numeric" if best else "")),
                        "status": str(rc.get("status") or ("numerically_checked" if best else "")),
                        "verdict": F.capped(c.get("verdict"), c),
                        "checks": {k: c.get(k) for k in ("counterexample", "bound_vs_experiment", "proof_read")} | {"blind": (c.get("blind") or {}).get("verdict")},
                        "note": str(c.get("note") or "")})
            seen.add((rid, cid))
        for rid, cl in own.items():       # what nobody examined is listed too, by name, as not_checked
            for cid, rc in cl.items():
                if (rid, cid) not in seen:
                    refuted = re.search(r"refut|retract|withdraw", str(rc.get("status") or ""), re.I)
                    out.append({"id": cid, "route": rid, "statement": str(rc.get("statement") or cid), "level": str(rc.get("level") or ""),
                                "status": str(rc.get("status") or ""), "verdict": "refuted" if refuted else "not_checked",
                                "checks": {"counterexample": "not_run", "bound_vs_experiment": "not_run", "proof_read": "not_run", "blind": "not_run"},
                                "note": self.t("路线自己已撤回" if refuted else "定稿时没有人核查这条结论", "withdrawn by the route itself" if refuted else "nobody examined this claim at finalize")})
        return out

    def doc(self, exp: dict, sk: dict) -> dict:
        """summary.json as the program alone can write it (key order = F.SUMMARY_KEYS)."""
        return {"pid": exp["pid"], "title": str(self.contract.get("title") or self.pid), "paradigm": exp["paradigm"],
                "primary": exp["primary"], "baseline": exp["baseline"], "routes": exp["routes"], "best": exp["best"],
                "claims": sk["claims"], "verdict": sk["verdict"], "open_issues": sk["issues"]}

    def ensure_summary(self, exp: dict, sk: dict) -> None:
        """Before an agent edits summary.json in place: a file left empty or cut short by a kill in the middle of a
        write is put back (the last accepted version, else the skeleton), so the agent never starts from nothing."""
        f = self.fin / "summary.json"
        if isinstance(util.jload(f), dict):
            return
        ok = util.jload(self.accepted)
        util.jsave(f, ok if isinstance(ok, dict) else self.doc(exp, sk))
        self.run.log("summary.json 不完整（多半是上次在写入中途被中断），已由程序恢复")

    def skeleton(self, exp: dict, res: list[dict], rows: list[dict], rescored: bool) -> dict:
        verdict, issues = self.judge(exp, res, rows, rescored)
        claims = self.claims(exp, res)
        nc = [f"{c['route']}/{c['id']}" for c in claims if c["verdict"] == "not_checked"]
        if nc:
            issues.append(self.t(f"这些结论定稿时没有人核查，不能当作已验证的结论使用：{'、'.join(nc)}",
                                 f"Nobody examined these claims at finalize; do not use them as verified: {', '.join(nc)}"))
        sk = {"verdict": verdict, "issues": issues, "claims": claims}
        util.jsave(self.fin / "summary.json", self.doc(exp, sk))
        return sk

    def violations(self, s, exp: dict, verdict: str) -> list[str]:
        if not isinstance(s, dict):
            return ["summary.json is missing or not a JSON object"]
        out = F.diff_numbers(s, exp)
        if s.get("verdict") != verdict:
            out.append(f"verdict: must be {verdict!r}, found {s.get('verdict')!r}")
        out += [f"top-level key {k!r} is not part of the schema; remove it" for k in s if k not in F.SUMMARY_KEYS]
        out += [f"top-level key {k!r} is missing" for k in F.SUMMARY_KEYS if k not in s]
        return out

    def repair(self, s: dict, sk: dict, res: list[dict]) -> list[str]:
        """Claims and open issues after an agent edited them: nothing removed, no verdict above its ceiling."""
        log, rows = [], F.verify_rows(res)
        if not isinstance(s.get("title"), str) or not s["title"].strip():
            s["title"] = str(self.contract.get("title") or self.pid)
        got = s.get("claims") if isinstance(s.get("claims"), list) else []
        key = lambda c: (str(c.get("route") or ""), str(c.get("id")))  # noqa: E731
        have = {key(c): c for c in got if isinstance(c, dict) and c.get("id") is not None}
        out = []
        for k0 in sk["claims"]:
            c = have.pop(key(k0), None)
            if c is None:
                log.append(f"结论 {k0['route']}/{k0['id']} 被删掉了，已按核查记录放回")
                c = dict(k0)
            for f in ("statement", "level", "status", "checks", "route"):      # facts of the record stay; wording may improve
                if f != "statement" or not str(c.get(f) or "").strip():
                    c[f] = k0[f]
            row = rows.get(key(k0))
            cap = "refuted" if k0["verdict"] == "refuted" else F.ceiling(row)   # a claim its own route withdrew stays refuted
            v = "refuted" if cap == "refuted" else F.capped(c.get("verdict"), row)
            if v != c.get("verdict"):
                log.append(f"结论 {k0['route']}/{k0['id']} 的判定 {c.get('verdict')} 超过核查记录允许的上限，改为 {v}")
                c["verdict"] = v
            c.setdefault("note", "")
            out.append(c)
        for k, c in have.items():   # a claim that appears only now was examined by nobody
            c = {"id": k[1], "route": k[0], "statement": str(c.get("statement") or k[1]), "level": str(c.get("level") or ""),
                 "status": str(c.get("status") or ""), "verdict": F.capped(c.get("verdict"), None), "note": str(c.get("note") or "")}
            log.append(f"结论 {k[0]}/{k[1]} 不在核查记录里，按 {c['verdict']} 记")
            out.append(c)
        s["claims"] = out
        mine = [x for x in s.get("open_issues") or [] if isinstance(x, str) and x.strip()] if isinstance(s.get("open_issues"), list) else []
        s["open_issues"] = list(dict.fromkeys(sk["issues"] + mine))
        return log

    def accept(self, exp: dict, sk: dict, res: list[dict]) -> list[str]:
        s = util.jload(self.fin / "summary.json")
        bad = self.violations(s, exp, sk["verdict"])
        if bad:
            return bad
        self.repair(s, sk, res)
        util.jsave(self.fin / "summary.json", s)
        util.jsave(self.accepted, s)
        return []

    def settle(self, exp: dict, sk: dict, res: list[dict]) -> dict:
        ok = util.jload(self.accepted)
        if not isinstance(ok, dict):    # the accepted copy is gone: the skeleton holds the same program fields
            ok = self.doc(exp, sk)
        s = util.jload(self.fin / "summary.json")
        log = []
        bad = self.violations(s, exp, sk["verdict"])
        if bad:
            # the critic's edits to wording survive; the program's fields go back to what was accepted
            fixed = dict(ok)
            for k in ("title", "claims", "open_issues"):
                if isinstance(s, dict) and type(s.get(k)) is type(ok[k]):
                    fixed[k] = s[k]
            log.append("审校后 summary.json 里由程序填写的字段被改动或文件损坏，已恢复：" + "; ".join(bad)[:600])
            s = fixed
        log += self.repair(s, sk, res)
        util.jsave(self.fin / "summary.json", s)
        self.handoff(s, log)
        shutil.rmtree(self.fin / ".arkit", ignore_errors=True)      # agent reply files are not part of the result
        problems = F.check(self.fin, self.run.project)
        if problems:
            raise StepFailed(f"定稿 {self.pid} 的产物检查没过：" + "；".join(problems))
        n = {}
        for c in s["claims"]:
            n[c["verdict"]] = n.get(c["verdict"], 0) + 1
        return {"verdict": s["verdict"], "claims": n, "program_fixes": log, "open_issues": len(s["open_issues"])}

    def handoff(self, s: dict, log: list[str]) -> None:
        """Append what the program vouches for to handoff.md: its fixes, the binding numbers, the do-not-claim list."""
        f, t = self.fin / "handoff.md", self.t
        text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
        text = text.split(MARK, 1)[0].rstrip() + "\n"
        if log:
            if "审校记录" not in text:
                text += "\n## 审校记录\n"
            text += "\n" + "\n".join(f"- [程序] {x}" for x in log) + "\n"
        num = lambda v: "—" if v is None else (f"{v:.6g}" if isinstance(v, float) else str(v))  # noqa: E731
        L = ["", MARK, "", t("## 程序核对的数字（scores/ 的评分文件，经程序重评核对；以此为准）", "## Numbers checked by the program (score files in scores/, re-scored by the program; these are binding)"), "",
             t("| 路线 | 引擎 | 层 | 主指标 | 轮数 | 停止原因 |", "| route | engine | tier | primary | rounds | stop |"), "|---|---|---|---|---|---|"]
        L += [f"| {r['rid']} | {r['engine']} | {num(r['tier'])} | {num(r['value'])} | {r['rounds']} | {r['stop'] or '—'} |" for r in s["routes"]]
        b = s["best"]
        L += ["", t("基线：", "Baseline: ") + "，".join(f"tier {k} = {num(v)}" for k, v in sorted(s["baseline"]["per_tier"].items())),
              t(f"最优：{b['rid']}（tier {num(b['tier'])}）= {num(b['value'])}，相对基线的改进 {num(b['improvement_rel'])}（正数表示更好）；总判定 {s['verdict']}",
                f"Best: {b['rid']} (tier {num(b['tier'])}) = {num(b['value'])}, relative improvement {num(b['improvement_rel'])} (positive = better); verdict {s['verdict']}"),
              t("不同层的结果不可比；每条路线只和同一层的基线比。", "Results on different tiers are not comparable."), "",
              t("## 不要声称（程序按核查记录列出）", "## Do not claim (listed by the program from the check record)"), ""]
        weak = [c for c in s["claims"] if c["verdict"] in ("refuted", "gap")]
        L += [f"- {c.get('route')}/{c['id']}（{c['verdict']}）：{str(c['statement'])[:160]}" for c in weak] or [t("- （没有被否定或有缺口的结论）", "- (no refuted or gapped claim)")]
        nc = [f"{c.get('route')}/{c['id']}" for c in s["claims"] if c["verdict"] == "not_checked"]
        if nc:
            L.append(t(f"- 没有人核查、不能当作已验证结论的：{'、'.join(nc)}", f"- Examined by nobody: {', '.join(nc)}"))
        pl = [f"{c.get('route')}/{c['id']}" for c in s["claims"] if c["verdict"] == "plausible"]
        if pl:
            L.append(t(f"- 只到 plausible（缺盲审或有检查没做），写作时只能作为猜想或数值观察：{'、'.join(pl)}",
                       f"- Only plausible (state as conjecture or numerical observation): {', '.join(pl)}"))
        util.write_text(f, text + "\n".join(L) + "\n")

    # ---- flow
    def go(self) -> dict:
        run = self.run
        prep = run.step("prepare", self.prepare)
        exp = prep["exp"]
        run.note(phase="triage")
        tri = run.agent("triage", "triage", self.render(
            "triage", N_CLUSTERS="up to 3" if self.full else "exactly 1",
            COVERAGE=("Cover the best design result of each direction and every claim any route marks as theorem/lemma/proved "
                      "(each is checked pass/fail; none affects the ranking)." if self.full else
                      "Cover only the best design result and the proof claims of the best route (at most ~8 claims).")),
            workdir=self.fin, schema=TSCHEMA)
        if not tri["clusters"]:
            run.log("分诊没有给出核查组：只做数值核对，所有结论按未核查记录")
        run.note(phase="verify")
        res, tag = self.verify(tri)
        self.accepted = run.dir / f"summary.accepted{tag}.json"
        sk = run.step("skeleton" + tag, lambda: self.skeleton(exp, res, prep["rows"], prep["rescored"]))
        common = self.common(tri["problem_brief"])
        run.note(phase="synthesize")
        self.ensure_summary(exp, sk)
        synth = run.agent("synth" + tag, "synth", caps.render((HERE / "prompts" / "synth.md").read_text(encoding="utf-8"), {
            "COMMON": common, "RESULTS": _clean(json.dumps(res, ensure_ascii=False)), "FIN": self.fin.as_posix(),
            "RUN": self.race.as_posix(), "LANGUAGE": LANG.get(getattr(run.project, "language", None) or "zh", "Chinese")}),
            workdir=self.fin, schema=S_SYNTH, need=["summary.json", "handoff.md"])
        bad = run.step("accept.0" + tag, lambda: self.accept(exp, sk, res))
        if bad:
            run.log(f"综合者改动了程序填写的字段（{len(bad)} 处），拒收并要求改回：" + "; ".join(bad)[:300])
            self.ensure_summary(exp, sk)
            run.agent(f"synth{tag}.fix", "synth", caps.render((HERE / "prompts" / "synth_fix.md").read_text(encoding="utf-8"), {
                "COMMON": common, "FIN": self.fin.as_posix(), "RUN": self.race.as_posix(),
                "PROBLEMS": _clean("\n".join(f"- {x}" for x in bad))}), workdir=self.fin, schema=S_SYNTH, need=["summary.json", "handoff.md"])
            bad = run.step("accept.1" + tag, lambda: self.accept(exp, sk, res))
            if bad:
                raise StepFailed(f"定稿 {self.pid}：综合者写的 summary.json 与编排器的评分文件不一致，要求改回一次后仍不一致，已拒收：" + "；".join(bad[:12]),
                                 status="rejected")
        self.ensure_summary(exp, sk)
        run.note(phase="critic")
        critic = run.agent("critic" + tag, "critic", caps.render((HERE / "prompts" / "critic.md").read_text(encoding="utf-8"), {
            "COMMON": common, "FIN": self.fin.as_posix()}), workdir=self.fin, schema=S_CRITIC)
        out = run.step("settle" + tag, lambda: self.settle(exp, sk, res))
        run.log(f"定稿 {self.pid}：{out['verdict']}，结论 {out['claims']}，遗留问题 {out['open_issues']} 条")
        return {"pid": self.pid, "final": util.rel(self.fin, run.project.root), "verdict": out["verdict"], "best": exp["best"],
                "claims": out["claims"], "open_issues": out["open_issues"], "program_fixes": out["program_fixes"],
                "verify": [{"key": r["key"], "headline": r.get("headline"), "error": r.get("error")} for r in res],
                "synth": synth.get("summary"), "critic": {"fixes": critic.get("fixes"), "residual": critic.get("residual")}}


def run(run) -> dict:
    return Finalize(run).go()
