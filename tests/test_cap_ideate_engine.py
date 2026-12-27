"""lit then ideate on the real engine and the real mock CLI (no stand-in Run): library with PDFs, cards, the pick
gate, and resume after the user's decision. Skipped while the engine modules are not there."""
import json

import pytest

pytest.importorskip("arkit.engine.run")
pytest.importorskip("arkit.agents.mock")
pytest.importorskip("arkit.config")
pytest.importorskip("pymupdf")

from arkit import artifacts, engine          # noqa: E402
from arkit.config import Project             # noqa: E402

if not hasattr(engine, "run_cap"):
    pytest.skip("engine without run_cap", allow_module_level=True)


def test_lit_then_ideate_on_real_engine(tmp_path):
    d = tmp_path / "domain"
    d.mkdir()
    (d / "domain.md").write_text("# Toy research\n\nKeywords: synthetic\n", encoding="utf-8")
    (d / "journals.json").write_text(json.dumps([{"id": "JE", "name": "Journal of Examples", "issn": "0000-0000"}]),
                                     encoding="utf-8")
    proj = Project(tmp_path, {"roles": {"default": "mock", "ideate.judge": "second"},
                              "agents": {"second": {"cli": "mock", "model": "another-model"}}})

    st = engine.run_cap(proj, "lit", inputs={"domain": "domain"}, plan="p",
                        params={"year_from": 2023, "year_to": 2024, "audit_sample": 4, "pdf": "oa", "pdf_max": 2})
    s = st["steps"]["lit"]
    assert s["state"] == "done", s
    assert s["summary"]["source"].startswith("synthetic") and s["summary"]["in_domain"] == 6
    assert s["summary"]["pdf"]["ok"] == 2 and s["summary"]["audit"]["labelled"] == 4
    assert artifacts.check("library", tmp_path / "library", proj) == []

    ins = {"domain": "domain", "library": "library"}
    st = engine.run_cap(proj, "ideate", inputs=ins, plan="p", params={"n_directions": 2})
    assert st["steps"]["ideate"]["state"] != "done" and not (tmp_path / "cards" / "idea.json").exists()
    pending = engine.gates.gates(proj, plan="p", status="pending")
    assert len(pending) == 1 and pending[0]["options"][-1] == "none" and len(pending[0]["options"]) == 7
    assert "模拟选题" in pending[0]["detail"]
    engine.gates.decide(proj, pending[0]["id"], "d02-1")

    st = engine.run_cap(proj, "ideate", inputs=ins, plan="p", params={"n_directions": 2})
    s = st["steps"]["ideate"]
    assert s["state"] == "done", s
    assert s["summary"]["picked"] == ["d02-1"] and s["summary"]["judged"] == 6
    assert artifacts.check("card", tmp_path / "cards" / "idea.json", proj) == []
    card = json.loads((tmp_path / "cards" / "idea.json").read_text(encoding="utf-8"))
    assert card["related_papers"][0]["check"] == "library" and not card["related_papers"][1]["verified"]
