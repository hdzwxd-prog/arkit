"""The writing studio on the real engine with the mock CLI: no network, no LaTeX, no agent CLI.

Covers: full offline run with small bounds, the outline gate (approve / revise with a note), resume after a failure in
the middle of a content round with the computations counter intact, the packer refusing an incomplete final directory,
isolation of the reviewers' and readers' desks, the second entry (a results directory), a corpus of real papers.
"""
import json
import re

import pytest

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")
pytest.importorskip("arkit.config")
pytest.importorskip("arkit.compute")

from arkit import artifacts, engine                         # noqa: E402
from arkit.caps.write import cap, mock, pack                # noqa: E402
from arkit.config import Project                            # noqa: E402

if not hasattr(engine, "Run") or engine.Paused is not cap.Paused:
    pytest.skip("engine stubbed by another test module", allow_module_level=True)

SECRET = "ZEBRA-DEVELOPMENT-NOTE"        # stands in the raw material only; must never reach a desk


def w(p, s):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s if isinstance(s, str) else json.dumps(s, ensure_ascii=False), encoding="utf-8")
    return p


def make_project(tmp, *, scores=True, corpus=0, profile=False):
    root = tmp / "proj"
    w(root / "arkit.toml", "")
    w(root / "domain" / "domain.md", "# Toy domain\n")
    w(root / "domain" / "journals.json", [{"id": "TJ", "name": "Toy Journal", "family": "article"}])
    if profile:
        w(root / "domain" / "profiles" / "TJ" / "profile.md", "# Toy Journal\n\nPapers are short.\n")
    if corpus:
        idx = []
        for n in range(corpus):
            pid = f"TJ{n:02d}"
            w(root / "domain" / "corpus" / "txt" / f"{pid}.txt", "===== PAGE 1 =====\nA simple rule on a toy problem lowers the cost.\n"
              "I. Introduction\nToy problems are useful because every step can be checked by hand. The cost is studied.\n")
            idx.append({"paper_id": pid, "journal": "TJ", "year": 2020, "title": f"Toy problem cost rule {n}", "txt": f"txt/{pid}.txt", "png": f"png/{pid}"})
        w(root / "domain" / "corpus" / "index.json", idx)
    fin = root / "runs" / "p1" / "final"
    w(fin / "summary.json", {"pid": "p1", "title": "Toy problem", "paradigm": "optimize", "primary": {"name": "cost", "better": "lower", "unit": ""},
                             "baseline": {"per_tier": {"0": 1.0}}, "routes": [{"rid": "A", "engine": "mock", "tier": 0, "value": 0.875, "rounds": 3, "stop": "done"}],
                             "best": {"rid": "A", "tier": 0, "value": 0.875, "improvement_rel": 0.125}, "tokens_total": 123456,
                             "claims": [{"id": "c1", "statement": "the cost falls geometrically", "level": "proof", "status": "open", "verdict": "plausible"}],
                             "verdict": "pass", "open_issues": []})
    w(fin / "handoff.md", f"# Handoff\n\n## Result\n\nThe rule lowers the cost by 12.5 percent.\n\n## Cost and tokens\n\n- {SECRET}: 123456 tokens were used\n")
    if scores:
        w(fin / "scores" / "score_t0_A.json", {"primary": {"value": 0.875}, "hash_ok": True})
        w(fin / "scores" / "score_t0_baseline.json", {"primary": {"value": 1.0}, "hash_ok": True})
    w(root / "runs" / "p1" / "routes" / "A" / "STATE.md", "# State\n\nThe rule is x <- (1-a) x.\n")
    w(root / "runs" / "p1" / "routes" / "A" / "claims.json", [{"id": "c1", "statement": "the cost falls geometrically", "level": "proof"}])
    w(root / "problems" / "p1" / "problem.md", "# Toy problem\n\nMinimize x^2.\n")
    return root


def project(root):
    return Project(root, {"roles": {"default": "mock"}})


def real_run(root, name="toy", inputs=None, **params):
    p = {"name": name, "journal": "", "content": 2, "polish": 2, "readers": 2, "computes": 1, "pause_outline": False, **params}
    return engine.Run(project(root), "write", root / ".arkit" / "plans" / "t" / "steps" / "s1",
                      inputs=inputs or {"final": root / "runs" / "p1" / "final", "domain": root / "domain"},
                      outputs={"paper": root / "papers" / name}, params=p, plan="t", step="s1")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("ARKIT_LATEX_ENGINE", "none")
    monkeypatch.delenv("ARKIT_WRITE_MOCK", raising=False)
    monkeypatch.delenv("ARKIT_MOCK_FAULTS", raising=False)


@pytest.fixture
def calls(monkeypatch):
    """Every call that reaches the mock, in order."""
    seen, real = [], mock.respond
    def spy(call):
        seen.append(dict(call))
        return real(call)
    monkeypatch.setattr(mock, "respond", spy)
    return seen


