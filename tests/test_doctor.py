"""arkit.doctor: the report, its exit status, --json through the command line, --live on the mock profile."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from arkit import doctor

SRC = str(Path(__file__).resolve().parents[1] / "src")
DETECT = {"claude": {"found": True, "path": "/x/claude", "version": "9.9", "logged_in": True},
          "codex": {"found": True, "path": "/x/codex", "version": "1.0", "logged_in": False},
          "agy": {"found": False, "note": "not installed"}}


def by_id(report):
    return {i["id"]: i for i in report["items"]}


def test_report_outside_a_project(tmp_path):
    r = doctor.run(tmp_path, detect=DETECT, cards={})
    items = by_id(r)
    assert items["python"]["status"] == "ok"
    assert items["agent.claude"]["status"] == "ok" and items["agent.claude"]["logged_in"] is True
    assert items["agent.codex"]["status"] == "warn" and "登录" in items["agent.codex"]["fix_zh"]
    assert "密钥" in items["agent.codex"]["fix_zh"]            # the fix never is "give me a key"
    assert items["agent.agy"]["status"] == "warn" and items["agent.agy"]["found"] is False
    assert items["project"]["status"] == "info" and r["project"] is None
    assert items["disk"]["free_gb"] > 0
    assert r["ok"] and r["ready_for_real_runs"] and r["usable_agents"] == ["claude"]
    assert r["arkit_cmd"][1:] == ["-m", "arkit"] and Path(r["arkit_cmd"][0]) == Path(sys.executable)


def test_no_agent_is_not_a_failed_install(tmp_path):
    r = doctor.run(tmp_path, detect={}, cards={})
    assert r["ok"] and not r["ready_for_real_runs"]
    assert "selftest" in doctor.render(r)


def test_packages_are_grouped_by_capability(tmp_path):
    cards = {"viz": {"needs": {"python_extras": ["no_such_pkg_xyz（画图用）", "json"]}}}
    item = by_id(doctor.run(tmp_path, detect=DETECT, cards=cards))["packages.cap.viz"]
    assert item["status"] == "warn" and item["missing"] == ["no_such_pkg_xyz"]
    assert "pip install no_such_pkg_xyz" in item["fix_zh"]


def test_latex_missing_is_a_warning_with_the_consequence(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: None)
    item = doctor.check_latex()
    assert item["status"] == "warn" and ".tex" in item["fix_zh"] and item["engines"] == []


def test_old_python_fails(monkeypatch):
    monkeypatch.setattr(doctor, "MIN_PY", (99, 0))
    assert doctor.check_python()["status"] == "fail"


def test_project_config_is_checked(tmp_path):
    pytest.importorskip("arkit.config")
    (tmp_path / "arkit.toml").write_text('[roles]\ndefault = "ghost"\n', "utf-8")
    r = doctor.run(tmp_path, detect=DETECT, cards={})
    assert by_id(r)["config"]["status"] == "fail" and not r["ok"]
    (tmp_path / "arkit.toml").write_text('[roles]\ndefault = "agy"\n', "utf-8")
    r = doctor.run(tmp_path, detect=DETECT, cards={})
    assert by_id(r)["config"]["status"] == "warn" and r["ok"]
    assert by_id(r)["project"]["status"] == "ok" and Path(r["project"]) == tmp_path.resolve()
    (tmp_path / "arkit.toml").write_text("[roles\n", "utf-8")
    assert by_id(doctor.run(tmp_path, detect=DETECT, cards={}))["config"]["status"] == "fail"


def test_live_calls_each_profile_and_reports_failures(tmp_path, monkeypatch):
    agents = pytest.importorskip("arkit.agents")
    calls = []

    def fake(profile, **kw):
        calls.append(profile.get("cli"))
        return ({"status": "ok", "seconds": 1.0, "model": "m"} if profile.get("cli") == "claude"
                else {"status": "auth", "detail": "Please sign in"})

    monkeypatch.setattr(agents, "selftest", fake)
    cfg = {"agents": {"a": {"cli": "claude"}, "b": {"cli": "codex"}, "c": {"cli": "agy"}}}
    items = {i["id"]: i for i in doctor.check_live(cfg, DETECT)}
    assert calls == ["claude", "codex"]                        # agy is not installed: skipped, not called
    assert items["live.a"]["status"] == "ok" and items["live.b"]["status"] == "fail"
    assert "登录" in items["live.b"]["fix_zh"] and items["live.c"]["status"] == "info"


def test_live_on_the_mock_profile_runs_offline(tmp_path):
    pytest.importorskip("arkit.agents")
    items = doctor.check_live({"agents": {"mock": {"cli": "mock"}}}, {})
    assert [(i["id"], i["status"]) for i in items] == [("live.mock", "ok")]


def test_command_line_json(tmp_path):
    pytest.importorskip("arkit.util")
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1")
    r = subprocess.run([sys.executable, "-m", "arkit", "doctor", "--json"], cwd=tmp_path, env=env,
                       capture_output=True, timeout=180)
    report = json.loads(r.stdout.decode("utf-8"))
    assert r.returncode == (0 if report["ok"] else 1)
    ids = {i["id"] for i in report["items"]}
    assert {"python", "agent.claude", "agent.codex", "agent.agy", "latex", "disk", "project"} <= ids


def test_a_configured_bin_is_probed_and_a_wrong_one_reported(tmp_path, monkeypatch):
    agents = pytest.importorskip("arkit.agents")
    pytest.importorskip("arkit.config")

    def detect(bins=None, only=None):                                 # nothing on PATH; one binary exists
        return {c: {"found": (bins or {}).get(c) == "/opt/x/codex", "path": (bins or {}).get(c) or "",
                    "logged_in": True} for c in doctor.CLIS}
    monkeypatch.setattr(agents, "detect", detect)
    toml = '[agents.good]\ncli = "codex"\nbin = "/opt/x/codex"\n[agents.bad]\ncli = "codex"\nbin = "/typo/codex"\n'
    (tmp_path / "arkit.toml").write_text(toml + '[roles]\ndefault = "good"\n', "utf-8")
    r = doctor.run(tmp_path, cards={})
    item = by_id(r)["config"]
    assert item["status"] == "warn" and "/typo/codex" in item["detail"] and "/opt/x/codex" not in item["detail"]
    (tmp_path / "arkit.toml").write_text(toml + '[roles]\ndefault = "good"\n"solve.route" = "bad"\n', "utf-8")
    r = doctor.run(tmp_path, cards={})
    item = by_id(r)["config"]
    assert item["status"] == "fail" and not r["ok"] and "[agents.bad]" in item["detail"] and "/typo/codex" in item["detail"]


def test_the_call_line_survives_bash(monkeypatch):
    report = {"ok": True, "ready_for_real_runs": False, "usable_agents": [], "items": [],
              "arkit_cmd": ["C:\\Program Files\\py\\python.exe", "-m", "arkit"]}
    assert '"C:/Program Files/py/python.exe" -m arkit' in doctor.render(report)
