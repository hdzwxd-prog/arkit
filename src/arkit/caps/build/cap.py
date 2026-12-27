"""Capability build: an idea card becomes a frozen problem package.

    prepare -> check (agent) -> build (agent) -> attack (agent) -> audit (this file; one repair round)
            -> gate "contract" (approve / revise / stop; one revision loop) -> freeze

The agents write the package; this file owns what a race must be able to trust: the ids, the budget, the model
tiers, the hash manifests, and an independent re-score of the baseline (python -I, fresh copy).  Every step is
memoized by the engine, so run() can be called again after a pause or a crash.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from arkit import caps, util
from arkit.artifacts import problem as P

try:
    from arkit.engine import StepFailed
except ImportError:  # the engine package may be imported while it is still loading its own modules
    from arkit.engine.errors import StepFailed

HERE = Path(__file__).resolve().parent
PID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
LANG = {"zh": "Chinese", "en": "English"}
TOKEN_ACCOUNTING = "effective = input + cache_create + 0.1*cache_read + output"
BUDGET_KEYS = ("rounds_max", "new_route_bonus_rounds", "round_minutes", "tokens_per_round", "tokens_per_problem",
               "checkpoint_every", "stall_rounds", "max_parallel")
# Sentences of the prompts that depend on the field.  A domain pack overrides them in domain/slots.json (same keys).
SLOT_DEFAULTS = {
    "domain_line": "",
    "model_check": "Model: check the evaluator's model equations, units, conventions and constants against an "
                   "independent implementation or a published number.",
    "prototype_check": "validate the model first against a published number",
    "scenario_diff": "that differ in the underlying model or use case",
    "search_scope": "also journals in other languages and the last two years of preprints",
    "eval_libs": "the standard library is always there; numpy and scipy only if the judge machine has them, and then "
                 "say so in contract.json orchestrator_requirements",
}

S1 = {"type": "object", "required": ["go", "doubts", "scenarios", "metric", "baselines", "summary_zh"], "properties": {
    "go": {"type": "string", "enum": ["go", "go_with_changes", "stop"]},
    "doubts": {"type": "array", "items": {"type": "object", "required": ["doubt", "finding"], "properties": {
        "doubt": {"type": "string"}, "finding": {"type": "string"}, "evidence": {"type": "string"}}}},
    "changes": {"type": "string"},
    "scenarios": {"type": "array", "items": {"type": "string"}},
    "metric": {"type": "string"},
    "baselines": {"type": "array", "items": {"type": "string"}},
    "summary_zh": {"type": "string"}}}
S2 = {"type": "object", "required": ["ready", "metric", "baseline_t0", "headroom_evidence", "problems"], "properties": {
    "ready": {"type": "boolean"}, "metric": {"type": "string"}, "baseline_t0": {"type": "number"},
    "headroom_evidence": {"type": "string"}, "score_seconds": {"type": "number"}, "n_instances": {"type": "integer"},
    "problems": {"type": "array", "items": {"type": "string"}}, "notes": {"type": "string"}}}
S3 = {"type": "object", "required": ["ready", "attacks", "baseline_reproduced", "remaining", "summary_zh"], "properties": {
    "ready": {"type": "boolean"},
    "attacks": {"type": "array", "items": {"type": "object", "required": ["attack", "result"], "properties": {
        "attack": {"type": "string"}, "result": {"type": "string"}, "fixed": {"type": "boolean"}}}},
    "baseline_reproduced": {"type": "boolean"},
    "remaining": {"type": "array", "items": {"type": "string"}},
    "summary_zh": {"type": "string"}}}
S_FIX = {"type": "object", "required": ["changed"], "properties": {
    "changed": {"type": "array", "items": {"type": "string"}}, "notes": {"type": "string"}}}


def _card(inputs: dict):
    try:
        c = P.read_json(Path(inputs["card"]))
    except (KeyError, OSError, ValueError):
        return None
    return c if isinstance(c, dict) else None


def check(project, inputs: dict, params: dict) -> list[str]:
    out = []
    pid = str(params.get("pid") or "")
    if not PID_RE.match(pid):
        out.append("参数 pid 必填，只用字母、数字、下划线、连字符（它也是目录名 problems/<pid>）")
    card = _card(inputs)
    if card is None:
        out.append("输入 card 读不出来：应是一个 JSON 对象（cards/<card_id>.json）")
    else:
        out += [f"卡片缺少必填字段 {k}" for k in ("card_id", "title", "core") if not str(card.get(k) or "").strip()]
    for k in ("route_tier", "reviewer_tier"):
        if params.get(k) and params[k] not in P.TIERS:
            out.append(f"参数 {k} 必须是 {' / '.join(P.TIERS)}，不能写模型名")
    if params.get("twin_route") and params["twin_route"] not in P.TIERS:
        out.append(f"参数 twin_route 必须是 {' / '.join(P.TIERS)} 或留空")
    if int(params.get("n_routes") or 3) < 3:
        out.append("参数 n_routes 至少为 3")
    return out


def _clean(s: str) -> str:
    """Text that came from a card or a reply and goes into a prompt: a literal slot marker would stop render()."""
    return str(s).replace("{{", "{ {").replace("}}", "} }")


def slots(project) -> dict:
    s = dict(SLOT_DEFAULTS)
    dom = Path(project.domain)
    src = util.jload(dom / "slots.json")
    if isinstance(src, dict):
        s.update({k: str(v) for k, v in src.items() if v and isinstance(v, (str, int, float))})
    if not s["domain_line"] and (dom / "domain.md").is_file():
        lines = [x.strip() for x in (dom / "domain.md").read_text(encoding="utf-8", errors="replace").splitlines()]
        s["domain_line"] = next((x for x in lines if x and not x.startswith(("#", "---", "<!--"))), "")[:200]
    return s


def _journals(project) -> str:
    js = util.jload(Path(project.domain) / "journals.json")
    names = [str(j.get("name") or j.get("id") or "").strip() for j in js if isinstance(j, dict)] if isinstance(js, list) else []
    names = [n for n in names if n]
    return f" (target journals: {', '.join(names[:8])})" if names else ""


def _compute_rule(project) -> str:
    try:
        from arkit import compute
        return compute.rule_text(project).strip()
    except Exception:  # noqa: BLE001  the rule must reach the agent even when the compute module is unavailable
        return ("Parallel computing (mandatory): time one or two cases first; anything that would take more than "
                "2 minutes in series runs in parallel over the free cores; start independent computations together; "
                "print one line per finished case and wait for the end marker `far: end` instead of sleeping.")


class Build:
    def __init__(self, run):
        self.run, self.p = run, run.params
        self.pkg = Path(run.outputs["problem"]).resolve()
        self.pid = self.pkg.name
        self.card = _card(run.inputs) or {}
        self.paradigm = str(self.p.get("paradigm") or self.card.get("paradigm") or "P1")

    # ---- prompts
    def base(self) -> str:
        pr, s = self.run.project, slots(self.run.project)
        dom = Path(pr.domain) / "domain.md"
        lang = getattr(pr, "language", None) or "zh"
        return caps.render((HERE / "prompts" / "base.md").read_text(encoding="utf-8"), {
            "PROJECT": _clean(pr.name),
            "DOMAIN_LINE": _clean(s["domain_line"].rstrip("。.") or "a computational research project"),
            "JOURNALS": _clean(_journals(pr)), "PID": self.pid, "TITLE": _clean(self.card.get("title") or self.pid),
            "PARADIGM": _clean(self.paradigm), "PKG": self.pkg.as_posix(),
            "DOMAIN_MD": dom.as_posix() if dom.is_file() else "(this project has no domain/domain.md; rely on the card)",
            "BRIEF": _clean(self.p.get("brief") or "(none: follow the card)"),
            "COMPUTE_RULE": _clean(_compute_rule(pr)), "LANGUAGE": LANG.get(lang, lang)}).strip()

    def prompt(self, name: str, **kv) -> str:
        s = slots(self.run.project)
        m = {"BASE": self.base(), **{k.upper(): _clean(v) for k, v in s.items()}, "PARADIGM": _clean(self.paradigm),
             **{k: _clean(v) for k, v in kv.items()}}
        return caps.render((HERE / "prompts" / f"{name}.md").read_text(encoding="utf-8"), m)

    @staticmethod
    def brief(reply: dict) -> str:
        return json.dumps({k: v for k, v in reply.items() if not k.startswith("_")}, ensure_ascii=False)

    # ---- steps
    def prepare(self) -> dict:
        old = util.jload(self.pkg / "contract.json")
        if isinstance(old, dict) and old.get("package_sha256"):
            raise StepFailed(f"problems/{self.pid} 已经是一个冻结的题目包；换一个 pid，或先把旧包移走")
        (self.pkg / "lit").mkdir(parents=True, exist_ok=True)
        P.write_json(self.pkg / "lit" / "card.json", self.card)
        kit = self.pkg / "work" / "kit"
        if kit.exists():
            shutil.rmtree(kit)
        shutil.copytree(HERE / "data" / "eval_template", kit / "eval_template", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copyfile(HERE / "data" / "package_guide.md", kit / "package_guide.md")
        return {"pid": self.pid, "card_id": self.card.get("card_id")}

    def normalize(self) -> list[str]:
        """Write the fields the orchestrator owns.  Returns problems that make that impossible."""
        try:
            c = P.read_json(self.pkg / "contract.json")
            r = P.read_json(self.pkg / "routes.json")
        except (OSError, ValueError) as e:
            return [f"contract.json 或 routes.json 读不出来：{e}"]
        if not isinstance(c, dict) or not isinstance(r, dict) or not isinstance(r.get("routes"), list):
            return ['contract.json 必须是对象，routes.json 必须形如 {"routes": [...]}']
        p = self.p
        c.update(pid=self.pid, quest_id=self.pid)
        c.setdefault("card_id", self.card.get("card_id"))
        c.setdefault("title", self.card.get("title"))
        c["paradigm"] = c.get("paradigm") or self.paradigm
        c.pop("package_sha256", None)
        given = c.get("budget") if isinstance(c.get("budget"), dict) else {}
        ge = given.get("good_enough")
        if not (isinstance(ge, dict) and P.is_num(ge.get("rel_improvement"))):
            ge = {"rel_improvement": float(p.get("good_enough_rel") or 0.1), "plateau_route_rounds": 6,
                  "why": "default of the build parameters; the builder gave none"}
        # the agent decides only good_enough; everything else of the budget is the plan's
        nums = {k: int(p[k]) for k in BUDGET_KEYS}
        cap, asked = self.plan_cap(), nums["tokens_per_problem"]
        if cap and asked > cap:      # the race may not be promised more than the user approved for the whole plan
            nums["tokens_per_problem"] = cap
            nums["tokens_per_round"] = min(nums["tokens_per_round"], cap)
        c["budget"] = {**nums, "good_enough": ge,
                       "models": {"route": {"tier": p["route_tier"]}, "reviewer": {"tier": p["reviewer_tier"]}},
                       "token_accounting": TOKEN_ACCOUNTING,
                       "tokens_per_problem_basis": {"param": asked, "plan_tokens_max": cap or None}}
        obj = c.get("objective")
        if isinstance(obj, dict):
            obj.setdefault("evaluator", "eval/score.py")
            obj.setdefault("score_cmd", "__PY__ -I -B __PKG__/eval/score.py --tier {tier} --solution {sol} --out {out}")
        base = c.get("baseline")
        if isinstance(base, dict):
            sols = P.baseline_solutions(self.pkg, c)
            base["solution"] = {str(k): d.relative_to(self.pkg).as_posix() for k, d in sorted(sols.items())}
        for x in r["routes"]:
            if isinstance(x, dict):
                x.pop("model", None)                     # model names never enter a package, only tiers
                if x.get("tier") not in P.TIERS:
                    x["tier"] = p["route_tier"]
        P.write_json(self.pkg / "contract.json", c)
        P.write_json(self.pkg / "routes.json", r)
        for d in [x for x in self.pkg.rglob("__pycache__") if x.is_dir()]:
            shutil.rmtree(d, ignore_errors=True)
        # the manifest is recomputed here: one written by an agent is a claim, not a check
        if (self.pkg / "eval").is_dir():
            P.write_json(self.pkg / "eval" / "HASHES.json", dict(sorted(P.eval_hashes(self.pkg).items())))
        return []

    def plan_cap(self) -> int:
        """The token cap the user approved for the whole plan (plan budget.tokens_max, arkit.toml [budget]); 0 = none."""
        caps_ = []
        for src in (getattr(self.run, "budget", None), (getattr(self.run.project, "config", None) or {}).get("budget")):
            v = (src or {}).get("tokens_max") if isinstance(src, dict) else None
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                caps_.append(int(v))
        return min(caps_) if caps_ else 0

    def audit_once(self) -> list[str]:
        bad = self.normalize()
        if bad:
            return bad
        bad = P.check(self.pkg, self.run.project, frozen=False)
        c = P.read_json(self.pkg / "contract.json")
        if not P.baseline_solutions(self.pkg, c):
            bad.append("没有基线解：baseline/solution/ 下应有与路线提交同一格式的基线解文件，编排器要用它复评基线")
        n = len(P.read_json(self.pkg / "routes.json").get("routes") or [])
        if n < 3:
            bad.append(f"routes.json 只有 {n} 条路线，至少要 3 条方向确实不同的路线")
        for f, kb in (("problem.md", 6), ("lit/survey.md", 5)):
            if (self.pkg / f).is_file() and (self.pkg / f).stat().st_size > kb * 1024 * 2:
                bad.append(f"{f} 超过 {kb} KB 的两倍，路线每轮都要读它，请压缩")
        return bad

    def audit(self, tag: str) -> None:
        """The orchestrator's own checks, with one repair round by the builder."""
        bad = self.run.step(f"audit.{tag}0", self.audit_once)
        if not bad:
            return
        self.run.log(f"编排器检查没过（{len(bad)} 项），交给建题智能体修一次：" + "；".join(bad)[:300])
        self.run.agent(f"fix.{tag}0", "build", self.prompt("fix", PROBLEMS="\n".join(f"- {x}" for x in bad)),
                       workdir=self.pkg, schema=S_FIX)
        bad = self.run.step(f"audit.{tag}1", self.audit_once)
        if bad:
            raise StepFailed(f"题目包 {self.pid} 修过一次仍过不了编排器的检查：" + "；".join(bad))

    def contract_text(self, attack: dict) -> str:
        c = P.read_json(self.pkg / "contract.json")
        routes = P.read_json(self.pkg / "routes.json")["routes"]
        obj, b, base = c.get("objective") or {}, c["budget"], c.get("baseline") or {}
        better = "越小越好" if obj.get("better") == "lower" else "越大越好"
        L = [f"题目 {self.pid}：{c.get('title') or ''}",
             f"【问题本质（不可改）】{c.get('essence_zh') or c.get('essence') or ''}",
             f"【主指标】{obj.get('metric')}（{better}；差别小于 {obj.get('noise')} 不算改进）"]
        per = base.get("per_tier") or {}
        L.append("【基线】" + str(base.get("route") or "") + "；各层的值：" +
                 "，".join(f"第 {k} 层 {v:.6g}" for k, v in sorted(per.items())) +
                 "（编排器已用 python -I 在新拷贝里复评，与此一致）")
        if base.get("failure_mode"):
            L.append(f"  基线为什么不够：{base['failure_mode']}")
        ref = (base.get("reference_bar") or {}).get("per_tier") if isinstance(base.get("reference_bar"), dict) else None
        if ref:
            L.append("  粗略方法已能达到（只说明有改进空间，不作排名）：" + "，".join(f"第 {k} 层 {v}" for k, v in sorted(ref.items())))
        L.append("【层级】" + "；".join(f"第 {t.get('tier')} 层 {t.get('name') or ''}（放宽：{t.get('relax') or '无'}）"
                                      for t in c.get("tiers") or [] if isinstance(t, dict)))
        ge = b.get("good_enough") or {}
        basis = b.get("tokens_per_problem_basis") or {}
        asked, cap = basis.get("param"), basis.get("plan_tokens_max")
        if cap and asked and asked > cap:
            src = f"本步参数 tokens_per_problem 是 {asked:,}，超过计划总预算 {cap:,}，已按计划总预算封顶"
        elif cap:
            src = f"来自本步参数 tokens_per_problem；计划总预算是 {cap:,}，管整个计划的所有步骤，先到的那个先生效"
        else:
            src = "来自本步参数 tokens_per_problem；计划没有设总预算"
        L.append(f"【预算】每条路线最多 {b['rounds_max']} 轮（跨领域/新路线另加 {b['new_route_bonus_rounds']} 轮），每轮 {b['round_minutes']} 分钟，"
                 f"竞赛这一步（solve）的有效 token 上限 {b['tokens_per_problem']:,}（{src}），同时最多 {b['max_parallel']} 条路线；"
                 f"相对基线改进达到 {ge.get('rel_improvement')} 即可提前收。"
                 f"路线用 {b['models']['route']['tier']} 档模型，审稿人用 {b['models']['reviewer']['tier']} 档")
        L.append("【路线】")
        L += [f"  {r.get('rid')}（{r.get('kind')}，{r.get('tier')} 档）{r.get('title_zh') or r.get('title') or ''}" for r in routes]
        L.append(f"【攻击者结论】{'可以开赛' if attack.get('ready') else '还不能开赛'}：{attack.get('summary_zh') or ''}")
        if attack.get("remaining"):
            L.append("  遗留问题：" + "；".join(map(str, attack["remaining"])))
        if c.get("risk"):
            L.append("【风险】" + "；".join(map(str, c["risk"])))
        return "\n".join(L)

    def gate(self, key: str, attack: dict, options: list[str]) -> tuple[str, dict]:
        from arkit.engine import gates
        files = [util.rel(self.pkg / f, self.run.project.root) for f in ("contract.json", "problem.md", "routes.json", "design.md")
                 if (self.pkg / f).is_file()]
        how = {"approve": "approve = 同意，冻结题目包", "stop": "stop = 放弃这道题",
               "revise": "revise = 要修改（用 --note 写清要改什么；改完会再攻击一遍、再请你确认一次）"}
        choice = self.run.gate(key, title=f"题目包 {self.pid} 的合同", files=files, options=options,
                               question="请确认这份合同。" + "；".join(how[o] for o in options),
                               detail=self.contract_text(attack))
        rec = util.jload(gates.gate_path(self.run.project, gates.gate_id(self.run.plan, self.run.step_id, key)))
        return choice, rec if isinstance(rec, dict) else {}

    def freeze(self) -> dict:
        shutil.rmtree(self.pkg / ".arkit", ignore_errors=True)   # reply files of the builders are not part of a package
        for d in [x for x in self.pkg.rglob("__pycache__") if x.is_dir()]:
            shutil.rmtree(d, ignore_errors=True)
        P.write_json(self.pkg / "eval" / "HASHES.json", dict(sorted(P.eval_hashes(self.pkg).items())))
        c = P.read_json(self.pkg / "contract.json")
        c["package_sha256"] = dict(sorted(P.package_hashes(self.pkg).items()))
        P.write_json(self.pkg / "contract.json", c)
        bad = P.check(self.pkg, self.run.project)
        if bad:
            raise StepFailed(f"题目包 {self.pid} 冻结后检查没过：" + "；".join(bad))
        return {"files": len(c["package_sha256"]), "baseline": (c.get("baseline") or {}).get("per_tier"),
                "routes": [r.get("rid") for r in P.read_json(self.pkg / "routes.json")["routes"]]}

    # ---- flow
    def go(self) -> dict:
        run, pkg = self.run, self.pkg
        run.step("prepare", self.prepare)
        run.note(phase="check")
        chk = run.agent("check", "check", self.prompt("check"), workdir=pkg, schema=S1, need=["design.md", "lit/survey.md"])
        if chk["go"] == "stop":
            raise StepFailed(f"开工前检查的结论是不做这道题（{self.pid}）：{chk.get('summary_zh') or ''}；依据见 problems/{self.pid}/design.md",
                             status="stopped")
        twin = self.p.get("twin_route") or ""
        run.note(phase="build")
        bld = run.agent("build", "build", self.prompt(
            "build", CHECK_JSON=self.brief(chk), SCORE_MINUTES=str(self.p["score_minutes"]), SCORE_PROCS=str(self.p["score_procs"]),
            N_ROUTES=str(max(3, int(self.p["n_routes"])) + (1 if twin else 0)),
            TWIN=f', and R0b (the same card as R0, pair D0, "tier":"{twin}")' if twin else ""),
            workdir=pkg, schema=S2, need=["contract.json", "routes.json", "problem.md", "eval/score.py"])
        run.note(phase="attack")
        att = run.agent("attack", "attack", self.prompt("attack", BUILD_JSON=self.brief(bld)), workdir=pkg, schema=S3)
        self.audit("")
        run.note(phase="contract")
        choice, rec = self.gate("contract", att, ["approve", "revise", "stop"] if att["ready"] else ["revise", "stop"])
        if choice == "revise":
            note = str(rec.get("note") or "").strip()
            if rec.get("auto"):
                if att["ready"]:
                    raise StepFailed(f"题目包 {self.pid}：自动确认只能选同意，不能替用户写修改意见")
                # nobody is there to say what to change: the attacker's open points are the request
                note = "The attacker judged the package not ready. Resolve these points: " + "; ".join(map(str, att.get("remaining") or [att.get("summary_zh")]))
            if not note:
                gid = rec.get("id") or "contract"
                raise StepFailed(f"选了 revise 但没有写修改意见；请运行 arkit decide {gid} revise --note \"要改什么\" 后再继续", status="needs_note")
            run.note(phase="revise")
            run.agent("revise", "build", self.prompt("revise", NOTE=note, ATTACK_JSON=self.brief(att)), workdir=pkg, schema=S_FIX)
            att = run.agent("attack.r1", "attack", self.prompt("attack", BUILD_JSON=self.brief(bld)), workdir=pkg, schema=S3)
            self.audit("r1.")
            if not att["ready"]:
                raise StepFailed(f"题目包 {self.pid} 按意见修改后，攻击者仍认为不能开赛：" +
                                 "；".join(map(str, att.get("remaining") or [att.get("summary_zh")])), status="not_ready")
            choice, rec = self.gate("contract.r1", att, ["approve", "stop"])
        if choice != "approve":
            raise StepFailed(f"用户在合同确认处选择停止（{self.pid}）；题目包留在 problems/{self.pid}，没有冻结", status="stopped")
        run.note(phase="freeze")
        frozen = run.step("freeze", self.freeze)
        run.log(f"题目包 {self.pid} 已冻结：{frozen['files']} 个文件，基线 {frozen['baseline']}")
        return {"pid": self.pid, "problem": util.rel(pkg, run.project.root), "go": chk["go"], "baseline": frozen["baseline"],
                "routes": frozen["routes"], "attacks": len(att.get("attacks") or []), "remaining": att.get("remaining") or []}


def run(run) -> dict:
    return Build(run).go()