def keys(calls):
    return [c["key"] for c in calls]


def test_full_run_offline(tmp_path, calls):
    root = make_project(tmp_path)
    run = real_run(root)
    assert cap.check(run.project, run.inputs, run.params) == []
    assert cap.warnings(run.project, run.inputs, run.params)            # plain domain pack: says what will be missing
    out = cap.run(run)
    R = root / "papers" / "toy"
    assert artifacts.check("paper", R, run.project) == []
    assert (R / "final" / "paper.tex").is_file() and (R / "final" / "BUILD_SKIPPED").is_file() and (R / "final" / "source.zip").is_file()
    assert json.loads((R / "state.json").read_text(encoding="utf-8"))["from"] == "done"
    # round 1 finds the planted claim and one computation is decided; round 2 finds nothing and ends the phase
    assert [(r["review"]["medium"], r["check"]["medium"]) for r in out["content"]] == [(1, 1), (0, 0)]
    assert out["content"][0]["decided"]["compute"] == 1 and out["used"]["computes"] == 1 and "decided" not in out["content"][1]
    # reading round 1: both readers name the same sentence; round 2: nothing shared, the writer is not called
    assert [(r["points"], r["shared"]) for r in out["polish"]] == [(1, 1), (0, 0)]
    k = keys(calls)
    assert "r1.analyst" in k and "r1.writer" in k and "p1.writer" in k
    assert not {"r2.decide", "r2.writer", "p2.writer", "fin.writer", "r1.theorist"} & set(k)
    assert k.index("plan.review.1") < k.index("sub.analyst.1") < k.index("write.back") < k.index("r1.review") < k.index("p1.reader1") < k.index("fin.editor") < k.index("fin.check")
    tex = (R / "final" / "paper.tex").read_text(encoding="utf-8")
    assert mock.FIXED_CLAIM in tex and mock.WEAK_CLAIM not in tex and mock.WEAK_STYLE not in tex
    trace = (R / "final" / "trace.md").read_text(encoding="utf-8")
    assert "降级运行" in trace and "cost_reduction" in trace and "12.5" in trace and "35–42" in trace
    assert "没有排出 PDF" in trace and "新增计算 1 / 1" in trace
    # a stand-in wrote this paper: the title and the first line of the trace say so, where the user reads
    from arkit.agents.mock import MARK
    assert "\\title{[" + MARK + "]" in tex and trace.splitlines()[0].startswith(MARK)
    # instruction files for all three CLIs, tools with their own configuration, no unfilled slot anywhere
    for f in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", "roles/planner.md", "tools/far.py", "tools/config.json"):
        assert (R / f).is_file(), f
    for f in [*R.glob("*.md"), *(R / "roles").glob("*.md"), *(root / "papers" / "_desk").rglob("*.md")]:
        assert "{{" not in f.read_text(encoding="utf-8"), f
    assert "Toy Journal" in (R / "CLAUDE.md").read_text(encoding="utf-8")


def test_isolation_of_desks(tmp_path, calls):
    root = make_project(tmp_path)
    cap.run(real_run(root))
    M = (root / "papers" / "_material" / "toy").resolve()
    assert (M / "scores.json").is_file() and (M / "claims.json").is_file() and (M / "problem" / "problem.md").is_file()
    # process records are filtered out of the material and kept next to it for the humans
    assert SECRET not in (M / "handoff.md").read_text(encoding="utf-8")
    assert "tokens_total" not in json.loads((M / "summary.json").read_text(encoding="utf-8"))
    assert SECRET in (root / "papers" / "_material" / "toy.internal_only.md").read_text(encoding="utf-8")
    told = {c["role"]: M.as_posix() in c["prompt"] for c in calls}
    assert told == {"planner": True, "analyst": True, "theorist": True, "checker": True, "plan_reviewer": False, "illustrator": False,
                    "writer": False, "editor": False, "reviewer": False, "reader": False}
    desks = sorted((root / "papers" / "_desk").iterdir())
    assert {d.name for d in desks} == {"toy-r1", "toy-r2", "toy-p1-1", "toy-p1-2", "toy-p2-1", "toy-p2-2"}
    for d in desks:
        names = {f.relative_to(d).parts[0] for f in d.rglob("*") if f.is_file()}
        assert not names & {"plan", "results", "theory", "reviews", "roles", "refs", "job.json", "log.md", "state.json"}, (d.name, names)
        for f in d.rglob("*"):
            if f.is_file() and f.suffix in (".md", ".json", ".txt", ".tex"):
                t = f.read_text(encoding="utf-8", errors="replace")
                assert "papers/_material" not in t.replace("\\", "/") and SECRET not in t and M.name + "/scores" not in t, f
    for c in calls:
        if c["role"] in ("reviewer", "reader"):
            assert "papers/_desk/" in c["workdir"].replace("\\", "/") and "papers/_material" not in c["prompt"]


