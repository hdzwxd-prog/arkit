"""Capability finalize, offline with the mock CLI and the real engine, on a tiny race fixture built here:
numbers come from the score files and a summary that changes one is rejected; claim verdicts are capped by the
recorded checks; an interrupted run continues where it stopped."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")

from arkit.agents.mock import MockStatus  # noqa: E402
from arkit.artifacts import final as F  # noqa: E402
from arkit.artifacts import problem as P  # noqa: E402
from arkit.caps.build import cap as build_cap  # noqa: E402
from arkit.caps.finalize import cap, mock  # noqa: E402
from arkit.engine import Run, StepFailed  # noqa: E402

CARD_FILE = Path(cap.__file__).with_name("card.json")
XS = [0.0, 1.0, 2.0, 3.0, 4.0]


def lsq(ys):
    mx, my = sum(XS) / len(XS), sum(ys) / len(ys)
    a = sum((x - mx) * (y - my) for x, y in zip(XS, ys)) / sum((x - mx) ** 2 for x in XS)
    return {"a": a, "b": my - a * mx}


def write(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")


def orch_score(pkg: Path, race: Path, rid: str, tier: int, sol: Path) -> float:
    r = P.score(pkg, sol, tier)
    assert r["ok"], r["why"]
    write(race / "scores" / f"score_t{tier}_{rid}.json", {**r["data"], "_orch": {"by": "orchestrator", "rid": rid, "tier": tier}})
    return r["value"]


@pytest.fixture(scope="module")
def template(tmp_path_factory) -> Path:
    """A project with a frozen package (made by the build capability's mock) and a finished race on it:
    R0 a little better than the baseline, R1 least squares (best), R2 scored on the easier tier 1 only."""
    root = tmp_path_factory.mktemp("fin") / "proj"
    (root / "cards").mkdir(parents=True)
    (root / "domain").mkdir()
    write(root / "arkit.toml", '[project]\nname = "demo"\nlanguage = "zh"\n\n[roles]\ndefault = "mock"\n')
    write(root / "domain" / "domain.md", "# 领域\n\n曲线拟合的示例领域。\n")
    write(root / "cards" / "line.json", {"card_id": "line", "title": "拟合直线", "core": "每组点交一条直线。"})
    bc = json.loads(Path(build_cap.__file__).with_name("card.json").read_text(encoding="utf-8"))
    bp = {x["name"]: x["default"] for x in bc["params"]} | {"pid": "line1"}
    build_cap.run(Run(root, "build", root / ".arkit" / "plans" / "b" / "steps" / "b", {"card": root / "cards" / "line.json"}, bp,
                      {"problem": root / "problems" / "line1"}, plan="b", step="b", card=bc, auto_gates=("*",)))
    pkg, race = root / "problems" / "line1", root / "runs" / "line1"
    inst = {k: {i["id"]: i["ys"] for i in P.read_json(pkg / "eval" / f"scen_tier{k}.json")["instances"]} for k in (0, 1)}
    answers = {"R0": (0, {i: {"a": 0.3, "b": sum(ys) / len(ys) - 0.6} for i, ys in inst[0].items()}),
               "R1": (0, {i: lsq(ys) for i, ys in inst[0].items()}),
               "R2": (1, {i: lsq(ys) for i, ys in inst[1].items()})}
    claims = {"R0": [{"id": "C1", "statement": "加一个固定斜率不会比常数直线差", "level": "L1", "status": "numerically_checked"}],
              "R1": [{"id": "C1", "statement": "最小二乘直线使残差均方根最小", "level": "L3", "status": "derived", "assumptions": "x 不全相同"},
                     {"id": "C2", "statement": "最优斜率总是正的", "level": "L1", "status": "refuted"},
                     {"id": "X1", "statement": "残差之和为零", "level": "L2", "status": "derived"}],
              "R2": []}
    state = {"pid": "line1", "routes": {}, "_finished": True}
    for rid, (tier, ans) in answers.items():
        rd = race / "routes" / rid
        write(rd / "best" / "solution" / "answer.json", ans)
        write(rd / "STATE.md", f"# {rid}\n\nstatus: done\n")
        write(rd / "journal.jsonl", '{"round": 1}\n')
        write(rd / "claims.json", claims[rid])
        write(rd / "patches.json", [])
        v = orch_score(pkg, race, rid, tier, rd / "best" / "solution")
        state["routes"][rid] = {"st": "done", "round": 2, "why": "智能体宣布完成", "engine": "default", "orch_score": v, "orch_tier": tier,
                                "hist": [{"round": 1, "score": v, "tier": tier}, {"round": 2, "score": v, "tier": tier}]}
    for k, d in ((0, "solution"), (1, "solution_t1")):
        orch_score(pkg, race, "baseline", k, pkg / "baseline" / d)
    write(race / "state.json", state)
    write(race / "tokens.jsonl", "")
    shutil.rmtree(root / ".arkit", ignore_errors=True)
    return root


@pytest.fixture
def root(template, tmp_path) -> Path:
    dst = tmp_path / "proj"
    shutil.copytree(template, dst)
    return dst


def make_run(root: Path, **params) -> Run:
    card = json.loads(CARD_FILE.read_text(encoding="utf-8"))
    p = {x["name"]: x["default"] for x in card["params"]} | params
    return Run(root, "finalize", root / ".arkit" / "plans" / "t" / "steps" / "f", {"race": root / "runs" / "line1"}, p,
               {"final": root / "runs" / "line1" / "final"}, plan="t", step="f", card=card)


def hooks(root: Path, **kv) -> None:
    write(root / "runs" / "line1" / "mock_finalize.json", kv)


@pytest.fixture
def calls(monkeypatch):
    seen, real = [], mock.respond

    def spy(call):
        seen.append(call["key"])
        return real(call)

    monkeypatch.setattr(mock, "respond", spy)
    return seen


def summary(root: Path) -> dict:
    return json.loads((root / "runs" / "line1" / "final" / "summary.json").read_text(encoding="utf-8"))


def verdicts(s: dict) -> dict:
    return {f"{c['route']}/{c['id']}": c["verdict"] for c in s["claims"]}


def score_value(root: Path, name: str) -> float:
    return json.loads((root / "runs" / "line1" / "scores" / name).read_text(encoding="utf-8"))["primary"]["value"]


# ---------------------------------------------------------------- pure rules

def test_number_rules():
    assert F.route_score({1: 0.5, 0: None}) == (1, 0.5) and F.route_score({0: 2.0, 1: 0.5}) == (0, 2.0) and F.route_score({}) == (None, None)
    assert F.improvement(0.5, 1.0, "lower") == 0.5 and F.improvement(0.5, 1.0, "higher") == -0.5
    assert F.improvement(1.5, -1.0, "higher") == 2.5 and F.improvement(1.0, 0.0, "lower") is None
    rows = [{"rid": "A", "tier": 1, "value": 0.1}, {"rid": "B", "tier": 0, "value": 3.0}, {"rid": "C", "tier": 0, "value": 2.0}, {"rid": "D", "tier": None, "value": None}]
    assert F.pick_best(rows, {"0": 4.0}, "lower") == {"rid": "C", "tier": 0, "value": 2.0, "improvement_rel": 0.5}   # tier 1 does not beat tier 0
    assert F.pick_best(rows, {"0": 4.0}, "higher")["rid"] == "B"
    assert F.pick_best(rows[3:], {}, "lower")["rid"] is None


def test_verdict_ceilings():
    ok = {"id": "C1", "counterexample": "pass", "bound_vs_experiment": "n/a", "proof_read": "sound", "blind": {"verdict": "agrees"}}
    assert F.ceiling(ok) == "confirmed" and F.capped("confirmed", ok) == "confirmed" and F.capped("plausible", ok) == "plausible"
    assert F.ceiling({**ok, "blind": {"verdict": "not_run"}}) == "plausible"         # no blind re-derivation: at most plausible
    assert F.ceiling({**ok, "blind": {"verdict": "gap_found"}}) == "plausible"
    assert F.ceiling({**ok, "blind": {"verdict": "disagrees"}}) == "gap"
    assert F.ceiling({**ok, "counterexample": "not_run"}) == "plausible"
    assert F.ceiling({**ok, "proof_read": "gap"}) == "gap"
    assert F.ceiling({**ok, "counterexample": "fail"}) == "refuted" and F.capped("confirmed", {**ok, "counterexample": "fail"}) == "refuted"
    num = {"id": "BEST", "counterexample": "n/a", "bound_vs_experiment": "n/a", "proof_read": "n/a"}
    assert F.capped("confirmed", num) == "reproduced" and F.capped("gap", num) == "gap"     # a re-score is not a proof
    assert F.ceiling(None) == "not_checked" and F.capped("confirmed", None) == "not_checked" and F.capped("nonsense", ok) == "confirmed"


def test_card_is_complete_and_honest():
    card = json.loads(CARD_FILE.read_text(encoding="utf-8"))
    for k in ("id", "title_zh", "does_zh", "cannot_zh", "inputs", "outputs", "params", "preconditions_zh", "gates", "roles", "cost", "needs", "resumable"):
        assert k in card, k
    assert card["cost"]["tokens"] is None and "没有实测" in card["cost"]["basis_zh"]
    assert {r["role"] for r in card["roles"]} == {"triage", "verify", "blind", "synth", "critic"}


def test_prompts_render_without_machine_words(root):
    f = cap.Finalize(make_run(root))
    texts = [f.render("triage", N_CLUSTERS="up to 3", COVERAGE="x"), f.render("numeric"), f.render("blind", LABEL="R1/C1", PACKET="{{NOT_A_SLOT}} p"),
             f.common("brief")]
    for name in ("synth", "synth_fix", "critic", "verify"):
        assert "{{COMMON}}" in (Path(cap.__file__).parent / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    for t in texts:
        assert "{{" not in t
        t = t.replace(Path(f.py).as_posix(), "PY").replace(root.as_posix(), "ROOT")   # paths of this machine are not prompt wording
        for word in ("GNC", "Codex", "C:/Python", "claude-", "gpt-"):
            assert word not in t
    assert "far: end" in texts[0] and "not_run" in texts[0] and "曲线拟合的示例领域" in texts[0]
    assert " -I " in texts[0]


# ---------------------------------------------------------------- the whole capability

def test_finalize_offline(root, calls):
    out = cap.run(make_run(root))
    fin = root / "runs" / "line1" / "final"
    assert F.check(fin) == []
    assert sorted(calls) == sorted(["triage", "verify.theory", "verify.numeric", "blind.theory.0.R0_C1", "blind.theory.1.R1_C1", "synth", "critic"])
    s = summary(root)
    assert list(s) == list(F.SUMMARY_KEYS)
    # every number is the orchestrator's score file, not anybody's report
    v0, v1, v2, b0, b1 = (score_value(root, n) for n in ("score_t0_R0.json", "score_t0_R1.json", "score_t1_R2.json", "score_t0_baseline.json", "score_t1_baseline.json"))
    assert s["baseline"] == {"per_tier": {"0": b0, "1": b1}}
    assert [(r["rid"], r["tier"], r["value"], r["rounds"], r["stop"], r["engine"]) for r in s["routes"]] == \
        [("R0", 0, v0, 2, "智能体宣布完成", "default"), ("R1", 0, v1, 2, "智能体宣布完成", "default"), ("R2", 1, v2, 2, "智能体宣布完成", "default")]
    assert s["best"] == {"rid": "R1", "tier": 0, "value": v1, "improvement_rel": (b0 - v1) / b0} and v1 < v0 < b0
    assert s["primary"] == {"name": "mean_rms_residual", "better": "lower", "unit": ""} and s["pid"] == "line1" and s["verdict"] == "pass"
    assert s["title"] == "最小二乘直线把残差降到基线的一半以下"
    assert verdicts(s) == {"R0/C1": "confirmed", "R1/C1": "confirmed", "R1/C2": "refuted", "R1/X1": "not_checked",
                           "R0/BEST": "reproduced", "R1/BEST": "reproduced", "R2/BEST": "reproduced"}
    c1 = next(c for c in s["claims"] if c["route"] == "R1" and c["id"] == "C1")
    assert c1["checks"] == {"counterexample": "pass", "bound_vs_experiment": "n/a", "proof_read": "sound", "blind": "agrees"}
    assert c1["level"] == "L3" and c1["status"] == "derived" and c1["kind"] == "structural"
    assert any("R1/X1" in x for x in s["open_issues"]) and "示例题：算例很少，结论不代表一般情形" in s["open_issues"]
    # files: scores copied verbatim, the blind verdicts on disk (written by the program), no packet text kept
    for f in (root / "runs" / "line1" / "scores").glob("score_t*.json"):
        assert (fin / "scores" / f.name).read_bytes() == f.read_bytes()
    vr = json.loads((fin / "verify_results.json").read_text(encoding="utf-8"))
    assert [r["key"] for r in vr] == ["theory", "numeric"] and "blind_packet" not in json.dumps(vr)
    assert F.verify_rows(vr)[("R1", "C1")]["blind"] == {"verdict": "agrees", "key_point": "re-derived the stationary point"}
    assert F.verify_rows(vr)[("R1", "C2")]["blind"]["verdict"] == "not_run"
    rs = json.loads((fin / "check_numeric_data" / "rescore.json").read_text(encoding="utf-8"))
    assert all(x["agree"] for x in rs["routes"].values()) and set(rs["routes"]) == {"R0", "R1", "R2"}
    assert set(rs["baseline"]) == {"0", "1"} and all(x["agree"] and x["action"] == "copied" for x in rs["files"])   # the baseline is re-scored too
    assert not (fin / "scores" / "rejected").exists()
    h = (fin / "handoff.md").read_text(encoding="utf-8")
    assert cap.MARK in h and "不要声称" in h and "R1/C2（refuted）" in h and "R1/X1" in h and "审校记录" in h
    from arkit.agents.mock import MARK as MOCK_MARK
    assert MOCK_MARK in h.split(cap.MARK)[0]               # written by the stand-in: the hand-over says so up front
    assert (fin / "check_theory.md").is_file() and (fin / "check_numeric.md").is_file() and not (fin / ".arkit").exists()
    assert out["verdict"] == "pass" and out["best"]["rid"] == "R1" and out["claims"]["not_checked"] == 1
    # the referee works in an empty directory and sees nothing but the packet
    for d in (root / ".arkit" / "plans" / "t" / "steps" / "f" / "blind").iterdir():
        assert {p.name for p in d.iterdir()} <= {".arkit", "MOCK_RUN.txt"}     # its reply file and the mock label only
    cap.run(make_run(root))                                # a second run calls nobody
    assert len(calls) == 7


def test_executor_and_registry_accept_the_result(root):
    arts = pytest.importorskip("arkit.artifacts")
    ex = pytest.importorskip("arkit.engine.executor")
    if not hasattr(arts, "check") or not hasattr(ex, "run_cap"):
        pytest.skip("engine executor not available")
    st = ex.run_cap(root, "finalize", {"race": "runs/line1"}, {}, plan="p1")
    assert st["status"] == "done", st
    assert arts.check("final", root / "runs" / "line1" / "final") == []


def test_summary_with_a_changed_number_is_rejected(root, calls):
    hooks(root, synth_bad_number="always")
    with pytest.raises(StepFailed, match="拒收") as e:
        cap.run(make_run(root))
    assert "best.value" in str(e.value) and "routes[R0].value" in str(e.value)
    assert calls[-2:] == ["synth", "synth.fix"] and "critic" not in calls       # nothing downstream sees the bad file


def test_synthesizer_gets_one_chance_to_put_numbers_back(root, calls):
    hooks(root, synth_bad_number="once")
    cap.run(make_run(root))
    assert calls[-3:] == ["synth", "synth.fix", "critic"]
    s = summary(root)
    assert s["best"]["value"] == score_value(root, "score_t0_R1.json") and s["routes"][0]["value"] == score_value(root, "score_t0_R0.json")
    assert F.check(root / "runs" / "line1" / "final") == []


def test_checker_rejects_hand_edits(root):
    cap.run(make_run(root))
    fin = root / "runs" / "line1" / "final"
    good = summary(root)

    def problems(edit) -> list[str]:
        s = json.loads(json.dumps(good))
        edit(s)
        write(fin / "summary.json", s)
        return F.check(fin)

    assert problems(lambda s: None) == []
    assert any("routes[R1]" in x for x in problems(lambda s: s["routes"][1].update(value=s["routes"][1]["value"] * 0.9)))
    assert any("best.rid" in x for x in problems(lambda s: s["best"].update(rid="R0")))
    assert any("improvement_rel" in x for x in problems(lambda s: s["best"].update(improvement_rel=0.99)))
    assert any("baseline" in x for x in problems(lambda s: s["baseline"]["per_tier"].update({"0": 1.0})))
    assert any("R2" in x for x in problems(lambda s: s["routes"][2].update(tier=0)))                # a tier-1 score passed off as tier 0
    assert any("上限" in x for x in problems(lambda s: [c.update(verdict="confirmed") for c in s["claims"] if c["id"] == "X1"]))
    assert any("上限" in x for x in problems(lambda s: [c.update(verdict="confirmed") for c in s["claims"] if c["id"] == "BEST"]))
    assert any("格式之外" in x for x in problems(lambda s: s.update(headline="great")))
    assert any("缺字段" in x for x in problems(lambda s: s.pop("open_issues")))
    assert any("verdict" in x for x in problems(lambda s: s.update(verdict="excellent")))
    write(fin / "summary.json", good)
    (fin / "scores" / "score_t0_R1.json").unlink()                                                  # a number without its score file
    assert any("R1" in x for x in F.check(fin))


@pytest.mark.parametrize("how", ["bad_number", "upgrade", "drop_claim", "break_json"])
def test_critic_cannot_change_numbers_or_raise_verdicts(root, how):
    hooks(root, critic=how)
    out = cap.run(make_run(root))
    fin = root / "runs" / "line1" / "final"
    s = summary(root)
    assert F.check(fin) == []
    assert s["baseline"]["per_tier"]["0"] == score_value(root, "score_t0_baseline.json")
    assert verdicts(s) == {"R0/C1": "confirmed", "R1/C1": "confirmed", "R1/C2": "refuted", "R1/X1": "not_checked",
                           "R0/BEST": "reproduced", "R1/BEST": "reproduced", "R2/BEST": "reproduced"}
    assert out["program_fixes"] and "[程序]" in (fin / "handoff.md").read_text(encoding="utf-8")   # every program fix is logged
    if how == "bad_number":
        assert s["title"].endswith("（审校）")                                                      # the critic's wording survives


@pytest.mark.parametrize("blind,want", [("gap_found", "plausible"), ("disagrees", "gap")])
def test_blind_verdict_caps_the_claim(root, blind, want):
    hooks(root, blind=blind)
    cap.run(make_run(root))
    s = summary(root)
    assert verdicts(s)["R1/C1"] == want and verdicts(s)["R0/C1"] == want
    assert F.check(root / "runs" / "line1" / "final") == []


def test_blind_referee_that_fails_means_not_run_and_at_most_plausible(root, monkeypatch):
    real = mock.respond

    def no_blind(call):
        if call["key"].startswith("blind."):
            raise MockStatus("error", "referee crashed")
        return real(call)

    monkeypatch.setattr(mock, "respond", no_blind)
    cap.run(make_run(root))
    s = summary(root)
    assert verdicts(s)["R1/C1"] == "plausible"
    vr = json.loads((root / "runs" / "line1" / "final" / "verify_results.json").read_text(encoding="utf-8"))
    assert F.verify_rows(vr)[("R1", "C1")]["blind"] == {"verdict": "not_run", "key_point": "agent failed"}
    assert any("盲审" in x and "R1/C1" in x for x in s["open_issues"])


def test_failed_check_cluster_leaves_claims_unchecked_and_verdict_partial(root, monkeypatch):
    real = mock.respond

    def no_theory(call):
        if call["key"] == "verify.theory":
            raise MockStatus("error", "checker crashed")
        return real(call)

    monkeypatch.setattr(mock, "respond", no_theory)
    cap.run(make_run(root))
    s = summary(root)
    assert s["verdict"] == "partial" and verdicts(s)["R1/C1"] == "not_checked" and verdicts(s)["R1/BEST"] == "reproduced"
    assert any("theory" in x for x in s["open_issues"])
    assert F.check(root / "runs" / "line1" / "final") == []


def test_finalize_checks_not_done_are_reported(root):
    hooks(root, skip_finalize_check=True)
    cap.run(make_run(root))
    assert any("定稿检查没有做" in x and "换一组点重算" in x for x in summary(root)["open_issues"])


def test_no_improvement_is_a_fail(root):
    race, pkg = root / "runs" / "line1", root / "problems" / "line1"
    for f in (race / "scores").glob("score_t*_R*.json"):
        f.unlink()
    for rid in ("R0", "R1"):       # both routes hand in exactly the baseline
        shutil.rmtree(race / "routes" / rid / "best" / "solution")
        shutil.copytree(pkg / "baseline" / "solution", race / "routes" / rid / "best" / "solution")
        orch_score(pkg, race, rid, 0, race / "routes" / rid / "best" / "solution")
    cap.run(make_run(root))
    s = summary(root)
    assert s["verdict"] == "fail" and s["best"]["improvement_rel"] == 0 and s["routes"][2]["value"] is None
    assert any("R2" in x for x in s["open_issues"]) and any("噪声" in x for x in s["open_issues"])
    assert F.check(race / "final") == []


def forge(root: Path, name: str, value: float, **orch) -> Path:
    """What a route session can do: overwrite a file in runs/<pid>/scores/ (the orchestrator mark is kept)."""
    f = root / "runs" / "line1" / "scores" / name
    d = json.loads((f if f.is_file() else f.with_name("score_t0_R1.json")).read_text(encoding="utf-8"))
    d["primary"]["value"] = value
    d["_orch"].update(orch)
    write(f, d)
    return f


def test_forged_route_score_is_replaced_by_the_program_rescore(root):
    true0, true1 = score_value(root, "score_t0_R0.json"), score_value(root, "score_t0_R1.json")
    forge(root, "score_t0_R0.json", true1 * 0.1)             # R0 makes itself the best with one file write
    cap.run(make_run(root))
    s, fin = summary(root), root / "runs" / "line1" / "final"
    assert s["routes"][0]["value"] == true0 and s["best"] == {"rid": "R1", "tier": 0, "value": true1,
                                                              "improvement_rel": F.improvement(true1, s["baseline"]["per_tier"]["0"], "lower")}
    assert s["verdict"] == "partial" and any("score_t0_R0.json" in x and "采用程序重评的值" in x for x in s["open_issues"])
    d = json.loads((fin / "scores" / "score_t0_R0.json").read_text(encoding="utf-8"))
    assert d["primary"]["value"] == true0 and d["_orch"]["rescored_by"] == "finalize" and d["_orch"]["replaces"] == true1 * 0.1
    assert score_value(root, "score_t0_R0.json") == true1 * 0.1     # the race's own file is not touched ...
    assert json.loads((fin / "scores" / "rejected" / "score_t0_R0.json").read_text(encoding="utf-8"))["primary"]["value"] == true1 * 0.1
    rs = json.loads((fin / "check_numeric_data" / "rescore.json").read_text(encoding="utf-8"))
    assert rs["routes"]["R0"]["action"] == "replaced" and rs["routes"]["R0"]["agree"] is False and rs["routes"]["R1"]["action"] == "copied"
    assert "0.0115633" not in (fin / "handoff.md").read_text(encoding="utf-8").split(cap.MARK)[1]
    assert F.check(fin) == []
    s["verdict"] = "pass"                                           # ... and a final holding a replaced score never passes
    write(fin / "summary.json", s)
    assert any("不能是 pass" in x for x in F.check(fin))


def test_forged_baseline_is_replaced_by_the_package_rescore(root):
    true_b = score_value(root, "score_t0_baseline.json")
    honest = F.improvement(score_value(root, "score_t0_R1.json"), true_b, "lower")
    forge(root, "score_t0_baseline.json", true_b * 3)         # a worse baseline inflates every improvement
    cap.run(make_run(root))
    s, fin = summary(root), root / "runs" / "line1" / "final"
    assert s["baseline"]["per_tier"]["0"] == true_b and s["best"]["improvement_rel"] == honest
    assert s["verdict"] == "partial" and any("score_t0_baseline.json" in x and "基线解" in x for x in s["open_issues"])
    assert F.check(fin) == []
    assert "基线：tier 0 = " + f"{true_b:.6g}" in (fin / "handoff.md").read_text(encoding="utf-8")


def test_deleted_baseline_file_is_put_back_from_the_package(root):
    true_b = score_value(root, "score_t0_baseline.json")
    (root / "runs" / "line1" / "scores" / "score_t0_baseline.json").unlink()
    cap.run(make_run(root))
    s = summary(root)
    assert s["baseline"]["per_tier"]["0"] == true_b and s["verdict"] == "partial"
    assert any("缺评分文件 score_t0_baseline.json" in x for x in s["open_issues"])


def test_score_files_that_are_not_a_route_or_have_no_solution_are_dropped(root):
    race = root / "runs" / "line1"
    forge(root, "score_t0_R1x.json", 1e-6, rid="R1x")         # an invented route
    forge(root, "score_t0_R2.json", 1e-6, rid="R2")           # a tier-0 score with no tier-0 solution of R2 behind it
    shutil.rmtree(race / "routes" / "R2" / "best" / "solution")
    d = json.loads((race / "scores" / "score_t0_R0.json").read_text(encoding="utf-8"))
    d.pop("_orch")                                             # true number, but not the orchestrator's file
    write(race / "scores" / "score_t0_R0.json", d)
    cap.run(make_run(root))
    s, fin = summary(root), race / "final"
    assert [r["rid"] for r in s["routes"]] == ["R0", "R1", "R2"] and s["best"]["rid"] == "R1" and s["verdict"] == "partial"
    assert s["routes"][2]["value"] is None and s["routes"][0]["value"] == d["primary"]["value"]
    assert sorted(p.name for p in (fin / "scores").glob("score_t*_R*.json")) == ["score_t0_R0.json", "score_t0_R1.json"]
    assert sorted(p.name for p in (fin / "scores" / "rejected").iterdir()) == ["score_t0_R0.json", "score_t0_R1x.json", "score_t0_R2.json", "score_t1_R2.json"]
    issues = "\n".join(s["open_issues"])
    assert "不是这场竞赛的路线" in issues and "找不到它对应的解目录" in issues and "没有编排器的标记" in issues
    assert F.check(fin) == []


def test_all_route_scores_unreproducible_fails_loudly(root):
    for rid in ("R0", "R1", "R2"):
        shutil.rmtree(root / "runs" / "line1" / "routes" / rid / "best" / "solution")
    with pytest.raises(StepFailed, match="没有一份路线评分文件能被程序采用"):
        cap.run(make_run(root))


def test_rescore_off_is_never_a_pass(root):
    cap.run(make_run(root, rescore=False))
    s = summary(root)
    assert s["verdict"] == "partial" and any("没有做程序重评" in x for x in s["open_issues"])
    assert not (root / "runs" / "line1" / "final" / "check_numeric_data" / "rescore.json").exists()


def test_checker_compares_final_scores_with_the_race(root):
    cap.run(make_run(root))
    race = root / "runs" / "line1"
    fin, good = race / "final", summary(root)
    assert F.check(fin) == []
    # the copied score and the summary altered together: consistent inside final/, not with the orchestrator's file
    f = fin / "scores" / "score_t0_R1.json"
    orig = f.read_text(encoding="utf-8")
    d, s = json.loads(orig), json.loads(json.dumps(good))
    d["primary"]["value"] = s["routes"][1]["value"] = s["best"]["value"] = 0.0123
    s["best"]["improvement_rel"] = F.improvement(0.0123, s["baseline"]["per_tier"]["0"], "lower")
    write(f, d)
    write(fin / "summary.json", s)
    assert any("score_t0_R1.json" in x and "不一致" in x for x in F.check(fin))
    d["_orch"]["rescored_by"] = "finalize"                    # passing it off as a re-score does not give a pass either
    write(f, d)
    assert any("不能是 pass" in x for x in F.check(fin))
    d = json.loads(orig)
    d.pop("_orch")
    write(f, d)
    write(fin / "summary.json", good)
    assert any("不是编排器写的评分文件" in x for x in F.check(fin))
    write(f, orig)
    assert F.check(fin) == []
    write(fin / "scores" / "score_t1_R1.json", orig)            # a score file the race never wrote
    assert any("score_t1_R1.json" in x and "没有对应" in x for x in F.check(fin))


def test_preconditions_and_changed_package(root):
    race = root / "runs" / "line1"
    assert cap.check(make_run(root).project, {"race": race}, {}) == []
    st = json.loads((race / "state.json").read_text(encoding="utf-8"))
    st["routes"]["R2"]["st"] = "idle"
    write(race / "state.json", st)
    assert any("R2" in x for x in cap.check(make_run(root).project, {"race": race}, {}))
    st["routes"]["R2"]["st"] = "done"
    write(race / "state.json", st)
    moved = root / "elsewhere"
    shutil.move(str(race / "scores"), str(moved))
    assert len(cap.check(make_run(root).project, {"race": race}, {})) == 2
    shutil.move(str(moved), str(race / "scores"))
    ev = root / "problems" / "line1" / "eval" / "score.py"
    ev.write_text(ev.read_text(encoding="utf-8") + "\n# edited after the freeze\n", encoding="utf-8")
    with pytest.raises(StepFailed, match="冻结时不一致"):
        cap.run(make_run(root))


def test_resume_after_interruption(root, monkeypatch):
    seen, real, die = [], mock.respond, {"blind.theory.1.R1_C1", "synth"}

    def flaky(call):
        seen.append(call["key"])
        if call["key"] in die:
            die.discard(call["key"])
            raise KeyboardInterrupt            # the orchestrator process is killed in the middle of this call
        return real(call)

    monkeypatch.setattr(mock, "respond", flaky)
    with pytest.raises(KeyboardInterrupt):
        cap.run(make_run(root))                # dies during the blind stage
    with pytest.raises(KeyboardInterrupt):
        cap.run(make_run(root))                # dies again while synthesizing
    out = cap.run(make_run(root))
    for k in ("triage", "verify.theory", "verify.numeric", "blind.theory.0.R0_C1", "critic"):
        assert seen.count(k) == 1, k           # finished calls are never repeated
    assert seen.count("blind.theory.1.R1_C1") == 2 and seen.count("synth") == 2
    assert out["verdict"] == "pass" and F.check(root / "runs" / "line1" / "final") == []
    assert verdicts(summary(root))["R1/C1"] == "confirmed"


@pytest.mark.parametrize("status", ["auth", "denied", "transient", "killed"])
def test_checker_that_could_not_run_stops_the_step_and_is_retried(root, monkeypatch, status):
    """A verifier or referee that failed for a reason outside itself is not "not checked": the step fails, and the
    resumed run calls it again."""
    seen, real, down = [], mock.respond, {"on": True}

    def flaky(call):
        seen.append(call["key"])
        if down["on"] and call["key"] in ("verify.theory", "blind.theory.1.R1_C1"):
            raise MockStatus(status, "not available")
        return real(call)

    monkeypatch.setattr(mock, "respond", flaky)
    monkeypatch.setattr("arkit.engine.stage.SLEEP", lambda s: None)
    r = make_run(root)
    if status == "transient":
        from arkit.engine import stage
        r.policy = stage.Policy(transient_max=1)
    with pytest.raises(StepFailed) as e:
        cap.run(r)
    assert e.value.status == status and not (root / "runs" / "line1" / "final" / "summary.json").exists()
    down["on"] = False
    out = cap.run(make_run(root))
    assert seen.count("verify.numeric") == 1 and seen.count("verify.theory") >= 2 and "blind.theory.1.R1_C1" in seen
    s = summary(root)
    assert out["verdict"] == s["verdict"] == "pass" and verdicts(s)["R1/C1"] == "confirmed"


def test_failed_check_is_tried_again_on_a_later_run_and_the_summary_follows(root, monkeypatch):
    seen, real, broken = [], mock.respond, {"on": True}

    def flaky(call):
        seen.append(call["key"])
        if broken["on"] and call["key"] == "verify.theory":
            raise MockStatus("error", "checker crashed")
        return real(call)

    monkeypatch.setattr(mock, "respond", flaky)
    out = cap.run(make_run(root))
    assert out["verdict"] == "partial" and verdicts(summary(root))["R1/C1"] == "not_checked"
    n = len(seen)
    cap.run(make_run(root))                                    # still broken: only the failed checker is called again
    assert set(seen[n:]) == {"verify.theory"} and summary(root)["verdict"] == "partial"
    broken["on"] = False
    out = cap.run(make_run(root))                              # it works now: everything after it is redone on the new record
    s = summary(root)
    assert out["verdict"] == s["verdict"] == "pass" and verdicts(s)["R1/C1"] == "confirmed"
    assert not any("theory" in x for x in s["open_issues"]) and F.check(root / "runs" / "line1" / "final") == []
    assert seen.count("triage") == 1 and seen.count("verify.numeric") == 1 and seen.count("synth") == 1 and seen.count("critic") == 1
    assert [k for k in seen if k.startswith("synth.")] and [k for k in seen if k.startswith("critic.")]   # the first, tagged pass


@pytest.mark.parametrize("at", ["synth", "critic"])
def test_summary_cut_short_by_a_kill_is_restored_before_the_agent_resumes(root, monkeypatch, at):
    """The worker dies right after an agent opened summary.json for writing: the file is empty on resume."""
    real, die = mock.respond, {"on": True}
    f = root / "runs" / "line1" / "final" / "summary.json"

    def killed(call):
        if die["on"] and call["key"] == at:
            die["on"] = False
            f.write_text("", encoding="utf-8")
            raise KeyboardInterrupt
        return real(call)

    monkeypatch.setattr(mock, "respond", killed)
    with pytest.raises(KeyboardInterrupt):
        cap.run(make_run(root))
    assert f.read_text(encoding="utf-8") == ""
    out = cap.run(make_run(root))
    s = summary(root)
    assert out["verdict"] == "pass" and s["title"] == "最小二乘直线把残差降到基线的一半以下" and F.check(f.parent) == []
    assert s["best"]["value"] == score_value(root, "score_t0_R1.json") and verdicts(s)["R1/C1"] == "confirmed"
    assert out["program_fixes"] == []                           # restored before the agent ran, not repaired after it
