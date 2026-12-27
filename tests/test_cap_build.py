"""Capability build, offline with the mock CLI and the real engine: a toy card becomes a valid frozen package;
the contract gate pauses, takes a revision once, and resumes; an interrupted run continues where it stopped."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")

from arkit.artifacts import problem as P  # noqa: E402
from arkit.caps.build import cap, mock  # noqa: E402
from arkit.engine import Paused, Run, StepFailed, gates  # noqa: E402

CARD_FILE = Path(cap.__file__).with_name("card.json")
CARD = {"card_id": "line", "title": "给几组点各拟合一条直线", "core": "每组点交一条直线，使残差均方根的平均最小。"}


def project(tmp_path: Path, card: dict | None = None) -> Path:
    root = tmp_path / "proj"
    (root / "cards").mkdir(parents=True)
    (root / "domain").mkdir()
    (root / "arkit.toml").write_text('[project]\nname = "demo"\nlanguage = "zh"\n\n[roles]\ndefault = "mock"\n', encoding="utf-8")
    (root / "domain" / "domain.md").write_text("# 领域\n\n曲线拟合的示例领域。\n", encoding="utf-8")
    (root / "domain" / "journals.json").write_text('[{"id": "J1", "name": "Journal of Examples"}]', encoding="utf-8")
    (root / "cards" / "line.json").write_text(json.dumps(card or CARD, ensure_ascii=False), encoding="utf-8")
    return root


def make_run(root: Path, auto=(), **params) -> Run:
    card = json.loads(CARD_FILE.read_text(encoding="utf-8"))
    p = {x["name"]: x["default"] for x in card["params"]}
    p.update(pid="line1", **params)
    return Run(root, "build", root / ".arkit" / "plans" / "t" / "steps" / "b", {"card": root / "cards" / "line.json", "domain": root / "domain"},
               p, {"problem": root / "problems" / "line1"}, plan="t", step="b", card=card, auto_gates=auto)


def gid(key: str = "contract") -> str:
    return gates.gate_id("t", "b", key)


@pytest.fixture
def calls(monkeypatch):
    """Keys of the agent calls that reach the mock, in order."""
    seen, real = [], mock.respond

    def spy(call):
        seen.append(call["key"])
        return real(call)

    monkeypatch.setattr(mock, "respond", spy)
    return seen


def test_card_is_complete_and_honest():
    card = json.loads(CARD_FILE.read_text(encoding="utf-8"))
    for k in ("id", "title_zh", "does_zh", "cannot_zh", "inputs", "outputs", "params", "preconditions_zh", "gates", "roles", "cost", "needs", "resumable"):
        assert k in card, k
    assert card["cost"]["tokens"] is None and "没有实测" in card["cost"]["basis_zh"]
    assert {r["tier"] for r in card["roles"]} <= set(P.TIERS)
    assert card["gates"][0]["id"] == "contract"


def test_prompts_render_without_machine_or_domain_words(tmp_path):
    b = cap.Build(make_run(project(tmp_path)))
    texts = [b.prompt("check"), b.prompt("build", CHECK_JSON="{}", SCORE_MINUTES="2", SCORE_PROCS="8", N_ROUTES="3", TWIN=""),
             b.prompt("attack", BUILD_JSON="{}"), b.prompt("fix", PROBLEMS="- x"), b.prompt("revise", NOTE="n", ATTACK_JSON="{}")]
    for t in texts:
        assert "{{" not in t and "Journal of Examples" in t and "曲线拟合的示例领域" in t
        assert "far: end" in t                       # the parallel-compute rule travels with every prompt
        for here in (Path(sys.executable).as_posix(), str(Path(sys.executable)), tmp_path.as_posix()):
            t = t.replace(here, "HERE")              # paths of this machine are not prompt wording
        for word in ("GNC", "Codex", "claude-", "gpt-"):
            assert word not in t
    assert "{{ x }}" not in cap._clean("{{X}}") and "{{" not in cap._clean("{{X}}")


def test_check_reports_bad_parameters(tmp_path):
    root = project(tmp_path)
    ok = {"pid": "line1", "route_tier": "strong", "reviewer_tier": "standard", "n_routes": 3}
    assert cap.check(None, {"card": root / "cards" / "line.json"}, ok) == []
    bad = cap.check(None, {"card": root / "cards" / "line.json"}, {**ok, "pid": "", "route_tier": "some-model-name", "n_routes": 2})
    assert len(bad) == 3
    (root / "cards" / "line.json").write_text('{"card_id": "line"}', encoding="utf-8")
    assert any("title" in x for x in cap.check(None, {"card": root / "cards" / "line.json"}, ok))


def test_build_offline_to_a_valid_package(tmp_path, calls):
    root = project(tmp_path)
    out = cap.run(make_run(root, auto=("*",)))
    pkg = root / "problems" / "line1"
    assert calls == ["check", "build", "attack"]
    assert out["pid"] == "line1" and out["routes"] == ["R0", "R1", "R2"]
    assert P.check(pkg) == []
    c = P.read_json(pkg / "contract.json")
    # the orchestrator owns ids, budget, tiers and hashes; the agent's model name is gone
    assert c["pid"] == "line1" and c["budget"]["rounds_max"] == 5 and c["budget"]["tokens_per_problem"] == 8000000
    assert c["budget"]["good_enough"]["rel_improvement"] == 0.5          # the one budget field the builder decides
    assert c["budget"]["models"] == {"route": {"tier": "strong"}, "reviewer": {"tier": "standard"}}
    assert "should-be-removed" not in (pkg / "contract.json").read_text(encoding="utf-8")
    assert "should-be-removed" not in (pkg / "routes.json").read_text(encoding="utf-8")
    assert all(r["tier"] == "strong" for r in P.read_json(pkg / "routes.json")["routes"])
    assert c["baseline"]["solution"] == {"0": "baseline/solution", "1": "baseline/solution_t1"}
    assert set(c["package_sha256"]) >= {"eval/score.py", "eval/HASHES.json", "problem.md", "baseline/solution/answer.json"}
    assert not any(k.startswith(("work/", "lit/", ".arkit/")) or k in ("contract.json", "routes.json") for k in c["package_sha256"])
    assert not (pkg / ".arkit").exists() and (pkg / "lit" / "card.json").is_file() and (pkg / "lit" / "survey.md").is_file()
    # the baseline really scores through the frozen evaluator, and a better answer scores better
    r = P.score(pkg, pkg / "baseline" / "solution", 0)
    assert r["ok"] and P.same_value(r["value"], c["baseline"]["per_tier"]["0"])
    good = tmp_path / "good"
    good.mkdir()
    (good / "answer.json").write_text(json.dumps({"i1": {"a": 2.0, "b": 0.0}, "i2": {"a": -1.0, "b": 3.0}, "i3": {"a": 0.5, "b": 1.0}}), encoding="utf-8")
    assert P.score(pkg, good, 0)["value"] < 0.5 * r["value"]
    # a second run changes nothing and calls no agent
    cap.run(make_run(root, auto=("*",)))
    assert calls == ["check", "build", "attack"]


def test_registry_and_executor_accept_the_package(tmp_path):
    arts = pytest.importorskip("arkit.artifacts")
    ex = pytest.importorskip("arkit.engine.executor")
    if not hasattr(arts, "check") or not hasattr(ex, "run_cap"):
        pytest.skip("engine executor not available")
    root = project(tmp_path)
    st = ex.run_cap(root, "build", {"card": "cards/line.json", "domain": "domain"}, {"pid": "line1"}, plan="p1", auto_gates=["*"])
    assert st["status"] == "done", st
    assert arts.check("problem", root / "problems" / "line1") == []


def test_gate_pauses_then_revise_then_approve(tmp_path, calls):
    root = project(tmp_path)
    with pytest.raises(Paused) as e:
        cap.run(make_run(root))
    assert e.value.ref == gid()
    g = json.loads(gates.gate_path(make_run(root).project, gid()).read_text(encoding="utf-8"))
    assert g["status"] == "pending" and g["options"] == ["approve", "revise", "stop"]
    for word in ("问题本质", "主指标", "基线", "层级", "预算", "路线", "越小越好", "R0", "strong"):
        assert word in g["detail"], word
    assert "problems/line1/contract.json" in g["files"]
    assert "package_sha256" not in P.read_json(root / "problems" / "line1" / "contract.json")   # not frozen before approval
    with pytest.raises(Paused):                                                              # still pending: nothing re-runs
        cap.run(make_run(root))
    assert calls == ["check", "build", "attack"]

    gates.decide(make_run(root).project, gid(), "revise")
    with pytest.raises(StepFailed, match="--note"):                                           # a revision needs its note
        cap.run(make_run(root))
    gates.decide(make_run(root).project, gid(), "revise", "把基线的失败方式写得更具体")
    with pytest.raises(Paused) as e:
        cap.run(make_run(root))
    assert e.value.ref == gid("contract.r1")
    assert calls == ["check", "build", "attack", "revise", "attack.r1"]                       # attacked again after the change
    g2 = json.loads(gates.gate_path(make_run(root).project, gid("contract.r1")).read_text(encoding="utf-8"))
    assert g2["options"] == ["approve", "stop"]                                               # the loop goes back once only
    assert "把基线的失败方式写得更具体" in (root / "problems" / "line1" / "design.md").read_text(encoding="utf-8")

    gates.decide(make_run(root).project, gid("contract.r1"), "approve")
    out = cap.run(make_run(root))
    assert out["pid"] == "line1" and P.check(root / "problems" / "line1") == []
    assert calls == ["check", "build", "attack", "revise", "attack.r1"]


def test_gate_stop_leaves_the_package_unfrozen(tmp_path):
    root = project(tmp_path)
    with pytest.raises(Paused):
        cap.run(make_run(root))
    gates.decide(make_run(root).project, gid(), "stop")
    with pytest.raises(StepFailed, match="停止"):
        cap.run(make_run(root))
    assert any("package_sha256" in x for x in P.check(root / "problems" / "line1"))


def test_check_stop_ends_the_build(tmp_path, calls):
    root = project(tmp_path, {**CARD, "mock": {"stop": True}})
    with pytest.raises(StepFailed, match="不做这道题"):
        cap.run(make_run(root, auto=("*",)))
    assert calls == ["check"]


def test_audit_catches_a_wrong_baseline_number_and_has_it_repaired(tmp_path, calls):
    root = project(tmp_path, {**CARD, "mock": {"bad_baseline": True}})
    cap.run(make_run(root, auto=("*",)))
    assert calls == ["check", "build", "attack", "fix.0"]
    pkg = root / "problems" / "line1"
    c = P.read_json(pkg / "contract.json")
    assert P.same_value(P.score(pkg, pkg / "baseline" / "solution", 0)["value"], c["baseline"]["per_tier"]["0"])
    assert P.check(pkg) == []


def test_audit_fails_when_the_repair_does_not_help(tmp_path, monkeypatch):
    root = project(tmp_path, {**CARD, "mock": {"bad_baseline": True}})
    monkeypatch.setattr(mock, "_fix", lambda call, pkg: mock._reply(call, {"changed": []}))
    with pytest.raises(StepFailed, match="修过一次"):
        cap.run(make_run(root, auto=("*",)))


def test_attacker_not_ready_offers_no_approve(tmp_path, calls):
    root = project(tmp_path, {**CARD, "mock": {"not_ready": True}})
    with pytest.raises(Paused):
        cap.run(make_run(root))
    g = json.loads(gates.gate_path(make_run(root).project, gid()).read_text(encoding="utf-8"))
    assert g["options"] == ["revise", "stop"] and "还不能开赛" in g["detail"]
    gates.decide(make_run(root).project, gid(), "revise", "先把基线核完")
    with pytest.raises(Paused):
        cap.run(make_run(root))
    assert calls[-2:] == ["revise", "attack.r1"]


def test_resume_after_interruption(tmp_path, monkeypatch):
    root = project(tmp_path)
    seen, real, state = [], mock.respond, {"die": True}

    def flaky(call):
        seen.append(call["key"])
        if call["key"] == "attack" and state.pop("die", False):
            raise KeyboardInterrupt            # the orchestrator process is killed in the middle of the attack
        return real(call)

    monkeypatch.setattr(mock, "respond", flaky)
    with pytest.raises(KeyboardInterrupt):
        cap.run(make_run(root, auto=("*",)))
    assert seen == ["check", "build", "attack"]
    out = cap.run(make_run(root, auto=("*",)))  # a new Run object, as after a restart
    assert seen == ["check", "build", "attack", "attack"]       # finished calls are not repeated
    assert out["pid"] == "line1" and P.check(root / "problems" / "line1") == []


def test_checker_rejects_tampering(tmp_path):
    root = project(tmp_path)
    cap.run(make_run(root, auto=("*",)))
    pkg = root / "problems" / "line1"
    score = pkg / "eval" / "score.py"
    original = score.read_bytes()
    score.write_bytes(original + b"\n# changed after the freeze\n")
    assert any("哈希不一致" in x for x in P.check(pkg))
    score.write_bytes(original.replace(b"\n", b"\r\n"))           # a CRLF checkout is the same package
    assert P.check(pkg) == []
    score.write_bytes(original)
    (pkg / "eval" / "extra.py").write_text("x = 1\n", encoding="utf-8")   # an unlisted module could be imported
    assert any("不在清单里" in x for x in P.check(pkg))
    (pkg / "eval" / "extra.py").unlink()
    (pkg / "eval" / "__pycache__").mkdir()
    (pkg / "eval" / "__pycache__" / "_common.cpython-311.pyc").write_bytes(b"forged")
    assert any("字节码" in x for x in P.check(pkg))
    shutil_rm(pkg / "eval" / "__pycache__")
    c = P.read_json(pkg / "contract.json")
    c["baseline"]["per_tier"]["0"] *= 0.9                           # a nicer baseline number than the evaluator gives
    P.write_json(pkg / "contract.json", c)
    assert any("复评" in x for x in P.check(pkg))
    c["budget"]["models"]["route"] = {"tier": "strong", "model": "some-model"}
    P.write_json(pkg / "contract.json", c)
    assert any("模型名" in x for x in P.check(pkg))


def test_evaluator_template_gates_on_hashes_and_ignores_forged_bytecode(tmp_path):
    root = project(tmp_path)
    cap.run(make_run(root, auto=("*",)))
    pkg = root / "problems" / "line1"
    # the checker also accepts the sibling toy package when it is installed (hand-built, narrower conventions)
    toy = Path(P.__file__).resolve().parents[1] / "examples" / "toy" / "problems" / "toy"
    if toy.is_dir():
        assert P.check(toy) == []
    (pkg / "eval" / "scen_tier0.json").write_text('{"instances": []}', encoding="utf-8")
    r = P.score(pkg, pkg / "baseline" / "solution", 0)
    assert not r["ok"] and r["rc"] == 2 and "hash_ok" in r["why"]


def shutil_rm(p: Path) -> None:
    import shutil
    shutil.rmtree(p)


def test_base_prompt_gives_no_orders_of_the_source_project(tmp_path):
    text = cap.Build(make_run(project(tmp_path))).base()
    assert "Do not run git commands" in text
    for word in ("the lead", "project lead", "commits", "other topics"):       # there is no lead and maybe no git repository
        assert word not in text, word


@pytest.mark.parametrize("plan_cap,want,phrase", [
    (6_000_000, 6_000_000, "超过计划总预算 6,000,000，已按计划总预算封顶"),
    (20_000_000, 8_000_000, "计划总预算是 20,000,000"),
    (0, 8_000_000, "计划没有设总预算")])
def test_contract_token_cap_never_exceeds_the_plan_budget_and_the_gate_says_where_it_comes_from(tmp_path, plan_cap, want, phrase):
    root = project(tmp_path)
    r = make_run(root)
    r.budget = {"tokens_max": plan_cap}                    # what the executor passes from the approved plan
    with pytest.raises(Paused):
        cap.run(r)
    b = P.read_json(root / "problems" / "line1" / "contract.json")["budget"]
    assert b["tokens_per_problem"] == want and b["tokens_per_round"] <= want
    assert b["tokens_per_problem_basis"] == {"param": 8_000_000, "plan_tokens_max": plan_cap or None}
    g = json.loads(gates.gate_path(make_run(root).project, gid()).read_text(encoding="utf-8"))
    assert f"有效 token 上限 {want:,}" in g["detail"] and phrase in g["detail"] and "tokens_per_problem" in g["detail"]
    gates.decide(make_run(root).project, gid(), "approve")
    r = make_run(root)
    r.budget = {"tokens_max": plan_cap}
    cap.run(r)
    assert P.check(root / "problems" / "line1") == []


def test_declared_baseline_solution_cannot_leave_the_package(tmp_path):
    pkg, out = tmp_path / "pkg", tmp_path / "outside"
    (pkg / "baseline" / "solution").mkdir(parents=True)
    out.mkdir()
    c = {"tiers": [{"tier": 0}, {"tier": 1}], "baseline": {"solution": {"0": "../outside", "1": "baseline/solution"}}}
    assert P.baseline_solutions(pkg, c) == {0: pkg / "baseline" / "solution", 1: pkg / "baseline" / "solution"}