def test_outline_gate_approve_and_revise(tmp_path, calls):
    root = make_project(tmp_path)
    with pytest.raises(engine.Paused):
        cap.run(real_run(root, pause_outline=True))
    R = root / "papers" / "toy"
    assert (R / "plan" / "outline.md").is_file() and not (R / "theory" / "theory.md").exists()
    assert not [k for k in keys(calls) if k.startswith(("sub.", "write."))]            # nothing was paid for before the user agreed
    gid = engine.gates.gate_id("t", "s1", "outline")
    g = json.loads(engine.gates.gate_path(project(root), gid).read_text(encoding="utf-8"))
    assert g["options"] == ["approve", "revise"] and any(f.endswith("plan/story.md") for f in g["files"])
    engine.gates.decide(project(root), gid, "revise", "lead with the bound, not with the algorithm")
    n = len(calls)
    with pytest.raises(engine.Paused):                                                   # revised, and asked again under a new key
        cap.run(real_run(root, pause_outline=True))
    assert keys(calls)[n:] == ["plan.revise.1"] and "lead with the bound" in calls[-1]["prompt"]
    assert (R / "plan" / "outline.md").read_text(encoding="utf-8").startswith("Changed:")
    engine.gates.decide(project(root), engine.gates.gate_id("t", "s1", "outline.2"), "approve")
    out = cap.run(real_run(root, pause_outline=True))
    assert out["final"]["pdf"] is False and artifacts.check("paper", R, project(root)) == []
    assert keys(calls).count("plan.planner.1") == 1 and keys(calls).count("plan.revise.1") == 1


def test_resume_in_the_middle_of_a_content_round(tmp_path, calls, monkeypatch):
    root = make_project(tmp_path)
    faults = w(tmp_path / "faults.json", {"r1.illustrator": ["refused"]})
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    with pytest.raises(engine.StepFailed):
        cap.run(real_run(root, computes=2))
    R = root / "papers" / "toy"
    S = json.loads((R / "state.json").read_text(encoding="utf-8"))
    assert S["from"] == "apply" and S["k"] == 1 and S["computes"] == 1               # decided and counted, the analyst has run, the writer has not
    assert "r1.analyst" in keys(calls) and "r1.writer" not in keys(calls)
    before = keys(calls)
    out = cap.run(real_run(root, computes=2))
    after = keys(calls)[len(before):]
    assert after[:2] == ["r1.illustrator", "r1.writer"] and not set(after) & set(before)   # nobody who had finished was asked again
    assert out["used"]["computes"] == 1 and out["content"][0]["decided"]["compute"] == 1
    assert json.loads((R / "state.json").read_text(encoding="utf-8"))["computes"] == 1
    assert [q["id"] for q in json.loads((R / "plan" / "requests.json").read_text(encoding="utf-8"))] == ["Q1", "Q2"]
    assert artifacts.check("paper", R, project(root)) == []
    n = len(calls)
    cap.run(real_run(root, computes=2))                                                  # a finished paper: nothing is called again
    assert len(calls) == n


def test_packer_refuses_a_final_directory_without_scores(tmp_path, calls):
    root = make_project(tmp_path, scores=False)
    with pytest.raises(pack.PackError, match="score_t<k>_baseline.json"):
        pack.pack_final(root / "runs" / "p1" / "final", root, tmp_path / "m")
    assert not (tmp_path / "m").exists()
    run = real_run(root)
    assert any("scores" in x for x in cap.check(run.project, run.inputs, run.params))
    with pytest.raises(engine.StepFailed, match="写作素材打包失败"):
        cap.run(run)
    assert calls == [] and not (root / "papers" / "toy" / "plan").exists()
    (root / "runs" / "p1" / "final" / "handoff.md").unlink()
    w(root / "runs" / "p1" / "final" / "scores" / "score_t0_baseline.json", {})
    with pytest.raises(pack.PackError, match="handoff.md"):
        pack.pack_final(root / "runs" / "p1" / "final", root, tmp_path / "m")


