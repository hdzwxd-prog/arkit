"""Capability `repro`, offline: the real engine drives the five stages with the mock CLI. Covers a full run, the
isolation boxes, grader disagreement (lower grade), incomplete grading, resume after the repro stage, the attempt
policy, the frozen target and the knowledge-base isolation check and merge."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

engine = pytest.importorskip("arkit.engine")
pytest.importorskip("arkit.agents.mock")

from arkit import artifacts  # noqa: E402
from arkit.artifacts import kb as AK  # noqa: E402
from arkit.artifacts import repro as AR  # noqa: E402
from arkit.caps.repro import cap, mock  # noqa: E402
from arkit.config import Project  # noqa: E402

PAPER = "\f".join(f"Page {i}. A toy paper on closed-loop control with a steady-state error table and a gain "
                  f"sweep figure. {'Filler sentence for length. ' * 6}" for i in range(1, 4))


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / "arkit.toml").write_text('[project]\nname = "t"\n[roles]\ndefault = "mock"\n', encoding="utf-8")
    (tmp_path / "papers").mkdir()
    (tmp_path / "papers" / "p1.txt").write_text(PAPER, encoding="utf-8")
    (tmp_path / "domain").mkdir()
    (tmp_path / "domain" / "domain.md").write_text("# Toy control\n\n本领域研究玩具闭环控制系统的稳态误差与增益整定。\n",
                                                   encoding="utf-8")
    monkeypatch.delenv("ARKIT_MOCK_REPRO", raising=False)
    monkeypatch.delenv("ARKIT_MOCK_FAULTS", raising=False)
    mock._CALLS.clear()
    return tmp_path


def go(root: Path, monkeypatch, pid="p1", cfg=None, **params):
    monkeypatch.setenv("ARKIT_MOCK_REPRO", json.dumps(cfg or {}))
    state = engine.run_cap(root, "repro", {"domain": "domain"},
                           {"paper": "papers/p1.txt", "paper_id": pid, **params}, plan=f"plan_{pid}")
    return state["steps"]["repro"]


def stages(root: Path, pid="p1") -> Path:
    return root / ".arkit" / "plans" / f"plan_{pid}" / "steps" / "repro" / "stages"


def calls(root: Path, role: str, pid="p1") -> int:
    return mock._CALLS.get((str(stages(root, pid) / role), role), 0)


def jl(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def test_full_run_offline(proj, monkeypatch):
    rec = go(proj, monkeypatch)
    assert rec["state"] == "done", rec
    out = proj / "repro" / "p1"
    for name in ("target.md", "meta.json", "README.md", "result.json", "grade.json", "lessons.json", "status.json",
                 "code/run.py", "out/metrics.json", "figs/compare_T1.png", "grades/audit.json",
                 "grades/skeptic.json", "kb_candidates/review.json", "kb_candidates/cards/mock-control.md"):
        assert (out / name).is_file(), name
    assert artifacts.check("repro", out, Project(proj)) == []
    g = jl(out / "grade.json")
    assert g["grades"] == {"audit": "A", "skeptic": "B"} and g["consensus"] == "B" and g["complete"]
    assert g["target_sha256"] == AR.sha256(out / "target.md")
    assert jl(out / "status.json")["state"] == "done"
    assert rec["summary"]["grade"] == "B"
    assert not (proj / "domain" / "kb").exists()          # harvest=false never touches the domain pack
    # every stage ran once, in its own box, with all three instruction files and no unfilled slot
    for s in cap.STAGES:
        assert calls(proj, s) == 1
        box = stages(proj) / s
        assert jl(box / "attempts.json")["final"] == "done"
        for f in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", "roles/requirements.md", f"roles/{s}.md"):
            assert "{{" not in (box / f).read_text(encoding="utf-8"), f
    from arkit import compute
    req = (stages(proj) / "repro" / "roles" / "requirements.md").read_text(encoding="utf-8")
    assert compute.rule_text(Project(proj)).strip()[:80] in req     # the one compute rule, not a private copy


def test_isolation_boxes(proj, monkeypatch):
    assert go(proj, monkeypatch, harvest=True)["state"] == "done"     # p1 creates a knowledge base
    assert go(proj, monkeypatch, pid="p2")["state"] == "done"         # p2 runs with it
    st = stages(proj, "p2")
    names = lambda s: {p.name for p in (st / s / "inputs").iterdir()}  # noqa: E731
    assert "kbtags.md" in names("target") and not {"kb", "repro", "target.md"} & names("target")
    assert "mock-control" in (st / "target" / "inputs" / "kbtags.md").read_text(encoding="utf-8")
    assert (st / "repro" / "inputs" / "kb" / "kb" / "cards" / "mock-control.md").is_file()
    assert not (st / "repro" / "inputs" / "kb" / "kb" / "ledger.jsonl").exists()
    for lens in AR.LENSES:
        seen = names(lens)
        assert {"repro", "target.md", "kb_used"} <= seen and "kb" not in seen
        assert not any(n.startswith("grade") for n in seen)           # no sight of the other grader
        assert not list((st / lens / "inputs" / "kb_used").iterdir())  # the executor declared no card as used
    assert {"grade_audit", "grade_skeptic", "kb", "repro"} <= names("harvest")
    # graders worked on copies: the promoted reproduction equals what the executor delivered
    assert (proj / "repro" / "p2" / "README.md").read_bytes() == (st / "repro" / "outputs" / "README.md").read_bytes()


@pytest.mark.parametrize("audit,skeptic,want", [("A", "C", "C"), ("D", "A", "D"), ("B", "B", "B"), ("C", "B", "C")])
def test_disagreement_takes_lower_grade(proj, monkeypatch, audit, skeptic, want):
    rec = go(proj, monkeypatch, cfg={"grades": {"audit": audit, "skeptic": skeptic}, "self": "A"})
    assert rec["state"] == "done", rec
    g = jl(proj / "repro" / "p1" / "grade.json")
    assert g["consensus"] == want == g["grade"] and g["complete"]
    assert any("不一致" in f for f in g["flags"]) == (audit != skeptic)
    assert any("自评 A 高于共识" in f for f in g["flags"])
    assert artifacts.check("repro", proj / "repro" / "p1") == []


def test_consensus_rule():
    assert AR.consensus({"audit": "A", "skeptic": "B"})["consensus"] == "B"
    one = AR.consensus({"audit": "B", "skeptic": None})
    assert one["consensus"] == "B" and not one["complete"] and one["status"] == "incomplete"
    assert AR.consensus({"audit": "x", "skeptic": 3})["consensus"] is None
    assert AR.consensus({"audit": "A", "skeptic": "A"}, substitute=True)["consensus"] == "B"
    r = AR.consensus({"audit": "B", "skeptic": "B"}, regrade={"grade": "C", "reason": "user"})
    assert r["grade"] == "C" and r["consensus"] == "B"


def test_refused_grader_leaves_incomplete_grade(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"status": {"skeptic": ["refused"]}})
    assert rec["state"] == "done", rec
    g = jl(proj / "repro" / "p1" / "grade.json")
    assert g["grade"] == "A" and not g["complete"] and g["invalid"] == ["skeptic"]
    assert jl(stages(proj) / "skeptic" / "attempts.json")["final"] == "blocked"
    assert calls(proj, "skeptic") == 1                               # a refusal is final: no second try
    assert not (proj / "repro" / "p1" / "grades" / "skeptic.json").exists()


def test_resume_after_repro_stage(proj, monkeypatch):
    # the graders hit a login problem: the step stops, nothing is final
    rec = go(proj, monkeypatch, cfg={"status": {"audit": ["auth"], "skeptic": ["auth"]}})
    assert rec["state"] == "failed", rec
    out = proj / "repro" / "p1"
    assert (out / "README.md").is_file() and not (out / "grade.json").exists()
    sha = AR.sha256(out / "target.md")
    assert (calls(proj, "target"), calls(proj, "repro")) == (1, 1)
    rec = go(proj, monkeypatch)
    assert rec["state"] == "done", rec
    assert (calls(proj, "target"), calls(proj, "repro")) == (1, 1)    # neither was asked again
    assert AR.sha256(out / "target.md") == sha
    assert jl(out / "grade.json")["consensus"] == "B"
    assert jl(stages(proj) / "repro" / "attempts.json")["n"] == 1


def test_interrupted_and_incomplete_attempts(proj, monkeypatch):
    # repro: cut off once, then ends normally without files, then delivers; harvest: request too large once
    rec = go(proj, monkeypatch, cfg={"status": {"repro": ["killed"], "harvest": ["too_large"]}, "skip": {"repro": 1}})
    assert rec["state"] == "done", rec
    log = jl(stages(proj) / "repro" / "attempts.json")
    assert [r["kind"] for r in log["runs"]] == ["main", "followup_default", "followup_default"]
    assert (log["cut"], log["tries"], log["final"]) == (1, 1, "done")
    assert [r["kind"] for r in jl(stages(proj) / "harvest" / "attempts.json")["runs"]] == ["main", "toobig"]


def test_hard_wall_then_fresh_wrapup(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"status": {"repro": ["timeout"]}, "skip": {"repro": 1}})
    assert rec["state"] == "done", rec
    log = jl(stages(proj) / "repro" / "attempts.json")
    assert [r["kind"] for r in log["runs"]] == ["main", "followup_wrapup", "followup_fresh"]


def test_refused_reproduction_is_final(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"status": {"repro": ["refused"]}})
    assert rec["state"] == "failed"
    out = proj / "repro" / "p1"
    assert jl(out / "status.json")["state"] == "not_reproduced" and (out / "target.md").is_file()
    assert go(proj, monkeypatch)["state"] == "failed"                 # not retried, not handed to someone else
    assert calls(proj, "repro") == 1 and calls(proj, "audit") == 0


def test_gives_up_after_tries(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"skip": {"target": 99}})
    assert rec["state"] == "failed" and calls(proj, "target") == cap.TRIES + 1
    assert jl(stages(proj) / "target" / "attempts.json")["final"] == "failed"
    assert not (proj / "repro" / "p1" / "target.md").exists()


def test_existing_target_is_frozen(proj, monkeypatch):
    out = proj / "repro" / "p1"
    out.mkdir(parents=True)
    mine = mock.TARGET_MD + "\n（人工预注册）\n"
    (out / "target.md").write_text(mine, encoding="utf-8")
    (out / "meta.json").write_text(json.dumps({"tags": [], "targets": ["T1"], "feasibility": "B"}), encoding="utf-8")
    assert go(proj, monkeypatch)["state"] == "done"
    assert calls(proj, "target") == 0 and (out / "target.md").read_text(encoding="utf-8") == mine


def test_lesson_with_target_number_is_rejected(proj, monkeypatch):
    forbidden = AK.target_numbers(mock.TARGET_MD, "p1")
    assert {"0.4213", "3.75"} <= forbidden and "10" not in forbidden and "1" not in forbidden
    leak = {"statement": "误差应为 0.42130 左右", "evidence": "x.json"}
    assert any("隔离规则" in r for r in AK.lesson_problems(leak, forbidden, "p1"))
    assert AK.lesson_problems({"statement": "至少扫 5 个点，容差 10%", "evidence": "x.json"}, forbidden, "p1") == []
    assert AK.lesson_problems({"statement": "没有证据"}, forbidden, "p1")

    assert go(proj, monkeypatch, harvest=True)["state"] == "done"
    out, kb = proj / "repro" / "p1", proj / "domain" / "kb"
    review = jl(out / "kb_candidates" / "review.json")["lessons"]
    assert [r["accepted"] for r in review] == [True, False, True]
    assert any("0.4213" in x for x in review[1]["reasons"])
    card = (kb / "cards" / "mock-control.md").read_text(encoding="utf-8")
    assert "0.4213" not in card and card.count("<!-- arkit:item p1#") == 2
    assert "来源" in card and "repro/p1" in card and "待验证" in card
    assert "0.4213" not in (out / "kb_candidates" / "cards" / "mock-control.md").read_text(encoding="utf-8")
    assert "cards/mock-control" in (kb / "INDEX.md").read_text(encoding="utf-8")
    assert artifacts.check("kb", kb, Project(proj)) == []
    row = jl(kb / "ledger.jsonl")
    assert row["id"] == "p1" and row["consensus"] == "B" and row["n_lessons"] == 3
    # merging again adds nothing; a leak slipped in by hand is caught by `arkit check kb`
    c = cap.Ctx(engine.Run(proj, "repro", stages(proj).parent, {"domain": proj / "domain"},
                           {"paper": "papers/p1.txt", "paper_id": "p1"}, {"repro": out}))
    cap._merge(c, jl(out / "grade.json"), {"version": "无"})
    assert (kb / "cards" / "mock-control.md").read_text(encoding="utf-8") == card
    (kb / "cards" / "mock-control.md").write_text(card.replace("至少扫五个", "稳态误差 0.4213，至少扫五个"), encoding="utf-8")
    assert any("隔离规则" in p for p in artifacts.check("kb", kb, Project(proj)))


def test_check_rejects_bad_params(proj):
    P = Project(proj)
    assert cap.check(P, {}, {"paper": "papers/p1.txt", "paper_id": "p1"}) == []
    assert cap.check(P, {}, {"paper": "papers/p1.txt", "paper_id": "../x"})
    assert cap.check(P, {}, {"paper": "nope.pdf", "paper_id": "p1"})
    assert cap.check(P, {}, {"paper": str(proj / "papers" / "p1.txt"), "paper_id": "p1"})   # absolute path
    assert cap.check(P, {}, {"paper": "papers/p1.txt", "paper_id": "p1", "timebox_min": 10})


def test_pdf_to_pages(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    from arkit.caps.repro.tools import prep
    doc = fitz.open()
    for i in range(2):
        doc.new_page().insert_text((72, 72), f"Toy paper page {i + 1}: steady-state error table.")
    doc.save(str(tmp_path / "p.pdf"))
    doc.close()
    info = prep.pdf_pages(tmp_path / "p.pdf", tmp_path / "o", dpi=50)
    assert info == {"pages": 2, "images": 2}
    assert "===== PAGE 2 =====" in (tmp_path / "o" / "paper.txt").read_text(encoding="utf-8")
    assert (tmp_path / "o" / "png" / "p02.png").stat().st_size > 100


def test_resume_after_orchestrator_death_mid_repro(proj, monkeypatch):
    real = mock._repro

    def dies(out, box, cfg):
        (out / "README.md").parent.mkdir(parents=True, exist_ok=True)
        (out / "README.md").write_text("half written " * 5, encoding="utf-8")
        raise KeyboardInterrupt
    monkeypatch.setattr(mock, "_repro", dies)
    with pytest.raises(KeyboardInterrupt):
        go(proj, monkeypatch)
    monkeypatch.setattr(mock, "_repro", real)
    rec = go(proj, monkeypatch)
    assert rec["state"] == "done", rec
    log = jl(stages(proj) / "repro" / "attempts.json")
    # the attempt that died is not trusted: the next one is told the files on disk may be half written
    assert [r["kind"] for r in log["runs"]] == ["followup_default"] and calls(proj, "target") == 1
    assert "批判性评估" in (proj / "repro" / "p1" / "README.md").read_text(encoding="utf-8")
