"""Capability `repro`, offline: the frozen pre-registration (what is adopted, when a change is caught, which
stages are redone), the user regrade, the knowledge-base checker and the numeric isolation rule."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

engine = pytest.importorskip("arkit.engine")
pytest.importorskip("arkit.agents.mock")

from arkit import artifacts  # noqa: E402
from arkit.artifacts import kb as AK  # noqa: E402
from arkit.artifacts import repro as AR  # noqa: E402
from arkit.caps.repro import cap, mock  # noqa: E402
from arkit.config import Project  # noqa: E402

from test_cap_repro import calls, go, jl, proj, stages  # noqa: E402,F401

META = {"tags": [], "targets": ["T1 稳态误差", "T2 趋势"], "feasibility": "B"}


def test_target_changed_during_repro_never_reaches_graders(proj, monkeypatch):
    out = proj / "repro" / "p1"
    real = cap._stage

    def tamper(c, stage):
        real(c, stage)
        if stage == "repro":
            t = c.out / "target.md"
            t.write_bytes(t.read_bytes().replace(b"10%", b"90%"))
    monkeypatch.setattr(cap, "_stage", tamper)
    rec = go(proj, monkeypatch)
    assert rec["state"] == "failed" and "target.md 在冻结之后被改动" in rec["error"], rec
    assert "frozen" in rec["error"]                                    # says where the original is
    assert (calls(proj, "audit"), calls(proj, "skeptic"), calls(proj, "harvest")) == (0, 0, 0)
    assert not (out / "grade.json").exists()
    monkeypatch.setattr(cap, "_stage", real)
    kept = stages(proj).parent / "frozen" / "target.md"
    assert b"90%" not in kept.read_bytes()
    shutil.copyfile(kept, out / "target.md")
    rec = go(proj, monkeypatch)
    assert rec["state"] == "done", rec
    assert (calls(proj, "repro"), calls(proj, "audit"), calls(proj, "skeptic")) == (1, 1, 1)
    for s in ("audit", "skeptic", "harvest"):
        assert (stages(proj) / s / "inputs" / "target.md").read_bytes() == kept.read_bytes()
    assert artifacts.check("repro", out, Project(proj)) == []


def test_boxes_are_built_from_the_frozen_copy(proj, monkeypatch):
    # the live file changes while the graders are being set up: they still get the frozen text, and the change
    # is caught before any grade is written
    real = cap._build_box

    def tamper(c, stage):
        if stage == "audit":
            (c.out / "target.md").write_text(mock.TARGET_MD.replace("10%", "90%"), encoding="utf-8")
        real(c, stage)
    monkeypatch.setattr(cap, "_build_box", tamper)
    rec = go(proj, monkeypatch)
    assert rec["state"] == "failed" and "冻结之后被改动" in rec["error"]
    assert "90%" not in (stages(proj) / "audit" / "inputs" / "target.md").read_text(encoding="utf-8")
    assert not (proj / "repro" / "p1" / "grade.json").exists()


def test_grade_given_against_another_target_is_redone(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"status": {"harvest": ["auth"]}})
    assert rec["state"] == "failed" and (calls(proj, "audit"), calls(proj, "skeptic")) == (1, 1)
    box = stages(proj) / "audit"
    assert jl(box / "attempts.json")["final"] == "done"
    t = box / "inputs" / "target.md"
    t.write_bytes(t.read_bytes().replace(b"10%", b"90%"))
    rec = go(proj, monkeypatch)
    assert rec["state"] == "done", rec
    assert (calls(proj, "audit"), calls(proj, "skeptic"), calls(proj, "repro")) == (2, 1, 1)
    assert b"90%" not in t.read_bytes() and jl(box / "attempts.json")["gen"] == 1
    assert jl(proj / "repro" / "p1" / "grade.json")["consensus"] == "B"


@pytest.mark.parametrize("target,meta,why", [
    ("TODO: write the target later, placeholder only.", None, "meta.json"),
    ("TODO: write the target later, placeholder only.", META, "没有任何目标条目"),
    (mock.TARGET_MD, None, "meta.json"),
    (mock.TARGET_MD, {"tags": [], "targets": ["T1", "T7 另一条"], "feasibility": "B"}, "T7"),
    (mock.TARGET_MD.replace("判据", "说明"), META, "判据"),
    (None, META, "target.md"),
])
def test_placeholder_target_is_not_adopted(proj, monkeypatch, target, meta, why):
    out = proj / "repro" / "p1"
    out.mkdir(parents=True)
    if target is not None:
        (out / "target.md").write_text(target, encoding="utf-8")
    if meta is not None:
        (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    rec = go(proj, monkeypatch)
    assert rec["state"] == "failed" and why in rec["error"] and "不是一份完整的预注册目标" in rec["error"], rec
    assert sum(calls(proj, s) for s in cap.STAGES) == 0               # nothing was run, nothing overwritten
    if target is not None:
        assert (out / "target.md").read_text(encoding="utf-8") == target
    assert not (out / "grade.json").exists()


def test_target_stage_must_deliver_targets_with_criteria(proj, monkeypatch):
    real = mock._target

    def vague(out, box, cfg):
        real(out, box, cfg)
        (out / "target.md").write_text("# 目标\n\n本文研究闭环控制，复现其主要结果即可，细节以后再补。\n", encoding="utf-8")
    monkeypatch.setattr(mock, "_target", vague)
    rec = go(proj, monkeypatch)
    assert rec["state"] == "failed" and calls(proj, "target") == cap.TRIES + 1
    assert "目标条目" in jl(stages(proj) / "target" / "attempts.json")["why"]
    assert not (proj / "repro" / "p1" / "target.md").exists()


def test_check_requires_meta_and_real_regrade(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"grades": {"audit": "C", "skeptic": "D"}, "status": {"harvest": ["auth"]}})
    assert rec["state"] == "failed"
    out, P = proj / "repro" / "p1", Project(proj)
    (out / "regrade.json").write_text("{not json", encoding="utf-8")
    rec = go(proj, monkeypatch, cfg={"grades": {"audit": "C", "skeptic": "D"}})
    assert rec["state"] == "failed" and "regrade.json" in rec["error"]   # a broken regrade is not ignored
    (out / "regrade.json").write_text('{"grade":"C"}', encoding="utf-8")  # short, and still the user's word
    rec = go(proj, monkeypatch, cfg={"grades": {"audit": "C", "skeptic": "D"}})
    assert rec["state"] == "done", rec
    g = jl(out / "grade.json")
    assert (g["consensus"], g["grade"], g["user_regrade"]["grade"]) == ("D", "C", "C")
    assert artifacts.check("repro", out, P) == []
    assert calls(proj, "audit") == 1

    # a regrade typed into grade.json is not a regrade
    (out / "regrade.json").unlink()
    probs = artifacts.check("repro", out, P)
    assert any("没有对应的 regrade.json" in p for p in probs) and any("不一致" in p for p in probs)
    g.update(grade="A", user_regrade={"grade": "A", "reason": "typed"})
    (out / "grade.json").write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
    probs = artifacts.check("repro", out, P)
    assert any("没有对应的 regrade.json" in p for p in probs) and any("评级 A" in p and "D 不一致" in p for p in probs)
    (out / "regrade.json").write_text('{"grade":"B"}', encoding="utf-8")   # does not match what grade.json claims
    assert any("没有对应的 regrade.json" in p for p in artifacts.check("repro", out, P))

    g.update(grade="D", user_regrade=None)
    (out / "grade.json").write_text(json.dumps(g, ensure_ascii=False), encoding="utf-8")
    (out / "regrade.json").unlink()
    assert artifacts.check("repro", out, P) == []
    meta = (out / "meta.json").read_bytes()
    (out / "meta.json").write_bytes(meta.replace(b'"feasibility": "B"', b'"feasibility": "A"'))
    assert any("meta.json 在冻结之后被改动" in p for p in artifacts.check("repro", out, P))
    (out / "meta.json").unlink()
    assert any("meta.json" in p for p in artifacts.check("repro", out, P))


def test_incomplete_grading_is_not_a_consensus_in_ledger_or_cards(proj, monkeypatch):
    rec = go(proj, monkeypatch, cfg={"status": {"skeptic": ["refused"]}}, harvest=True)
    assert rec["state"] == "done", rec
    kb = proj / "domain" / "kb"
    row = jl(kb / "ledger.jsonl")
    assert row["consensus"] is None and row["grades"] == {"audit": "A", "skeptic": None}
    assert row["invalid_grades"] == ["skeptic"]
    for card in (kb / "cards" / "mock-control.md", proj / "repro" / "p1" / "kb_candidates" / "cards" / "mock-control.md"):
        text = card.read_text(encoding="utf-8")
        assert "评级不全：audit A" in text and "共识评级" not in text
    assert artifacts.check("kb", kb, Project(proj)) == []


def test_complete_grading_names_the_consensus(proj, monkeypatch):
    assert go(proj, monkeypatch, harvest=True)["state"] == "done"
    kb = proj / "domain" / "kb"
    assert jl(kb / "ledger.jsonl")["consensus"] == "B"
    assert "共识评级 B" in (kb / "cards" / "mock-control.md").read_text(encoding="utf-8")


def test_kb_checker_wants_content(tmp_path):
    kb = tmp_path / "kb"
    (kb / "cards").mkdir(parents=True)
    (kb / "INDEX.md").write_text(AK.INDEX_SKELETON, encoding="utf-8")
    (kb / "cards" / "a.md").write_text(AK.card_skeleton("a", ["x"]), encoding="utf-8")
    assert AK.check(kb) == []
    (kb / "INDEX.md").write_text("", encoding="utf-8")
    assert any("INDEX.md 是空的" in p for p in AK.check(kb))
    (kb / "INDEX.md").write_text("# 索引\n\n## 1. 怎么用\n\n随便写写。\n", encoding="utf-8")
    assert any("标签词表" in p for p in AK.check(kb))
    (kb / "INDEX.md").write_text(AK.INDEX_SKELETON, encoding="utf-8")
    (kb / "cards" / "a.md").write_text("", encoding="utf-8")
    assert any("a.md 是空文件" in p for p in AK.check(kb))
    (kb / "cards" / "a.md").unlink()
    (kb / "cards" / "x.txt").write_text("not a card", encoding="utf-8")
    assert any("没有任何方法卡" in p for p in AK.check(kb))


def test_isolation_rule_compares_numerically():
    f, c = AK.target_numbers(mock.TARGET_MD, "p1"), AK.target_contexts(mock.TARGET_MD, "p1")
    assert f == {"0.4213", "3.75"}
    for leak in ("误差应为 0.421 左右", "误差约 42.13%", "误差约 0.42", "稳态误差 .4213", "稳态误差 0,4213",
                 "下降约 3.8 倍", "下降约 3.7 倍", "误差 4.213e-1", "倍数 3.750", "列表 0.3,0.42,0.5", "约 42%"):
        assert any("隔离规则" in r for r in AK.lesson_problems({"statement": leak, "evidence": "x"}, f, "p1", c)), leak
    for fine in ("至少扫 5 个点，容差 10%", "步长取 0.05，迭代上限 200 次", "2015 年的做法已过时", "相对偏差 20% 以内算一致",
                 "误差 0.43 也算在容差内", "图 3 的坐标范围 0 到 4", "见 out/run_0.42.json"):
        assert AK.lesson_problems({"statement": fine, "evidence": "x"}, f, "p1", c) == [], fine


def test_plain_target_numbers_are_forbidden_with_their_context():
    target = "# 目标\n时间盒 90 分钟。\n\n## T1 收敛性\n- 34 个算例中 31 个收敛，平均迭代 12 次，耗时 85 s，成功率 91%。\n- 判据：成功率偏差不超过 5%，迭代次数偏差不超过 15%。\n"
    f, c = AK.target_numbers(target), AK.target_contexts(target)
    assert f == set() and ("12", "after", "次") in c and ("85", "after", "s") in c
    for leak in ("平均迭代 12 次就够", "成功率约 91%", "耗时约85s", "34 个里只有 31 个能收敛"):
        assert AK.lesson_problems({"statement": leak, "evidence": "x"}, f, "", c), leak
    for fine in ("至少扫 12 个点", "容差取 15%", "时间盒 90 分钟内先跑通最小算例", "用 85 个配点"):
        assert AK.lesson_problems({"statement": fine, "evidence": "x"}, f, "", c) == [], fine


def test_check_kb_catches_a_rounded_leak(proj, monkeypatch):
    assert go(proj, monkeypatch, harvest=True)["state"] == "done"
    kb = proj / "domain" / "kb"
    card = kb / "cards" / "mock-control.md"
    assert artifacts.check("kb", kb, Project(proj)) == []
    card.write_text(card.read_text(encoding="utf-8").replace("至少扫五个", "稳态误差约 42%，至少扫五个"), encoding="utf-8")
    assert any("隔离规则" in p for p in artifacts.check("kb", kb, Project(proj)))