def test_computation_allowance_and_plan_branches(tmp_path, calls, monkeypatch):
    root = make_project(tmp_path)
    monkeypatch.setenv("ARKIT_WRITE_MOCK", json.dumps({"plan.review.1": {"ok": False}, "plan.review.2": {"ok": False},
                                                       "sub.analyst.1": {"plan_is_wrong": True}, "write.back": {"plan_is_wrong": True}}))
    out = cap.run(real_run(root, computes=0, content=1, polish=1, readers=1))
    k = keys(calls)
    assert [x for x in k if x.startswith("plan.")] == ["plan.planner.1", "plan.review.1", "plan.planner.2", "plan.review.2", "plan.planner.3"]
    assert {"sub.replan.1", "sub.theorist.2", "sub.analyst.2", "write.outline_fix", "write.again"} <= set(k) and "sub.replan.2" not in k
    assert out["used"]["computes"] == 0 and out["content"][0]["decided"] == {"retell": 1, "drop": 0, "open": 1, "compute": 0, "derivation": False, "figures": False}
    # the last round on content: what is not settled goes to the corresponding author, and the trace repeats it
    assert out["open"] and "C1-01" in (root / "papers" / "toy" / "final" / "trace.md").read_text(encoding="utf-8")
    assert "r1.analyst" not in k and "r1.illustrator" not in k and "r1.writer" in k
    assert "p1.reader2" not in k and out["polish"] == [{"j": 1, "points": 1, "shared": 1}]   # a single reader: every point counts


def test_more_computations_than_allowed_stops_the_run(tmp_path, calls, monkeypatch):
    root = make_project(tmp_path)
    real = mock._planner
    def greedy(R, key, task):                           # a planner that ignores the allowance, every time it is asked
        r = real(R, key, task)
        if ".decide" in key:
            f = R / "reviews" / "r1" / "decisions.json"
            f.write_text(json.dumps([{**d, "do": "compute"} for d in json.loads(f.read_text(encoding="utf-8"))]), encoding="utf-8")
        return r
    monkeypatch.setattr(mock, "_planner", greedy)
    with pytest.raises(engine.StepFailed, match="只允许 1 项"):
        cap.run(real_run(root))
    assert [x for x in keys(calls) if "decide" in x] == ["r1.decide", "r1.decide.again1", "r1.decide.again2"]
    assert "r1.analyst" not in keys(calls)


def test_results_entry_with_corpus_and_profile(tmp_path, calls):
    pytest.importorskip("numpy")
    root = make_project(tmp_path, corpus=8, profile=True)
    res = root / "mywork"
    w(res / "README.md", "This directory holds the results of a toy study. " * 8)
    w(res / "data.csv", "case,cost\n1,0.875\n")
    inputs = {"results": res, "domain": root / "domain"}
    run = real_run(root, "own", inputs=inputs, content=1, polish=1)
    assert cap.check(run.project, run.inputs, run.params) == [] and cap.warnings(run.project, run.inputs, run.params) == []
    assert cap.check(run.project, {"domain": root / "domain"}, run.params) and cap.check(run.project, {**inputs, "final": root / "runs" / "p1" / "final"}, run.params)
    out = cap.run(run)
    R = root / "papers" / "own"
    assert out["entry"] == "results" and out["degraded"] == [] and artifacts.check("paper", R, run.project) == []
    assert (root / "papers" / "_material" / "own" / "results" / "data.csv").is_file()
    trace = (R / "final" / "trace.md").read_text(encoding="utf-8")
    assert "自备结果目录" in trace and "降级运行" not in trace
    # each reader had three printed papers of its own, and the record says which
    pools = [set(json.loads((root / "papers" / "_desk" / f"own-p1-{i}" / "tools" / "pool.json").read_text(encoding="utf-8"))) for i in (1, 2)]
    assert all(len(p) >= 3 for p in pools) and not pools[0] & pools[1]
    assert len(json.loads((R / "reviews" / "p1" / "reader1.json").read_text(encoding="utf-8"))["papers"]) == 3
    assert "not measured" in (root / "papers" / "_desk" / "own-r1" / "checks" / "style_gap.txt").read_text(encoding="utf-8")   # 8 papers: no band
    assert (R / "guides" / "profile.md").read_text(encoding="utf-8").startswith("# Toy Journal")


def test_results_directory_needs_a_readme(tmp_path):
    root = make_project(tmp_path)
    w(root / "bare" / "data.csv", "1,2\n")
    with pytest.raises(pack.PackError, match="README.md"):
        pack.pack_results(root / "bare", tmp_path / "m")
    assert cap.check(project(root), {"results": root / "bare", "domain": root / "domain"}, {})


def test_paper_kind_and_card(tmp_path):
    from arkit import caps
    card = caps.discover()["write"]
    assert [o["path"] for o in card["outputs"]] == ["papers/{name}"] and card["gates"][0]["id"] == "outline"
    assert {p["name"]: p["default"] for p in card["params"]}["content"] == 2
    R = tmp_path / "papers" / "x"
    assert artifacts.check("paper", R)
    w(R / "state.json", {"from": "polish"}); w(R / "final" / "paper.tex", "x"); w(R / "final" / "trace.md", "t")
    bad = artifacts.check("paper", R)
    assert len(bad) == 2                                                               # not done, and no reason why there is no PDF
    w(R / "state.json", {"from": "done"}); w(R / "final" / "BUILD_SKIPPED", "no LaTeX")
    assert artifacts.check("paper", R) == []


