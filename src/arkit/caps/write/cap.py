"""The writing studio on the arkit engine: plan, substance, first draft, rounds on content, rounds on how it reads, finish.

Every agent call and every deterministic step is memoized by the engine under a fixed key (plan.planner.1, r1.review,
r1.decide, p2.reader1, fin.editor ...), so `run` can be called again after a pause, a failure or a crash and goes on
where it stopped. The paper's own state.json says in plain fields where it stands and how many computations were used.

Who sees what: planner, analyst, theorist and checker are told where the raw material is; the others are told not to
look for it; reviewers and readers work at desks outside the paper directory that hold the manuscript only.
"""
from __future__ import annotations

from pathlib import Path

from arkit import util
from arkit.engine import Paused, StepFailed, gates

from . import desk, pack, paperdir, trace, typeset

S = lambda props, req=None: {"type": "object", "properties": props, "required": req or list(props)}  # noqa: E731
_s, _b, _i = {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
DONE = S({"summary": _s, "plan_is_wrong": {**_b, "description": "true if what you found contradicts the plan and you wrote it down for the planner"}})
PLAN = S({"ok": _b, "summary": _s})
REV = S({"large": _i, "medium": _i, "small": _i, "summary": _s})
TRI = S({"retell": _i, "compute": {**_i, "description": "entries of decisions.json with do: compute"}, "drop": _i,
         "open": {**_i, "description": "issues left for the corresponding author in reviews/open.md"},
         "derivation": {**_b, "description": "the theory has to be corrected or completed"},
         "figures": {**_b, "description": "figures or tables have to be redrawn"},
         "whole_outline": {**_b, "description": "you rewrote the outline as a whole"}, "summary": _s})
READ = S({"points": _i, "summary": _s})
SEES = ("planner", "analyst", "theorist", "checker")
PLAN_FILES = ["plan/story.md", "plan/outline.md", "plan/terms.md", "plan/figures.md", "plan/requests.json", "plan/references.json", "plan/never.txt"]
MAX_OUTLINE_REVISIONS = 5


def _entry(inputs: dict) -> str:
    return "final" if inputs.get("final") else "results"


def check(project, inputs: dict, params: dict) -> list[str]:
    """Preconditions, in Chinese. Lines that begin with 提示 are warnings about a degraded run and are returned by
    `warnings()` instead, so that they do not block the step."""
    out = []
    if bool(inputs.get("final")) == bool(inputs.get("results")):
        out.append("输入 final（finalize 的产物）和 results（自备结果目录）必须给且只给一个")
    for k, lo in (("content", 0), ("polish", 0), ("computes", 0), ("readers", 1)):
        try:
            if int(params.get(k, lo)) < lo:
                out.append(f"参数 {k} 不能小于 {lo}")
        except (TypeError, ValueError):
            out.append(f"参数 {k} 必须是整数")
    try:
        paperdir.domain_info(project, str(params.get("journal") or ""))
    except ValueError as e:
        out.append(str(e))
    if inputs.get("final"):
        f = Path(inputs["final"])
        miss = [n for n in ("summary.json", "handoff.md") if not (f / n).is_file()]
        if not list((f / "scores").glob("score_t*_baseline.json")) or len(list((f / "scores").glob("score_t*_*.json"))) < 2:
            miss.append("scores/score_t<k>_baseline.json 与 scores/score_t<k>_<rid>.json")
        if miss:
            out.append(f"final 目录 {f} 不完整，缺 " + "、".join(miss) + "（先跑完 finalize）")
    elif inputs.get("results"):                         # the packer's own test, so that nothing is refused only after approval
        out += [f"results 目录 {Path(inputs['results']).name}：" + x for x in pack.results_problems(inputs["results"])]
    return out


def warnings(project, inputs: dict, params: dict) -> list[str]:
    """What a run with this domain pack will lack (also written to final/trace.md and to the run log)."""
    try:
        return ["提示（降级运行）: " + w for w in paperdir.domain_info(project, str(params.get("journal") or ""))["degraded"]]
    except ValueError:
        return []


class Studio:
    def __init__(self, run):
        self.run, p = run, run.params
        self.R = Path(run.outputs["paper"]).resolve()
        self.M = self.R.parent / "_material" / self.R.name
        self.entry = _entry(run.inputs)
        self.CONTENT, self.POLISH = int(p.get("content", 2)), int(p.get("polish", 3))
        self.READERS, self.CAP = max(1, int(p.get("readers", 2))), int(p.get("computes", 3))
        self.note = str(p.get("note") or "").strip()
        try:
            self.info = paperdir.domain_info(run.project, str(p.get("journal") or ""))
        except ValueError as e:
            raise StepFailed(f"write: {e}") from None
        self.S = paperdir.slots(run.project, self.info, p, self.entry)
        self.used = {"computes": 0, "rewrites": 0}
        self.hist = {"content": [], "polish": []}

    # ------------------------------------------------------------ helpers
    def mark(self, **kv) -> None:
        """Where the paper stands, in its own state.json. Written once per position: the write is a memoized step, so a
        run that walks again through what is finished leaves the file as it is, and the file never points behind the work
        that was done. The counters never go down (they are re-derived from the memoized steps on every walk)."""
        key = "mark." + str(kv["from"]) + (f".{kv['k']}" if "k" in kv else "")
        def write():
            f = self.R / "state.json"
            s = util.jload(f, {}) or {}
            s.update(kv, **{c: max(self.used[c], int(s.get(c) or 0)) for c in ("computes", "rewrites")}, t=util.now())
            s.setdefault("status", "unfinished")
            if kv["from"] != "done":
                s["status"] = "unfinished"
            util.jsave(f, s)
            self.run.note(**{k: v for k, v in kv.items() if k in ("from", "k")}, computes=f"{s['computes']}/{self.CAP}")
            return {k: s[k] for k in ("from", "computes", "rewrites")}
        self.run.step(key, write)

    def go(self, key: str, role: str, task: str, schema: dict = DONE, need=(), images=()) -> dict:
        """One session of an author. The wording is the studio's; only the places differ."""
        R = self.R.as_posix()
        sees = (f"The raw material is in {self.M.as_posix()} (read only). " if role in SEES else
                "Raw material about how the method was developed exists elsewhere in this project. Do not open it, nor any other paper directory in papers/. ")
        prompt = (f"You are the {role.replace('_', ' ')} of the paper in {R}. Begin every shell command with: cd {R} && . "
                  f"Read CLAUDE.md there, then roles/{role}.md, then do this:\n\n{task}\n\n{sees}"
                  f"Do not change files outside {R}. Do not run git. {self.note}\nReply in at most ten lines.")
        return self.run.agent(key, role, prompt, workdir=self.R, schema=schema, need=list(need), images=list(images))

    def build(self, key: str) -> dict:
        return self.run.step(key, lambda: {k: v for k, v in typeset.typeset(self.R, self.info["journal"], self.run.project).items() if k != "messages"})

    def pages(self) -> list[str]:
        return typeset.pages(self.R / "build" / "pages")

    def sizes(self, key: str, rel: str) -> dict:
        """large/medium/small of an issues file, counted from the file: a reply can miscount, the file is what the others read."""
        def count():
            d = util.jload(self.R / rel, {}) or {}
            iss = d.get("issues", []) if isinstance(d, dict) else []
            return {s: sum(isinstance(i, dict) and i.get("size") == s for i in iss) for s in ("large", "medium", "small")}
        return self.run.step(key, count)

    # ------------------------------------------------------------ phases
    def setup(self) -> None:
        run, R = self.run, self.R
        def material():
            try:
                if self.entry == "final":
                    return pack.pack_final(run.inputs["final"], run.project.root, self.M)
                return pack.pack_results(run.inputs["results"], self.M)
            except pack.PackError as e:
                raise StepFailed(str(e)) from None
        man = run.step("material", material)
        made = run.step("setup", lambda: paperdir.create(R, run.project, self.info, run.params, self.entry, str(man.get("pid") or R.name)))
        self.mark(**{"from": "plan"}, content=self.CONTENT, polish=self.POLISH, cap=self.CAP, readers=self.READERS,
                  journal=self.info["journal"], entry=self.entry, note=self.note)
        for w in made.get("degraded") or []:
            run.log("降级运行: " + w)
        if man.get("skipped"):
            run.log(f"素材里有 {len(man['skipped'])} 个文件因超过大小上限没有拷贝（见 {self.M.name}/MANIFEST.json）")

    def plan(self) -> None:
        go = self.go
        why = "Write the plan of this paper."
        for i in (1, 2):
            go(f"plan.planner.{i}", "planner", why, need=PLAN_FILES)
            r = go(f"plan.review.{i}", "plan_reviewer", "Review the plan." if i == 1 else
                   "The plan was revised after your colleague's review in plan/review.json. Review it afresh, and check that those points are really resolved. Overwrite plan/review.json.",
                   PLAN, need=["plan/review.json"])
            if r["ok"]:
                return
            why = "The plan was reviewed: plan/review.json. Revise it, rewriting the outline where the cause lies there."
        go("plan.planner.3", "planner", "The plan was reviewed a second time: plan/review.json. Settle what is left in the plan as you judge best; the work starts after this.", need=PLAN_FILES)

    def outline_gate(self) -> None:
        """The user reads story and outline before any computation or writing is paid for."""
        run = self.run
        if not run.params.get("pause_outline", True):
            return
        rel = lambda f: util.rel(self.R / f, run.project.root)  # noqa: E731
        for n in range(1, MAX_OUTLINE_REVISIONS + 2):
            key = "outline" if n == 1 else f"outline.{n}"
            choice = run.gate(key, title=f"论文大纲确认：{self.R.name} (outline)",
                              question="请看故事线 story.md 和大纲 outline.md：这是不是你要的论文？approve = 按此开始计算和写作；"
                                       "revise = 让规划者按你的意见改（意见写在 arkit decide 的 --note 里，或写进论文目录的 plan/author_note.md），改完再来确认。",
                              options=["approve", "revise"], files=[rel("plan/story.md"), rel("plan/outline.md")],
                              detail=f"目标期刊 {self.info['journal_name']}；内容轮 {self.CONTENT}，通读轮 {self.POLISH}，初稿后新增计算上限 {self.CAP}。"
                                     + "".join("\n" + w for w in self.info["degraded"]))
            if choice != "revise":
                return
            if n > MAX_OUTLINE_REVISIONS:
                run.log(f"大纲已按意见改了 {MAX_OUTLINE_REVISIONS} 次，不再继续改；按当前大纲往下做")
                return
            note = self._gate_note(key)
            self.go(f"plan.revise.{n}", "planner",
                    "The corresponding author read plan/story.md and plan/outline.md before the work starts and asks for changes"
                    + (f":\n\n{note}\n\n" if note else " but left no note: read plan/author_note.md if it exists, otherwise reread the plan against your role file and tighten what is weakest. ")
                    + "Revise the plan accordingly, keeping what the author did not object to, and list at the top of plan/outline.md what changed.", need=PLAN_FILES)

    def _gate_note(self, key: str) -> str:
        try:
            g = util.jload(gates.gate_path(self.run.project, gates.gate_id(self.run.plan, self.run.step_id, key)), {}) or {}
        except AttributeError:
            g = {}
        note = str(g.get("note") or "").strip()
        if g.get("auto"):
            note = ""
        f = self.R / "plan" / "author_note.md"
        return note or (util.read_text(f, "") or "").strip()[:4000]

    def substance(self) -> None:
        go, run = self.go, self.run
        def both(n: int, extra: str) -> bool:
            r = run.parallel([lambda: go(f"sub.theorist.{n}", "theorist", "Write the theory." + extra, need=["theory/theory.md"]),
                              lambda: go(f"sub.analyst.{n}", "analyst", "Carry out plan/requests.json." + extra, need=["results/facts.json"])])
            return any(x.get("plan_is_wrong") for x in r)
        if not both(1, ""):
            return
        run.log(f"{self.R.name}: the work contradicts the plan; replanning once")
        go("sub.replan.1", "planner", "Computation or derivation contradicts the plan: read plan/change_requests.md and results/surprises.md with results/ and theory/. Revise the plan to what is true, then empty those two files into plan/history.md.")
        if both(2, " The plan has changed since you last worked (see the top of plan/outline.md); do what that requires and keep the rest."):
            go("sub.replan.2", "planner", "Computation or derivation still differs from the plan: plan/change_requests.md, results/surprises.md. Fit the story and the outline to the results and the theory as they now are; ask for nothing new. Then empty those two files into plan/history.md.")

    def write(self) -> None:
        go, ev, front = self.go, self.S["EVIDENCE_SECTION"], self.S["FRONT_PARTS"]
        il, f = self.run.parallel([
            lambda: go("write.illustrator", "illustrator", "Make all figures and tables."),
            lambda: go("write.front", "writer", f"Write everything up to the {ev}: {front}. The figures are being drawn now; refer to them by the names in plan/figures.md. Another session writes the {ev}, abstract and conclusion after you. Typeset only at the end."),
        ])
        w = go("write.back", "writer", f"The front part and the figures are done. Write the {ev}, abstract and conclusion; then read the whole paper as one reader and make it one text. Typeset it, look at all pages, run lint.py and gap.py and deal with what they show.")
        if f.get("plan_is_wrong") or w.get("plan_is_wrong") or il.get("plan_is_wrong"):
            go("write.outline_fix", "planner", "The writer found that the outline does not carry: read plan/change_requests.md and paper/. Change the outline where it fails, with the results and theory there are; then move the requests into plan/history.md.")
            go("write.again", "writer", "The outline was changed after your request (top of plan/outline.md). Bring the paper in line with it, read it once as a whole, typeset and look at all pages.", images=self.pages())

    # One round on content. The planner decides for each issue: tell it differently, compute, or give the claim up; only then does anyone work.
    def review(self, k: int) -> dict:
        run, R = self.run, self.R
        D = Path(run.step(f"r{k}.desk", lambda: str(desk.review_desk(R, k, self.info, self.S))))
        d = D.as_posix()
        task = (f"Your desk is laid out in {d}. That is your working directory: begin every shell command with cd {d} && , read CLAUDE.md there, then TASK.md, and carry it out completely. "
                "Stay inside that directory and the real-paper corpus that tools/corpus.py points to; open nothing else in the project. "
                "Leave issues.json in that directory when it passes tools/evidence.py. Do not start subagents. Do not run git.")
        run.agent(f"r{k}.review", "reviewer", task, workdir=D, schema=REV, need=["issues.json"], images=typeset.pages(D / "pdf" / "pages"))
        bad = run.step(f"r{k}.evidence", lambda: desk.file_issues(R, k, self.info))
        if bad:                                  # the reviewer did not get it through the check: told once what is left, then the round stops
            run.agent(f"r{k}.review.fix", "reviewer", f"Your working directory is {d}: begin every shell command with cd {d} && . issues.json does not pass tools/evidence.py yet:\n"
                      + "\n".join(bad[:30]) + "\nRepair issues.json (exact quotations, existing paper ids, complete fields), run the check until it reports no problems. Open nothing outside that directory. Do not run git.",
                      workdir=D, schema=REV, need=["issues.json"])
            bad = run.step(f"r{k}.evidence.2", lambda: desk.file_issues(R, k, self.info))
            if bad:
                raise StepFailed(f"write: 第 {k} 轮审稿意见两次都没通过引文核对（{len(bad)} 处，如 {bad[0][:120]}）；意见在 {util.rel(D, run.project.root)}/issues.json")
        return self.sizes(f"r{k}.review.count", f"reviews/r{k}/issues.json")

    def decisions(self, k: int) -> int:
        """Entries of the round's decisions.json with do: compute (counted from the file the others will act on)."""
        d = util.jload(self.R / "reviews" / f"r{k}" / "decisions.json")
        d = d.get("decisions") if isinstance(d, dict) else d
        if not isinstance(d, list):
            raise StepFailed(f"write: reviews/r{k}/decisions.json 不是决定列表，无法清点新增计算")
        return sum(isinstance(x, dict) and x.get("do") == "compute" for x in d)

    def decide(self, k: int) -> dict:
        go, run, used = self.go, self.run, self.used
        left, last = max(0, self.CAP - used["computes"]), k >= self.CONTENT
        need = [f"reviews/r{k}/decisions.json"]
        t = go(f"r{k}.decide", "planner", f"Content round {k} of {self.CONTENT}: reviews/r{k}/issues.json and reviews/r{k}/check.json. Decide every large and medium issue and write reviews/r{k}/decisions.json, as your role file says. "
               f"New computations still allowed for this paper: {left}. "
               + ("The outline is changed only where an issue touches it; it is not rewritten as a whole again. " if used["rewrites"] else
                  "The outline is changed only where an issue touches it; rewriting it as a whole is allowed once, and only if the results overturn a main conclusion. ")
               + ("This is the last round on content: what can be settled neither by telling it differently nor by leaving it out goes to reviews/open.md for the corresponding author, not into the paper. " if last else "")
               + "Then change plan/ accordingly and add the decided computations to plan/requests.json.", TRI, need=need)
        n = run.step(f"r{k}.decide.count", lambda: self.decisions(k))
        for a in (1, 2):
            if n <= left:
                break
            t = go(f"r{k}.decide.again{a}", "planner", f"reviews/r{k}/decisions.json has {n} entries with do: compute; {left} are allowed. "
                   + (f"Keep the {left} that carry the story and settle" if left else "Settle")
                   + " the others by retell or drop. Correct decisions.json, plan/requests.json and the plan.", TRI, need=need)
            n = run.step(f"r{k}.decide.count{a}", lambda: self.decisions(k))
        if run.params.get("pause_decisions"):
            run.gate(f"decisions.r{k}", title=f"第 {k} 轮内容修改的决定：{self.R.name}",
                     question="规划者对每条审稿意见做了决定（换个讲法 retell / 新增计算 compute / 放弃论断 drop / 留给通讯作者 open）。看过（可直接改 decisions.json）后选 continue 继续。",
                     options=["continue"], files=[util.rel(self.R / f"reviews/r{k}/decisions.json", run.project.root)],
                     detail=f"本轮新增计算 {n} 项，本篇还可用 {left} 项。")
            n = run.step(f"r{k}.decide.final", lambda: self.decisions(k))       # the user may have edited the file at the gate
        if n > left:
            raise StepFailed(f"write: 第 {k} 轮规划者要求 {n} 项新增计算，只允许 {left} 项（参数 computes={self.CAP}，已用 {used['computes']}）")
        used["computes"] += n
        if t.get("whole_outline"):
            if used["rewrites"]:
                run.log(f"{self.R.name} round {k}: the outline was rewritten as a whole a second time, against the rule")
            used["rewrites"] += 1
        run.log(f"{self.R.name} round {k}: retell {t['retell']}, compute {n}, drop {t['drop']}, open {t['open']}; computations used {used['computes']}/{self.CAP}, outline rewritten {used['rewrites']}")
        return {**{x: t[x] for x in ("retell", "drop", "open")}, "compute": n, "derivation": bool(t.get("derivation")), "figures": bool(t.get("figures"))}

    def apply(self, k: int, t: dict) -> None:
        go = self.go
        what = f"Content round {k}: the planner's decisions are in reviews/r{k}/decisions.json, the plan shows what changed at the top of plan/outline.md. "
        fixed = "The plan is not reopened in this round: if it comes out otherwise than the decisions expect, record what and how much in results/surprises.md, say so in your reply, and go on."
        none = lambda: {"plan_is_wrong": False}  # noqa: E731
        r = self.run.parallel([
            (lambda: go(f"r{k}.analyst", "analyst", f"{what}Do the {t['compute']} computation(s) decided there (entries with do: compute), and no others. {fixed}")) if t["compute"] else none,
            (lambda: go(f"r{k}.theorist", "theorist", f"{what}Correct or complete the theory where the decisions ask for it. {fixed}")) if t["derivation"] else none,
        ])
        if any(x.get("plan_is_wrong") for x in r):
            go(f"r{k}.settle", "planner", f"Computations or derivation of round {k} came out otherwise than expected: results/surprises.md. Fit the claims to them: tell it as it is, or give the claim up; ask for nothing new. Update decisions.json and the plan, then empty surprises.md into plan/history.md.")
        if t["figures"] or t["compute"]:
            go(f"r{k}.illustrator", "illustrator", f"{what}Redo the figures and tables this concerns.")
        go(f"r{k}.writer", "writer", f"{what}Theory, results and figures are up to date. Revise the paper as decided and write reviews/r{k}/answers.md. Then typeset, look at all pages, run lint.py and gap.py.",
           need=[f"reviews/r{k}/answers.md"], images=self.pages())

    def content(self) -> None:
        run = self.run
        for k in range(1, self.CONTENT + 1):
            self.mark(**{"from": "content"}, k=k)
            self.build(f"r{k}.build")
            r, _ = run.parallel([lambda: self.review(k),
                                 lambda: self.go(f"r{k}.check", "checker", f"Check the paper as it is now (content round {k}); write reviews/r{k}/check.json.", REV,
                                                 need=[f"reviews/r{k}/check.json"], images=self.pages())])
            c = self.sizes(f"r{k}.check.count", f"reviews/r{k}/check.json")
            run.log(f"{self.R.name} round {k}: review {r['large']}/{r['medium']}, check {c['large']}/{c['medium']}/{c['small']} (large/medium[/small])")
            row = {"k": k, "review": r, "check": c}
            self.hist["content"].append(row)
            if r["large"] + r["medium"] + c["large"] + c["medium"] == 0:
                if c["small"]:
                    self.go(f"r{k}.writer", "writer", f"The check of round {k} found only small points: reviews/r{k}/check.json. Correct them with as little change as possible, then typeset.", images=self.pages())
                break
            t = self.decide(k)
            row["decided"] = t
            self.mark(**{"from": "apply"}, k=k, compute=t["compute"], derivation=int(t["derivation"]), figures=int(t["figures"]))
            self.apply(k, t)

    # Rounds on how it reads. Readers have printed papers of the journal next to the manuscript; the writer changes text only.
    def reader(self, j: int, i: int, d: dict) -> list[str]:
        run, D = self.run, Path(d["desk"])
        p = D.as_posix()
        run.agent(f"p{j}.reader{i}", "reader", f"Your desk is laid out in {p}. That is your working directory: begin every shell command with cd {p} && , read TASK.md there and carry it out completely. "
                  "Open nothing else in the project. Do not start subagents. Do not run git.", workdir=D, schema=READ, need=["found.json"], images=typeset.pages(D / "ours" / "pages"))
        bad = run.step(f"p{j}.check{i}", lambda: desk.file_reader(self.R, j, i))
        if bad:
            run.agent(f"p{j}.reader{i}.fix", "reader", f"Your working directory is {p}: begin every shell command with cd {p} && . found.json does not pass the check yet:\n" + "\n".join(bad[:20])
                      + "\nRepair found.json (quotations word for word from ours/text.txt) and run the check named in TASK.md until it reports no problems. Open nothing else. Do not run git.",
                      workdir=D, schema=READ, need=["found.json"])
            bad = run.step(f"p{j}.check{i}.2", lambda: desk.file_reader(self.R, j, i))
        return bad

    def polish(self) -> None:
        run = self.run
        for j in range(1, self.POLISH + 1):
            self.mark(**{"from": "polish"}, k=j)
            self.build(f"p{j}.build")
            desks = [run.step(f"p{j}.desk{i}", lambda i=i: desk.reader_desk(self.R, j, i, self.READERS, self.info, self.S)) for i in range(1, self.READERS + 1)]
            if j == 1 and self.info["corpus"] and not all(d["pool"] for d in desks):
                run.log("语料里可供通读对照的论文不足（每位读者要三篇未用过的）：读者只凭期刊画像通读")
            bad = run.parallel([lambda i=i, d=d: self.reader(j, i, d) for i, d in enumerate(desks, 1)])
            for i, b in enumerate(bad, 1):
                if b:
                    run.log(f"{self.R.name} reading round {j}: reader {i} is left out, the quotations did not pass the check ({b[0][:100]})")
            m = run.step(f"p{j}.merge", lambda: desk.merge(self.R, j))
            if not m["readers"]:
                raise StepFailed(f"write: 第 {j} 轮通读没有一位读者的意见通过引文核对，无可合并")
            self.hist["polish"].append({"j": j, "points": m["points"], "shared": m["shared"]})
            run.log(f"{self.R.name} reading round {j}: {m['points']} points, {m['shared']} shared")
            if m["shared"] == 0:
                break
            self.go(f"p{j}.writer", "writer", f"Reading round {j} of {self.POLISH}. reviews/p{j}/readers.json holds what the readers named: {m['points']} points, {m['shared']} of them named by more than one reader"
                    + (" (a single reader read: every point counts)" if m["readers"] == 1 else "") + ". "
                    f"Rewrite the passages they point to, shared points first, as your role file says for a reading round, and write reviews/p{j}/answers.md. Then typeset and look at the pages you changed.",
                    need=[f"reviews/p{j}/answers.md"], images=self.pages())

    def finish(self) -> dict:
        go, run = self.go, self.run
        self.mark(**{"from": "finish"})
        go("fin.editor", "editor", "Edit the language of the whole paper.", images=self.pages())
        go("fin.check", "checker", "The language was edited throughout after the last check. Compare the paper with results/ and theory/ again: every value, every claim, every reference to a figure or equation; look also for caveats that were lost. Write reviews/final/check.json.",
           REV, need=["reviews/final/check.json"], images=self.pages())
        c = self.sizes("fin.check.count", "reviews/final/check.json")
        if c["large"] + c["medium"] + c["small"]:
            go("fin.writer", "writer", "Settle the points in reviews/final/check.json with as little change as possible, keeping the voice of the text. Then typeset and look at the pages concerned.", images=self.pages())
        b = run.step("fin.deliver", lambda: {k: v for k, v in typeset.deliver(self.R, self.info["journal"], run.project).items() if k != "messages"})
        run.step("fin.trace", lambda: trace.write(self.R, self.M, self.info, self.hist, self.used, self.CAP, b))
        f = self.R / "state.json"                       # not a memoized mark: a walk that ends here always leaves the paper marked done
        st = util.jload(f, {}) or {}
        if st.get("from") != "done" or st.get("status") != "done":
            st.update({"from": "done"}, status="done", pdf=bool(b["pdf"]), pages=b["pages"], t=util.now(),
                      **{c: max(self.used[c], int(st.get(c) or 0)) for c in ("computes", "rewrites")})
            util.jsave(f, st)
            run.note(**{"from": "done"}, computes=f"{st['computes']}/{self.CAP}")
        if not b["pdf"]:
            run.log(f"没有排出 PDF（{b['why'][:200]}）：交付 final/paper.tex 和 final/BUILD_SKIPPED，装好 LaTeX 后可自行编译 final/source.zip")
        return {"final_check": c, "pdf": bool(b["pdf"]), "pages": b["pages"]}


def run(run) -> dict:
    st = Studio(run)
    st.setup()
    st.plan()
    st.outline_gate()
    st.mark(**{"from": "substance"})
    st.substance()
    st.mark(**{"from": "write"})
    st.write()
    st.content()
    st.polish()
    fin = st.finish()
    run.log(f"write {st.R.name}: far: end")
    return {"name": st.R.name, "paper": util.rel(st.R, run.project.root), "journal": st.info["journal"], "entry": st.entry,
            "content": st.hist["content"], "polish": st.hist["polish"], "used": st.used, "final": fin,
            "open": bool((util.read_text(st.R / "reviews" / "open.md", "") or "").strip()), "degraded": st.info["degraded"]}


__all__ = ["run", "check", "warnings", "Studio", "Paused", "StepFailed"]