def test_no_machine_specific_text_in_the_capability():
    from pathlib import Path
    import arkit.caps.write as pkg
    bad = re.compile(r"C:/Users|C:\\\\Users|\.claude/skills", re.I)
    for f in Path(pkg.__file__).parent.rglob("*"):
        if f.is_file() and f.suffix in (".py", ".md", ".json", ".tex", ".bib"):
            m = bad.search(f.read_text(encoding="utf-8", errors="replace"))
            assert not m, (f.name, m.group(0))


# ------------------------------------------------------------------------------------------ findings of the review

def test_material_keeps_no_process_information(tmp_path, monkeypatch):
    """Scores, evidence, route notes and the planned routes go through the filter; bookkeeping files are left out; the
    pack is checked afterwards and refused when something went round the filter."""
    root = make_project(tmp_path)
    fin, rt = root / "runs" / "p1" / "final", root / "runs" / "p1" / "routes" / "A"
    stamp = {"by": "orchestrator", "rid": "A", "round": 2, "accepted": True, "self_reported": 0.875}
    w(fin / "scores" / "score_t0_A.json", {"primary": {"value": 0.875}, "hash_ok": True, "_orch": stamp})
    w(fin / "scores" / "index.json", {"best_per_route": {"A": {"0": {"value": 0.875, "round": 2}}}})
    w(fin / "scores" / "rescoring.jsonl", json.dumps(stamp) + "\n")
    w(fin / "verify_results.json", [{"key": "theory", "claims": [{"id": "c1", "verdict": "confirmed", "round": 3, "note": "read by a subagent"}]}])
    w(fin / "check_numeric.md", "# Numeric check\n\nThe value 0.875 was reproduced.\n- 123456 tokens were spent on it\n")
    w(fin / "table.csv", "round,cost\n1,0.9\n")                                        # data: copied as it is
    w(rt / "STATE.md", "---\nround: 3\nstatus: continue\n---\n# State\n\nThe rule is x <- (1-a) x.\n")
    w(rt / "best" / "score_orch.json", stamp)
    w(rt / "best" / "score.json", {"primary": {"value": 0.875}, "self_reported": True})
    w(rt / "best" / "solution" / "answer.json", {"x": 0.5, "round": 1})                 # the solution itself is not touched
    w(root / "problems" / "p1" / "routes.json", {"routes": [{"rid": "A", "title_zh": "rule", "guidance": "strong", "pair": "D1", "tier": "strong"}]})
    M = tmp_path / "m"
    man = pack.pack_final(fin, root, M)
    assert pack.leaks(M) == []
    files = set(man["files"])
    assert not {"scores/index.json", "scores/rescoring.jsonl", "routes/A/best/score_orch.json", "routes/A/best/score.json"} & files
    assert {"scores/score_t0_A.json", "evidence/table.csv", "routes/A/best/solution/answer.json"} <= files
    assert json.loads((M / "scores" / "score_t0_A.json").read_text(encoding="utf-8")) == {"primary": {"value": 0.875}, "hash_ok": True}
    assert json.loads((M / "scores.json").read_text(encoding="utf-8"))["A"]["tier0"] == {"primary": {"value": 0.875}, "hash_ok": True}
    assert json.loads((M / "evidence" / "verify_results.json").read_text(encoding="utf-8")) == [{"key": "theory", "claims": [{"id": "c1", "verdict": "confirmed"}]}]
    assert "tokens" not in (M / "evidence" / "check_numeric.md").read_text(encoding="utf-8")
    assert (M / "routes" / "A" / "STATE.md").read_text(encoding="utf-8").startswith("# State")
    assert json.loads((M / "problem" / "routes.json").read_text(encoding="utf-8")) == {"routes": [{"rid": "A", "title_zh": "rule"}]}
    assert json.loads((M / "routes" / "A" / "best" / "solution" / "answer.json").read_text(encoding="utf-8")) == {"x": 0.5, "round": 1}
    assert "scores/score_t0_A.json" in man["filtered"] and "routes/A/STATE.md" in man["filtered"]
    internal = (tmp_path / "m.internal_only.md").read_text(encoding="utf-8")
    assert "self_reported" in internal and "round: 3" in internal and "scores/rescoring.jsonl" in internal and "123456 tokens" in internal
    # the check after packing finds what a filter would miss ...
    w(M / "scores" / "score_t0_B.json", {"primary": {"value": 1}, "_orch": stamp})
    w(M / "scores" / "index.json", {})
    w(M / "evidence" / "note.md", "It took 5 tokens.\n")
    bad = "\n".join(pack.leaks(M))
    assert "'_orch'" in bad and "scores/index.json" in bad and "evidence/note.md" in bad
    # ... and a pack whose files went round the filter is not handed to the authors
    monkeypatch.setattr(pack, "_filtered", lambda src, dst, rel, skipped, notes, budget=None: pack._copy(src, dst, skipped))
    with pytest.raises(pack.PackError, match="过程信息"):
        pack.pack_final(fin, root, tmp_path / "m2")
    assert not (tmp_path / "m2").exists() and not (tmp_path / "m2.tmp").exists()


def _tools(tmp, info):
    """A paper's tools/ directory as the studio lays it out, and its gap.py loaded from there."""
    import importlib.util
    import sys
    from arkit.caps.write import paperdir
    d = tmp / "tools"
    paperdir.copy_tools(d, info)
    for n in ("gap", "textfeats", "corpus", "toolcfg"):                                 # the tools import each other by bare name
        sys.modules.pop(n, None)
    spec = importlib.util.spec_from_file_location("gap_under_test", d / "gap.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return d, mod


def _corpus(root, n=16):
    body = ("===== PAGE 1 =====\nA simple rule on a toy problem\nI. Introduction\n"
            + "Toy problems are useful because every step can be checked by hand and the cost is studied in detail. " * 12
            + "The denition of a toy problem is short. The denition is repeated here."
            + "\nThe definition of the cost is given first and the definition of the rule follows it in the same way. " * 6 + "\n")
    idx = []
    for i in range(n):
        pid = f"TJ{i:02d}"
        w(root / "domain" / "corpus" / "txt" / f"{pid}.txt", body)
        idx.append({"paper_id": pid, "journal": "TJ", "year": 2020, "title": f"Toy {i}", "txt": f"txt/{pid}.txt", "png": f"png/{pid}"})
    w(root / "domain" / "corpus" / "index.json", idx)
    return root / "domain" / "corpus"


def test_gap_reads_the_domain_measurement_and_never_writes_there(tmp_path, capsys):
    pytest.importorskip("numpy")
    import os
    from arkit.caps.write import paperdir
    root = make_project(tmp_path)
    corp = _corpus(root)
    d, gap = _tools(tmp_path, paperdir.domain_info(project(root)))
    text = w(tmp_path / "text.txt", (corp / "txt" / "TJ00.txt").read_text(encoding="utf-8"))
    snap = lambda: {f.relative_to(corp).as_posix(): f.read_bytes() for f in corp.rglob("*") if f.is_file()}  # noqa: E731
    # 1. a pack without a measurement: measured by the tool into its own cache, by the domain step's vocabulary rule
    before = snap()
    assert gap.main([str(text)]) == 0 and snap() == before
    cache = d / "gap_cache"
    voc = json.loads((cache / "vocab.json").read_text(encoding="utf-8"))
    assert "the" in voc and "definition" in voc and "denition" not in voc            # three-letter words in, the damaged ligature out
    assert len(json.loads((cache / "real_feats.json").read_text(encoding="utf-8"))["rows"]) == 16
    assert "features outside the 10-90% band" in capsys.readouterr().out
    stamp = (cache / "real_feats.json").stat().st_mtime_ns
    assert gap.main([str(text)]) == 0 and (cache / "real_feats.json").stat().st_mtime_ns == stamp          # reused, not measured again
    feats = pytest.importorskip("arkit.caps.domain.tools.features", reason="the domain capability is not present")
    assert feats.build_vocab(corp, json.loads((corp / "index.json").read_text(encoding="utf-8")))[0] == voc
    # 2. a pack with its own measurement, older than its index: taken as it is, byte for byte, and a new paper is only reported
    rows = json.loads((cache / "real_feats.json").read_text(encoding="utf-8"))["rows"]
    w(corp / "real_feats.json", rows[:15])
    w(corp / "vocab.json", ["only", "these", "words"])
    old = (corp / "index.json").stat().st_mtime - 100
    for f in ("real_feats.json", "vocab.json"):
        os.utime(corp / f, (old, old))
    before = snap()
    capsys.readouterr()
    assert gap.main([str(text)]) == 0 and gap.main(["--make"]) == 0
    out = capsys.readouterr().out
    assert snap() == before and "note: 1 of the 16 papers" in out and "nothing to do" in out
    assert [r["id"] for r in gap.real(gap.C.Corpus(corp))[0]] == [r["id"] for r in rows[:15]]
    # the orchestrator's own measurement for the reviewer's desk goes the same way
    from arkit.caps.write import desk
    R = tmp_path / "paper"
    w(R / "build" / "text.txt", text.read_text(encoding="utf-8"))
    said = desk._gap(R, paperdir.domain_info(project(root)))
    assert snap() == before and said.startswith("note: 1 of the 16 papers") and "features outside" in said


def test_text_tools_without_numpy_and_without_domain_words(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from arkit.caps.write import tools
    src = (tools.HERE / "textfeats.py").read_text(encoding="utf-8")
    assert not re.search(r"guidance|controller|\blaw\b|spacecraft|missile|orbit", src)
    assert "import numpy" not in "\n".join(l for l in src.splitlines() if not l.startswith((" ", "\t")))   # only inside a function
    monkeypatch.setitem(sys.modules, "numpy", None)                                     # numpy is not installed
    monkeypatch.syspath_prepend(str(tools.HERE))
    for n in ("textfeats", "gap", "corpus", "toolcfg"):
        monkeypatch.delitem(sys.modules, n, raising=False)
    mods = {}
    for n in ("textfeats", "gap"):
        spec = importlib.util.spec_from_file_location(f"{n}_nonumpy", tools.HERE / f"{n}.py")
        mods[n] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mods[n])                                                # importing must not need numpy
    with pytest.raises(ImportError, match=r"arkit\[write\]"):
        mods["textfeats"].parse("Some text.\n")
    f = w(tmp_path / "t.txt", "Some text of a paper.\n")
    for call in (lambda: mods["gap"].measure(f), lambda: mods["gap"].make(None)):
        with pytest.raises(SystemExit, match=r"arkit\[write\]"):
            call()


def test_write_and_domain_measure_the_compared_features_alike(tmp_path):
    """Two copies of textfeats.py exist (capabilities do not import each other); the features gap.py compares must not drift."""
    pytest.importorskip("numpy")
    dom = pytest.importorskip("arkit.caps.domain.tools.textfeats", reason="the domain capability is not present")
    from arkit.caps.write import tools
    mine, gap = tools.load("textfeats"), tools.load("gap")
    corp = _corpus(tmp_path)
    f = corp / "txt" / "TJ00.txt"
    mine.use_vocab([]); dom.use_vocab(tmp_path / "none.json")
    a, b = mine.feats(mine.parse(mine.fixlig(mine.load(f))), "")[0], dom.feats(dom.parse(dom.fixlig(dom.load(str(f)))), "")[0]
    same = lambda x, y: x == y or (x != x and y != y)                                 # noqa: E731  (nan equals nan here)
    assert [k for k in gap.NAME if not same(a[k], b[k])] == []


def test_journal_lexicon_and_patterns_reach_the_paper_directory(tmp_path):
    from arkit.caps.write import paperdir
    root = make_project(tmp_path, profile=True)
    prof = root / "domain" / "profiles" / "TJ"
    P = project(root)
    info = paperdir.domain_info(P)
    made = paperdir.create(root / "papers" / "a", P, info, {}, "final", "p1")
    assert made["journal"] == "TJ" and not (root / "papers" / "a" / "guides" / "lexicon").exists()
    assert "guides/lexicon" not in (root / "papers" / "a" / "CLAUDE.md").read_text(encoding="utf-8")
    w(prof / "lexicon" / "skel_intro.md", "# Introductions\n\n- [X] has been studied for [Y].\n")
    w(prof / "lexicon" / "cohesion.md", "# Cohesion\n")
    w(prof / "patterns.json", [{"macro": "method", "fine": "rule and proof", "n": 3}])
    info = paperdir.domain_info(P)
    R = root / "papers" / "b"
    paperdir.create(R, P, info, {}, "final", "p1")
    assert sorted(f.name for f in (R / "guides" / "lexicon").iterdir()) == ["cohesion.md", "skel_intro.md"]
    assert json.loads((R / "guides" / "patterns.json").read_text(encoding="utf-8"))[0]["fine"] == "rule and proof"
    rules = (R / "AGENTS.md").read_text(encoding="utf-8")
    assert "`guides/lexicon/`" in rules and "`guides/patterns.json`" in rules and "{{" not in rules
    (prof / "lexicon" / "cohesion.md").unlink()
    paperdir.create(R, P, paperdir.domain_info(P), {}, "final", "p1")                   # laid out again after a break: renewed, nothing lingers
    assert [f.name for f in (R / "guides" / "lexicon").iterdir()] == ["skel_intro.md"]


def test_state_is_never_rewound_by_a_walk_through_finished_work(tmp_path, calls, monkeypatch):
    from arkit import util
    root = make_project(tmp_path)
    R = root / "papers" / "toy"
    seen, real = [], util.jsave
    def spy(path, obj, *a, **k):
        if str(path).endswith("state.json") and R in type(R)(path).parents:
            seen.append((obj.get("from"), obj.get("k"), obj.get("computes"), obj.get("status")))
        return real(path, obj, *a, **k)
    monkeypatch.setattr(util, "jsave", spy)
    order = ["plan", "substance", "write", "content", "apply", "polish", "finish", "done"]
    faults = w(tmp_path / "faults.json", {"p1.writer": ["refused"]})
    monkeypatch.setenv("ARKIT_MOCK_FAULTS", str(faults))
    with pytest.raises(engine.StepFailed):
        cap.run(real_run(root))
    S = json.loads((R / "state.json").read_text(encoding="utf-8"))
    assert (S["from"], S["k"], S["computes"], S["status"]) == ("polish", 1, 1, "unfinished")
    first = list(seen)
    assert [s[0] for s in first] == ["plan", "substance", "write", "content", "apply", "content", "polish"]
    monkeypatch.delenv("ARKIT_MOCK_FAULTS")
    cap.run(real_run(root))                                                              # walks through all of it again, then goes on
    later = seen[len(first):]
    assert later and all(order.index(s[0]) >= order.index("polish") and s[2] == 1 for s in later), later   # never behind where it stood, counter intact
    assert later[-1] == ("done", 2, 1, "done")
    done = (R / "state.json").read_bytes()
    n = len(seen)
    cap.run(real_run(root))                                                              # a finished paper: the file is not touched at all
    assert len(seen) == n and (R / "state.json").read_bytes() == done
    (R / "state.json").unlink()                                                          # removed by hand: the walk still ends on a paper marked done
    cap.run(real_run(root))
    assert artifacts.check("paper", R, project(root)) == []


def test_text_from_the_source_has_no_latex_comments(tmp_path):
    from arkit.caps.write import typeset
    R = tmp_path / "p"
    w(R / "paper" / "main.tex", "% template remark at the top\n\\documentclass{article}\n\\begin{document}% keep floats below the title\n"
      "  % an indented remark\n\\section{Introduction}\nThe cost falls by 5\\% each step. % TODO(author): check\n"
      "A line break\\\\% and a remark after it\n\\input{sections/more}\n\\end{document}\n")
    w(R / "paper" / "sections" / "more.tex", "The rule holds for A\\&B.% joined\n")
    typeset._from_source(R, "no LaTeX")
    t = (R / "build" / "text.txt").read_text(encoding="utf-8")
    assert "The cost falls by 5% each step." in t and "A&B." in t and "Introduction" in t
    assert not re.search(r"remark|keep floats|TODO|joined", t)
    assert [l for l in t.splitlines() if l.lstrip().startswith("%")] == []
    assert "TODO(author)" in typeset.flatten(R / "paper")                              # the deliverable source keeps its trailing comments


def test_own_results_directory_passes_and_fails_the_plan_check_before_approval(tmp_path):
    """The second entry through `arkit plan check`: a described results directory is accepted as kind `results`; one whose
    README says nothing is refused there, not after approval at run time."""
    plan = pytest.importorskip("arkit.plan")
    root = make_project(tmp_path)
    w(root / "arkit.toml", '[agents.mock]\ncli = "mock"\n[roles]\ndefault = "mock"\n')
    w(root / "results" / "good" / "README.md", "We measured the cost of a toy rule on three cases and found a 12.5 percent reduction. " * 4)
    w(root / "results" / "good" / "data.csv", "case,cost\n1,0.875\n")
    w(root / "results" / "thin" / "README.md", "my results")
    w(root / "results" / "thin" / "data.csv", "1,2\n")
    card = json.loads((plan.caps_dirs()[0] / "write" / "card.json").read_text(encoding="utf-8")) if hasattr(plan, "caps_dirs") else {}
    kinds = {i["name"]: i.get("kind") for i in card.get("inputs", [])}
    assert kinds.get("results") == "results" and artifacts.known("results")              # every input of the card has a registered kind
    assert all(artifacts.known(k) for k in kinds.values())
    assert artifacts.check("results", root / "results" / "good") == [] and "README.md 只有 10 个字" in artifacts.check("results", root / "results" / "thin")[0]
    assert artifacts.check("results", root / "results" / "nowhere") and artifacts.check("results", root / "domain" / "domain.md")
    def checked(name):
        f = w(root / "plans" / f"{name}.json", {"plan_id": name, "goal_zh": "把自备结果写成论文", "steps": [
            {"id": "w", "cap": "write", "inputs": {"results": {"path": f"results/{name}"}, "domain": {"path": "domain"}}, "params": {"name": name}}]})
        return [e["msg_zh"] for e in plan.check(root, f)["errors"] if e.get("step") == "w"]
    good, thin = checked("good"), checked("thin")
    assert not [m for m in good if "results" in m or "README" in m or "未知的产物类型" in m], good
    assert any("README.md 只有 10 个字" in m for m in thin), thin
    run = real_run(root, "good", inputs={"results": root / "results" / "thin", "domain": root / "domain"})
    assert any("README.md 只有 10 个字" in x for x in cap.check(run.project, run.inputs, run.params))   # the capability's own check says it too
