"""arkit.agents: command lines, event-stream parsing and status detection, the mock adapter.

The streams below are recorded ones: the codex and agy lines and the claude 401 lines come from live calls
through this adapter (codex-cli 0.169, agy 1.6.4, claude 2.1.318); the claude success result has the key
set of real result events of claude 2.1.328. Long lists and personal paths were cut.
"""
import json
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from arkit import agents
from arkit.agents import agy, base, claude, codex, mock

SID = "398906db-0594-4b27-8116-bcc06fe6eaa5"
TID = "01a2b2ad-f4b8-7302-860f-ecfba954d0ce"


def J(*objs):
    return "\n".join(json.dumps(o, ensure_ascii=False) for o in objs) + "\n"


def ctx(tmp_path, **kw):
    c = {"workdir": tmp_path, "name": "t", "model": "", "effort": "", "access": "full", "session": None,
         "images": [], "prompt_file": tmp_path / "log" / "t.prompt.md", "log_dir": tmp_path / "log",
         "log_file": tmp_path / "log" / "t.events.jsonl", "timeout_s": 600, "extra_args": [], "extra_refusal": []}
    (tmp_path / "log").mkdir(exist_ok=True)
    c.update(kw)
    return c


# ---------------------------------------------------------------- claude
C_INIT = {"type": "system", "subtype": "init", "session_id": SID, "tools": ["Glob", "Grep", "Read"],
          "model": "claude-haiku-5-5", "permissionMode": "dontAsk", "apiKeySource": "none",
          "claude_code_version": "2.1.318"}
C_HOOK = {"type": "system", "subtype": "hook_started", "hook_name": "SessionStart:startup", "session_id": SID}
C_RETRY = {"type": "system", "subtype": "api_retry", "attempt": 1, "max_retries": 10, "error": "unknown",
           "session_id": SID}


def c_assistant(text, model="claude-haiku-5-5", **kw):
    return {"type": "assistant", "message": {"id": "msg_1", "model": model, "role": "assistant",
                                             "content": [{"type": "text", "text": text}]}, "session_id": SID, **kw}


def c_result(text, **kw):
    r = {"type": "result", "subtype": "success", "is_error": False, "result": text, "stop_reason": "end_turn",
         "session_id": SID, "total_cost_usd": 18.925138, "num_turns": 3, "duration_api_ms": 41000,
         "usage": {"input_tokens": 10, "cache_creation_input_tokens": 10897, "cache_read_input_tokens": 2352160,
                   "output_tokens": 2936, "output_tokens_details": {"thinking_tokens": 295}},
         "modelUsage": {"claude-opus-5-5": {"inputTokens": 256, "outputTokens": 152072,
                                            "cacheReadInputTokens": 40314010, "cacheCreationInputTokens": 497989,
                                            "costUSD": 15.08}},
         "model_usage_since_last_result": {
             "claude-opus-5-5": {"inputTokens": 10, "outputTokens": 2936, "cacheReadInputTokens": 2352160,
                                 "cacheCreationInputTokens": 10897, "costUSD": 0.616368},
             "claude-haiku-5-5": {"inputTokens": 40, "outputTokens": 64, "cacheReadInputTokens": 100,
                                  "cacheCreationInputTokens": 3, "costUSD": 0.001}},
         "permission_denials": [], "terminal_reason": "completed", "api_error_status": None}
    r.update(kw)
    return r


C_401 = J(C_HOOK, C_INIT, C_RETRY,
          c_assistant("Failed to authenticate. API Error: 401 Invalid bearer token", model="<synthetic>",
                      error="authentication_failed", is_api_error_message=True, api_error_status=401),
          c_result("Failed to authenticate. API Error: 401 Invalid bearer token", is_error=True,
                   stop_reason="stop_sequence", total_cost_usd=0, num_turns=1, api_error_status=401,
                   terminal_reason="api_error", modelUsage={}, model_usage_since_last_result=None,
                   usage={"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
                          "output_tokens": 0}))


def test_claude_ok_uses_this_turns_usage_of_all_models(tmp_path):
    out = "Strict exit verified: 203.0.113.7\n" + J(C_HOOK, C_INIT, c_assistant("working"), c_result('{"ok": true}'))
    r = claude.parse(out, "", 0, ctx(tmp_path, session=SID))
    assert r["status"] == "ok" and r["text"] == '{"ok": true}' and r["session"] == SID
    assert r["model"] == "claude-haiku-5-5" and r["reached_model"]
    # not the session totals (modelUsage, total_cost_usd), and the subagent model is counted
    assert r["usage"] == {"input": 50, "cache_create": 10900, "cache_read": 2352260, "output": 3000,
                          "cost_usd": 0.617368}


def test_claude_cost_without_per_turn_field(tmp_path):
    out = J(C_INIT, c_assistant("hi"), c_result("hi", model_usage_since_last_result=None))
    fresh = claude.parse(out, "", 0, ctx(tmp_path))
    assert fresh["usage"]["cost_usd"] == 18.925138 and fresh["usage"]["cache_read"] == 2352160
    # on a resumed session total_cost_usd is the session's whole cost: not reported as this turn's
    assert claude.parse(out, "", 0, ctx(tmp_path, session=SID))["usage"]["cost_usd"] is None


def test_claude_live_401_is_auth_and_never_reached_the_model(tmp_path):
    r = claude.parse(C_401, "", 1, ctx(tmp_path))
    assert r["status"] == "auth" and not r["reached_model"] and r["session"] == SID
    assert "401" in r["detail"]


@pytest.mark.parametrize("text,kw,status", [
    ("API Error: Unable to connect to API (EACCES)", {"is_error": True}, "transient"),       # live
    ("API Error: 529 Overloaded", {"is_error": True, "api_error_status": 529}, "transient"),
    ("You've hit your limit · resets 3am", {"is_error": True}, "quota"),
    ("Claude AI usage limit reached", {"is_error": True}, "quota"),
    ("API Error: 429 too many requests", {"is_error": True, "api_error_status": 429}, "quota"),
    ("Request too large (max 20MB)", {"is_error": True}, "too_large"),
    ("Autocompact is thrashing: the context refilled", {"is_error": True}, "too_large"),
    ("API Error: Claude Code is unable to respond to this request, which appears to violate our Usage Policy",
     {"is_error": True}, "refused"),
    ("", {"stop_reason": "refusal"}, "refused"),
    ("SSLEOFError: EOF occurred in violation of protocol", {"is_error": True}, "transient"),  # not a refusal
    ("partial", {"subtype": "error_max_budget_usd", "is_error": True}, "budget"),
    ("something odd happened", {"is_error": True, "subtype": "error_during_execution"}, "error"),
    ("API Error: 500 upstream", {}, "transient"),  # a relay error delivered as a normal final message
    ("All done.", {"permission_denials": [{"tool_name": "Bash", "tool_input": {}}]}, "denied"),
])
def test_claude_status_detection(tmp_path, text, kw, status):
    out = J(C_INIT, c_assistant(text or "x"), c_result(text, **kw))
    r = claude.parse(out, "", 1 if kw.get("is_error") else 0, ctx(tmp_path, access="write"))
    assert r["status"] == status, r
    if status == "denied":
        assert "Bash" in r["detail"] and "access=write" in r["detail"]


def test_claude_a_long_answer_that_mentions_limits_is_ok(tmp_path):
    text = "The controller respects the rate limit and the safety policy of the actuator. " * 20
    assert claude.parse(J(C_INIT, c_assistant(text), c_result(text)), "", 0, ctx(tmp_path))["status"] == "ok"


def test_claude_without_result_event(tmp_path):
    c = ctx(tmp_path)
    assert claude.parse("", "", 1, c)["status"] == "no_session"
    r = claude.parse("", "Login/start blocked: exit check failed.", 1, c)                      # live
    assert r["status"] == "no_session" and "blocked" in r["detail"] and not r["reached_model"]
    assert claude.parse("", "Invalid API key · Please run /login", 1, c)["status"] == "auth"
    r = claude.parse("", "No conversation found with session ID: abc", 1, ctx(tmp_path, session="abc"))
    assert r["status"] == "no_session"
    cut = claude.parse(J(C_INIT, c_assistant("half way")), "", None, c)   # killed from outside
    assert cut["status"] == "killed" and cut["session"] == SID and cut["reached_model"] and cut["text"] == "half way"


def test_claude_appended_segments_and_cut_first_line(tmp_path):
    old = c_result("stale answer of an earlier run", session_id="old")
    out = 'e":"assistant","message":{"content":[]}}\n' + J({**C_INIT, "session_id": "old"}, old, C_INIT,
                                                           c_assistant("fresh"))
    r = claude.parse(out, "", 1, ctx(tmp_path))
    assert r["status"] == "killed" and r["text"] == "fresh" and r["session"] == SID  # the old result is not reused


def test_claude_command_lines(tmp_path):
    b = lambda **kw: claude.build(ctx(tmp_path, **kw))  # noqa: E731
    head = ["-p", "--output-format", "stream-json", "--verbose"]
    assert b(access="full") == head + ["--permission-mode", "bypassPermissions"]
    assert b(access="write") == head + ["--permission-mode", "acceptEdits", "--permission-prompts", "none"]
    assert b(access="read") == head + ["--permission-mode", "dontAsk", "--tools", "Read,Glob,Grep"]
    assert b(model="opus", effort="high", session="S1", extra_args=["--safe-mode"])[-7:] == \
        ["--model", "opus", "--effort", "high", "--resume", "S1", "--safe-mode"]
    assert claude.STDIN_PROMPT


def test_claude_host_session_variables_do_not_reach_the_child():
    env = {"PATH": "x", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDECODE": "1",
           "CLAUDE_CODE_SIMPLE": "1", "ANTHROPIC_AUTH_TOKEN": "t", "ANTHROPIC_BASE_URL": "u"}
    assert claude.clean_env(dict(env)) == env            # a plain terminal session is left alone
    got = claude.clean_env({**env, "CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH": "1"})
    assert got == {"PATH": "x", "ANTHROPIC_API_KEY": "k", "CLAUDE_CODE_USE_BEDROCK": "1"}


def test_child_env(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH", "1")
    monkeypatch.setenv("CLAUDE_CODE_SIMPLE", "1")
    e = base.child_env("claude", {"A": 1})
    assert "CLAUDE_CODE_SIMPLE" not in e and e["A"] == "1" and e["PYTHONUTF8"] == "1"
    assert "CLAUDE_CODE_SIMPLE" in base.child_env("claude", {"ARKIT_KEEP_HOST_ENV": "1"})
    assert "CLAUDE_CODE_SIMPLE" in base.child_env("codex")


# ---------------------------------------------------------------- codex
X_T1 = J({"type": "thread.started", "thread_id": TID}, {"type": "turn.started"},
         {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": '{"ok": true}'}},
         {"type": "turn.completed", "usage": {"input_tokens": 23743, "cached_input_tokens": 0,
                                              "cache_write_input_tokens": 0, "output_tokens": 9,
                                              "reasoning_output_tokens": 0}})
X_T2 = J({"type": "thread.started", "thread_id": TID}, {"type": "turn.started"},
         {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "我会写入 `made.txt`。"}},
         {"type": "item.started", "item": {"id": "item_1", "type": "command_execution", "command": "powershell.exe -Command x",
                                           "aggregated_output": "", "exit_code": None, "status": "in_progress"}},
         {"type": "item.completed", "item": {"id": "item_1", "type": "command_execution", "command": "powershell.exe -Command x",
                                             "aggregated_output": "61-72-6B\r\n", "exit_code": 0, "status": "completed"}},
         {"type": "item.completed", "item": {"id": "item_2", "type": "agent_message", "text": "done"}},
         {"type": "turn.completed", "usage": {"input_tokens": 91749, "cached_input_tokens": 54215,
                                              "cache_write_input_tokens": 0, "output_tokens": 113,
                                              "reasoning_output_tokens": 0}})
X_T3 = J({"type": "thread.started", "thread_id": TID}, {"type": "turn.started"},
         {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message", "text": "ok"}},
         {"type": "turn.completed", "usage": {"input_tokens": 136038, "cached_input_tokens": 84866,
                                              "cache_write_input_tokens": 0, "output_tokens": 118,
                                              "reasoning_output_tokens": 0}})
X_NOISE = "WARNING: failed to clean up stale arg0 temp dirs: 目录不是空的。 (os error 145)\n"


def test_codex_live_turns_report_per_turn_usage(tmp_path):
    """turn.completed.usage is the thread total; earlier logs beside this one are subtracted."""
    log = tmp_path / "log"
    log.mkdir()
    res = {}
    for name, stream, last in (("t1", X_T1, '{"ok": true}'), ("t2", X_T2, "\ufeffdone"), ("t3", X_T3, "ok")):
        c = ctx(tmp_path, name=name, session=None if name == "t1" else TID, log_file=log / f"{name}.events.jsonl")
        (log / f"{name}.events.jsonl").write_text(stream, encoding="utf-8")
        (log / f"{name}.last.txt").write_text(last, encoding="utf-8")
        res[name] = codex.parse(stream, X_NOISE, 0, c)
        assert res[name]["status"] == "ok" and res[name]["session"] == TID and res[name]["reached_model"]
    assert res["t1"]["text"] == '{"ok": true}' and res["t2"]["text"] == "done"   # BOM dropped, -o file wins
    assert res["t1"]["usage"] == {"input": 23743, "cache_create": 0, "cache_read": 0, "output": 9, "cost_usd": None}
    assert res["t2"]["usage"] == {"input": 13791, "cache_create": 0, "cache_read": 54215, "output": 104,
                                  "cost_usd": None}
    assert res["t3"]["usage"] == {"input": 13638, "cache_create": 0, "cache_read": 30651, "output": 5,
                                  "cost_usd": None}
    assert not res["t2"]["detail"]
    # re-reading t2 while t3's log already exists must still pick t1 as the earlier total
    again = codex.parse(X_T2, "", 0, ctx(tmp_path, name="t2", session=TID, log_file=log / "t2.events.jsonl"))
    assert again["usage"]["output"] == 104


def test_codex_resume_without_earlier_log_says_so(tmp_path):
    c = ctx(tmp_path, session=TID)
    codex.last_file(c).write_text("done", encoding="utf-8")
    r = codex.parse(X_T2, "", 0, c)
    assert r["status"] == "ok" and r["usage"]["output"] == 113 and "whole thread" in r["detail"]


def x_fail(msg, started=True, kind="turn.failed"):
    ev = {"type": kind, "error": {"message": msg}} if kind == "turn.failed" else {"type": "error", "message": msg}
    return J(*([{"type": "thread.started", "thread_id": TID}, {"type": "turn.started"}] if started else []), ev)


@pytest.mark.parametrize("out,err,rc,status", [
    (x_fail("You've hit your usage limit. Upgrade to Pro or try again in 3 days."), "", 1, "quota"),
    (x_fail("stream disconnected before completion: connection reset"), "", 1, "transient"),
    (x_fail("Your input exceeds the context window of this model."), "", 1, "too_large"),
    (x_fail("This request was blocked by our content policy."), "", 1, "refused"),
    (x_fail("unexpected status 418"), "", 1, "error"),
    (J({"type": "thread.started", "thread_id": TID}, {"type": "turn.started"}), "", None, "killed"),
    ("", X_NOISE, 1, "no_session"),
    ("", "Error: Not logged in. Run `codex login`.", 1, "auth"),
    (x_fail("401 Unauthorized", started=False, kind="error"), "", 1, "auth"),
    (x_fail("error sending request: connection refused", started=False, kind="error"), "", 1, "transient"),
    ("", "Error: no rollout found: session abc not found", 1, "no_session"),
])
def test_codex_failures(tmp_path, out, err, rc, status):
    r = codex.parse(out, err, rc, ctx(tmp_path))
    assert r["status"] == status, r
    if TID not in out:
        assert not r["reached_model"] and r["session"] is None  # nothing reached the model: safe to resend


def test_codex_error_notice_with_completed_turn_is_only_a_warning(tmp_path):
    c = ctx(tmp_path)
    out = X_T1.replace('{"type": "turn.started"}\n', J({"type": "turn.started"},
                                                      {"type": "error", "message": "Reconnecting... 1/5"}))
    r = codex.parse(out, "", 0, c)   # no -o file: the last agent_message is the text
    assert r["status"] == "ok" and r["text"] == '{"ok": true}' and r["detail"].startswith("warning: Reconnecting")


def test_codex_polite_refusal_inside_a_completed_turn(tmp_path):
    c = ctx(tmp_path)
    codex.last_file(c).write_text("I'm sorry, but I cannot assist with that request.", encoding="utf-8")
    assert codex.parse(X_T1, "", 0, c)["status"] == "refused"
    # a long report that quotes someone else's refusal is not one
    codex.last_file(c).write_text("Review. " * 200 + 'The executor wrote "I cannot assist with that".', encoding="utf-8")
    assert codex.parse(X_T1, "", 0, c)["status"] == "ok"
    codex.last_file(c).write_text("  ", encoding="utf-8")
    assert codex.parse(X_T1.replace('{\\"ok\\": true}', ""), "", 0, c)["status"] == "error"


def test_codex_command_lines(tmp_path):
    (tmp_path / "fig.png").write_bytes(b"x")
    c = ctx(tmp_path, model="gpt-x", effort="high", images=["fig.png"])
    codex.last_file(c).write_text("stale", encoding="utf-8")
    a = codex.build(c)
    last, img = str(codex.last_file(c)), str((tmp_path / "fig.png").resolve())
    assert a == ["exec", "--json", "--skip-git-repo-check", "--color", "never", "-C", str(tmp_path),
                 "--dangerously-bypass-approvals-and-sandbox", "-m", "gpt-x", "-c", "model_reasoning_effort=high",
                 "-i", img, "-o", last, "-"]
    assert not codex.last_file(c).exists()   # a stale answer is never read as this turn's
    r = codex.build(ctx(tmp_path, access="write", session=TID, images=["fig.png"]))
    assert r[r.index("-C") + 2:] == ["--sandbox", "workspace-write", "-o", last, "resume", TID, "-i", img, "-"]
    assert codex.build(ctx(tmp_path, access="read"))[7:9] == ["--sandbox", "read-only"]


def test_codex_find_prefers_real_binaries(tmp_path, monkeypatch):
    exe = tmp_path / ("codex.exe" if sys.platform == "win32" else "codex")
    exe.write_bytes(b"")
    monkeypatch.setenv("CODEX_BIN", str(exe))
    assert codex.find() == str(exe)
    assert codex.find(str(exe)) == str(exe)
    monkeypatch.delenv("CODEX_BIN")
    monkeypatch.setattr(base, "which", lambda *a: None)
    monkeypatch.setattr(codex, "candidates", lambda: [])
    assert codex.find() is None
    old, new = str(tmp_path / "a" / "codex"), str(tmp_path / "b" / "codex")
    monkeypatch.setattr(codex, "candidates", lambda: [old, new])
    monkeypatch.setattr(codex, "_version", lambda p: ((0, 164), False, (11, 1)) if p == old else ((0, 169), True, (0,)))
    assert codex.find() == new
    monkeypatch.setattr(codex, "_version", lambda p: ((0,), False, (0,)))   # none of them starts
    monkeypatch.setattr(base, "which", lambda *a: "codex.cmd")
    monkeypatch.setattr(base, "is_shim", lambda p: True)
    assert codex.find() == "codex.cmd"                                        # the shim only as the last resort


# ---------------------------------------------------------------- agy
A_AUTH_OUT = J({"event": "result", "result": {
    "conversation_id": "", "status": "ERROR", "response": "", "error": "authentication failed or timed out",
    "duration_seconds": 0, "num_turns": 0,
    "usage": {"input_tokens": 0, "output_tokens": 0, "thinking_tokens": 0, "cache_read_tokens": 0, "total_tokens": 0},
    "finished_reason": "error"}})
A_AUTH_ERR = ("Authentication required. Please visit the URL to log in:\n  https://accounts.example/o/oauth2/auth\n\n"
              "Waiting for authentication (timeout 60s)...\nError: authentication timed out.\n"
              "error: authentication failed or timed out\n")


def a_ok(text, status="SUCCESS", error="", cid="conv-7", **usage):
    u = {"input_tokens": 1200, "output_tokens": 40, "thinking_tokens": 10, "cache_read_tokens": 200,
         "total_tokens": 1250, **usage}
    return J({"event": "init", "conversation_id": cid},
             {"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE",
                                                      "tool_info": {"parameters": {"CommandLine": "ls"}}}},
             {"event": "result", "result": {"conversation_id": cid, "status": status, "response": text,
                                            "error": error, "num_turns": 1, "usage": u}})


def test_agy_live_not_signed_in_is_auth(tmp_path):
    r = agy.parse(A_AUTH_OUT, A_AUTH_ERR, 1, ctx(tmp_path))
    assert r["status"] == "auth" and r["session"] is None and not r["reached_model"]
    assert agy.parse("", "Error: Please sign in to view available models.", 1, ctx(tmp_path))["status"] == "auth"


def test_agy_ok_and_usage(tmp_path):
    r = agy.parse(a_ok('{"ok": true}'), "", 0, ctx(tmp_path))
    assert r["status"] == "ok" and r["session"] == "conv-7" and r["reached_model"] and r["text"] == '{"ok": true}'
    assert r["usage"] == {"input": 1000, "cache_create": 0, "cache_read": 200, "output": 50, "cost_usd": None}
    # when the total shows that the output count already holds the thinking tokens, they are not added twice
    assert agy.parse(a_ok("x", total_tokens=1240), "", 0, ctx(tmp_path))["usage"]["output"] == 40
    one = json.dumps({"response": "hello", "usage": {"input_tokens": 5, "output_tokens": 1}})   # --output-format json
    assert agy.parse(one, "", 0, ctx(tmp_path))["status"] == "ok"


@pytest.mark.parametrize("out,err,status", [
    (a_ok("", status="ERROR", error="RESOURCE_EXHAUSTED: quota exceeded for this model"), "", "quota"),
    (a_ok("", status="ERROR", error="unexpected EOF from server"), "", "transient"),
    (a_ok("", status="ERROR", error="blocked by safety settings"), "", "refused"),
    (a_ok("", status="ERROR", error="internal"), "", "error"),
    (a_ok("", status="SUCCESS"), "", "error"),
    (a_ok("I am unable to help with this request."), "", "refused"),
    (J({"event": "init", "conversation_id": "c1"}), "", "killed"),
    ("", "", "no_session"),
    ("", "dial tcp: connection refused", "transient"),
])
def test_agy_failures(tmp_path, out, err, status):
    assert agy.parse(out, err, 1, ctx(tmp_path))["status"] == status


def test_agy_command_line_points_at_the_prompt_file(tmp_path):
    c = ctx(tmp_path, model="Gemini 4 Carbon (High)", session="conv-7", timeout_s=900)
    a = agy.build(c)
    assert a[:3] == ["--output-format", "stream-json", "--disable-slash-commands"]
    assert a[3:] == ["--dangerously-skip-permissions", "--model", "Gemini 4 Carbon (High)", "--conversation", "conv-7",
                     "--print-timeout", "900s", "-p",
                     f"Read the UTF-8 file {c['prompt_file'].as_posix()} and carry out the task in it."]
    assert agy.build(ctx(tmp_path, access="read"))[3:5] == ["--mode", "plan"]
    assert agy.build(ctx(tmp_path, access="write", effort="low"))[3:7] == ["--mode", "accept-edits", "--effort", "low"]
    assert not agy.STDIN_PROMPT


# ---------------------------------------------------------------- shared helpers
def test_classify_order_and_extra_patterns():
    assert base.classify("SSLError: EOF occurred in violation of protocol (_ssl.c:1000)") == "transient"
    assert base.classify("this request violates the usage policy") == "refused"
    assert base.classify("Request body too large; 429") == "too_large"
    assert base.classify("401 unauthorized; rate limit") == "auth"
    assert base.classify("nothing special") is None
    assert base.classify("export-controlled topic", ["export.controlled"]) == "refused"
    assert not base.polite_refusal("")
    assert not base.polite_refusal("ConnectionResetError; cannot help")


def test_parse_json_tail():
    assert base.parse_json_tail('{"ok": true}') == {"ok": True}
    assert base.parse_json_tail('Here you go:\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    assert base.parse_json_tail('note {"x": 1} then the answer {"ok": true}') == {"ok": True}
    assert base.parse_json_tail("no json here") is None and base.parse_json_tail("") is None


def test_tiers_and_decoding():
    prof = {"tiers": {"standard": {"model": "sonnet", "effort": "medium"}, "strong": {"model": "", "effort": "high"}}}
    assert base.tier_of(prof, "strong") == ("", "high")
    assert base.tier_of(prof, "cheap") == ("sonnet", "medium")     # a missing tier falls back to standard
    assert base.tier_of({}, "cheap") == ("", "")
    assert base.dec("目录".encode("utf-8")) == "目录" and base.dec(None) == ""
    assert base.dec(b"\xff\xfe\xfa")  # undecodable bytes never raise


def test_run_agent_rejects_caller_mistakes(tmp_path):
    with pytest.raises(ValueError):
        agents.run_agent({"cli": "gpt"}, tmp_path, "x", name="a")
    with pytest.raises(ValueError):
        agents.run_agent({"cli": "mock"}, tmp_path, "x", name="a", access="root")
    with pytest.raises(ValueError):
        agents.run_agent({"cli": "mock"}, tmp_path, "x", name="../a")


def test_missing_binary_is_a_readable_error(tmp_path, monkeypatch):
    monkeypatch.setattr(agy, "find", lambda hint="": None)
    r = agents.run_agent({"cli": "agy"}, tmp_path, "x", name="a")
    assert r["status"] == "error" and "not found" in r["detail"] and not r["reached_model"]
    assert set(r) == set(agents.AgentResult.__annotations__)


def test_detect_reports_every_cli(monkeypatch):
    monkeypatch.setattr(claude, "find", lambda hint="": None)
    monkeypatch.setattr(agy, "find", lambda hint="": "agy-bin")
    monkeypatch.setattr(agy, "probe", lambda exe, env=None: {"version": "1.6.4", "logged_in": False, "note": "n"})
    monkeypatch.setattr(codex, "find", lambda hint="": hint or None)

    def boom(exe, env=None):
        raise RuntimeError("broken install")
    monkeypatch.setattr(codex, "probe", boom)
    d = agents.detect({"codex": "my-codex"})
    assert set(d) == {"claude", "codex", "agy", "mock"}
    assert d["claude"]["found"] is False and "npm install" in d["claude"]["note"]
    assert d["agy"] == {"found": True, "path": "agy-bin", "version": "1.6.4", "logged_in": False, "note": "n"}
    assert d["codex"]["path"] == "my-codex" and "broken install" in d["codex"]["note"]
    assert d["mock"]["found"] and d["mock"]["logged_in"]


# ---------------------------------------------------------------- mock adapter
MOCK = {"cli": "mock", "name": "mock-test", "max_parallel": 2}


def cap_stub(monkeypatch, name, respond):
    m = types.ModuleType(f"arkit.caps.{name}.mock")
    m.respond = respond
    monkeypatch.setitem(sys.modules, f"arkit.caps.{name}.mock", m)


def test_mock_selftest_and_default_reply(tmp_path):
    r = agents.selftest({"cli": "mock"})
    assert r["status"] == "ok" and r["text"] == '{"ok": true}' and r["cli"] == "mock" and r["reached_model"]
    reply = tmp_path / "out" / "reply.json"
    r = agents.run_agent(MOCK, tmp_path / "w", "任务：写一个文件", name="k1", env={"ARKIT_REPLY": str(reply)},
                         log_dir=tmp_path / "log")
    assert r["status"] == "ok" and json.loads(reply.read_text(encoding="utf-8")) == {"ok": True}
    assert (tmp_path / "log" / "k1.prompt.md").read_text(encoding="utf-8") == "任务：写一个文件"
    assert Path(r["log"]).is_file() and r["usage"]["input"] > 0 and r["session"].startswith("mock-")


def test_mock_calls_the_capability_and_runs_offline_end_to_end(tmp_path, monkeypatch):
    seen = []

    def respond(call):
        seen.append(call)
        wd = Path(call["workdir"])
        (wd / "result.json").write_text(json.dumps({"value": 1.5}), encoding="utf-8")
        Path(call["reply_path"]).write_text(json.dumps({"done": True, "role": call["role"]}), encoding="utf-8")
        return "wrote result.json"
    cap_stub(monkeypatch, "zz_demo", respond)
    env = {"ARKIT_CAP": "zz_demo", "ARKIT_ROLE": "route", "ARKIT_KEY": "route.r1", "ARKIT_REPLY": str(tmp_path / "reply.json"),
           "ARKIT_SCHEMA": json.dumps({"type": "object", "required": ["done"]})}
    r = agents.run_agent(MOCK, tmp_path / "w", "do the thing", name="s1.route.r1", env=env, images=["a.png"])
    assert r["status"] == "ok" and r["text"] == "wrote result.json"
    call = seen[0]
    assert {k: call[k] for k in ("cap", "role", "key", "reply_path")} == {
        "cap": "zz_demo", "role": "route", "key": "route.r1", "reply_path": str(tmp_path / "reply.json")}
    assert call["schema"] == {"type": "object", "required": ["done"]} and call["workdir"] == str((tmp_path / "w").resolve())
    assert "a.png" in call["prompt"] and call["task"] == call["prompt"]
    assert json.loads((tmp_path / "reply.json").read_text(encoding="utf-8"))["role"] == "route"
    assert (tmp_path / "w" / "result.json").is_file()
    assert (tmp_path / "w" / ".arkit" / "logs" / "s1.route.r1.prompt.md").is_file()   # default log_dir


def test_mock_resume_after_an_interruption_in_the_middle(tmp_path, monkeypatch):
    """First turn is cut after it did half the work; the second resumes the same session and finishes."""
    def respond(call):
        wd = Path(call["workdir"])
        if not (wd / "part1.txt").exists():
            (wd / "part1.txt").write_text("half", encoding="utf-8")
            raise mock.MockStatus("killed", "cut by the test", text="half done")
        (wd / "part2.txt").write_text(f"rest, resumed={call['session']}", encoding="utf-8")
        return "finished"
    cap_stub(monkeypatch, "zz_cut", respond)
    env = {"ARKIT_CAP": "zz_cut", "ARKIT_KEY": "k"}
    r1 = agents.run_agent(MOCK, tmp_path, "go", name="k", env=env)
    assert r1["status"] == "killed" and r1["detail"] == "cut by the test" and r1["session"] and r1["text"] == "half done"
    r2 = agents.run_agent(MOCK, tmp_path, "continue", name="k", env=env, session=r1["session"])
    assert r2["status"] == "ok" and r2["session"] == r1["session"]
    assert (tmp_path / "part2.txt").read_text(encoding="utf-8") == f"rest, resumed={r1['session']}"
    logs = tmp_path / ".arkit" / "logs"
    assert (logs / "k.prompt.md").read_text(encoding="utf-8") == "continue"
    assert (logs / "k.prompt.md.prev1").read_text(encoding="utf-8") == "go"      # the first turn's trail is kept
    assert (logs / "k.events.jsonl.prev1").is_file()


def test_mock_fault_plan_and_bad_mocks(tmp_path, monkeypatch):
    plan = tmp_path / "faults.json"
    plan.write_text(json.dumps({"k1": ["quota"], "*": ["transient", "bogus"]}), encoding="utf-8")
    env = {"ARKIT_MOCK_FAULTS": str(plan), "ARKIT_KEY": "k1"}
    got = [agents.run_agent(MOCK, tmp_path, "p", name="k1", env=env)["status"] for _ in range(4)]
    assert got == ["quota", "transient", "error", "ok"]
    r = agents.run_agent(MOCK, tmp_path, "p", name="k2", env={"ARKIT_CAP": "zz_absent_cap"})
    assert r["status"] == "error" and "no mock.py" in r["detail"]

    def bad(call):
        raise KeyError("oops")
    cap_stub(monkeypatch, "zz_bad", bad)
    r = agents.run_agent(MOCK, tmp_path, "p", name="k3", env={"ARKIT_CAP": "zz_bad"})
    assert r["status"] == "error" and "KeyError" in r["detail"]
    cap_stub(monkeypatch, "zz_auth", lambda call: (_ for _ in ()).throw(mock.MockStatus("auth")))
    r = agents.run_agent(MOCK, tmp_path, "p", name="k4", env={"ARKIT_CAP": "zz_auth"})
    assert r["status"] == "auth" and r["session"] is None and not r["reached_model"] and r["usage"]["input"] == 0


def test_max_parallel_is_a_per_profile_limit(tmp_path, monkeypatch):
    lock, state = threading.Lock(), {"now": 0, "peak": 0}

    def respond(call):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.15)
        with lock:
            state["now"] -= 1
        return "ok"
    cap_stub(monkeypatch, "zz_par", respond)
    prof = {"cli": "mock", "name": "par-2", "max_parallel": 2}
    res = []
    ts = [threading.Thread(target=lambda i=i: res.append(agents.run_agent(
        prof, tmp_path / f"w{i}", "p", name=f"n{i}", env={"ARKIT_CAP": "zz_par"}))) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(res) == 6 and all(r["status"] == "ok" for r in res) and state["peak"] == 2
    # another profile has its own limit
    state["peak"] = 0
    other = {"cli": "mock", "name": "par-1", "max_parallel": 1}
    ts = [threading.Thread(target=lambda i=i: agents.run_agent(
        other, tmp_path / f"v{i}", "p", name=f"n{i}", env={"ARKIT_CAP": "zz_par"})) for i in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert state["peak"] == 1


# ---------------------------------------------------------------- detect: scope and deadline
def test_detect_only_probes_the_clis_asked_for(monkeypatch):
    seen = []
    for mod in (claude, codex, agy):
        monkeypatch.setattr(mod, "find", lambda hint="", m=mod.__name__: seen.append(m) or None)
    d = agents.detect(only=("codex",))
    assert set(d) == {"codex", "mock"} and seen == ["arkit.agents.codex"]
    assert agents.detect(only=()) == {"mock": d["mock"]}


def test_detect_returns_at_its_deadline_and_names_the_silent_cli(monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(claude, "find", lambda hint="": "claude-bin")
    monkeypatch.setattr(claude, "probe", lambda exe, env=None: gate.wait(30) and {} or {})
    monkeypatch.setattr(codex, "find", lambda hint="": gate.wait(30) and None)   # a slow disk, before any probe
    monkeypatch.setattr(agy, "find", lambda hint="": "agy-bin")
    monkeypatch.setattr(agy, "probe", lambda exe, env=None: {"version": "1.6.4", "logged_in": True, "note": "n"})
    t0 = time.time()
    try:
        d = agents.detect(max_s=1.0)
        assert time.time() - t0 < 8
        assert d["claude"]["found"] and d["claude"]["logged_in"] is None
        assert "did not answer within 1 s" in d["claude"]["note"] and "claude-bin" in d["claude"]["note"]
        assert not d["codex"]["found"] and "did not answer" in d["codex"]["note"]
        assert d["agy"] == {"found": True, "path": "agy-bin", "version": "1.6.4", "logged_in": True, "note": "n"}
        snap = json.dumps(d)
    finally:
        gate.set()
    time.sleep(0.3)   # the late threads finish now; what detect() handed out must not change under the caller
    assert json.dumps(d) == snap


def test_together_keeps_order_and_passes_errors_on():
    assert base.together() == []
    assert base.together(lambda: (time.sleep(0.2), "a")[1], lambda: "b", lambda: "c") == ["a", "b", "c"]
    t0 = time.time()
    base.together(*[lambda: time.sleep(0.5)] * 4)
    assert time.time() - t0 < 1.5

    def boom():
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        base.together(lambda: 1, boom)


def test_probes_ask_version_and_login_at_once_and_explain_a_timeout(monkeypatch):
    def quick(argv, timeout=30, env=None):
        time.sleep(0.5)
        if "--version" in argv:
            return 0, "codex-cli 0.200.0\n", ""
        return None, "", "TimeoutExpired: codex gave no answer in 30 s"
    monkeypatch.setattr(base, "run_quick", quick)
    t0 = time.time()
    info = codex.probe("codex-bin")
    assert time.time() - t0 < 0.95
    assert info["version"] == "0.200.0" and info["logged_in"] is None and "no answer in 30 s" in info["note"]


# ---------------------------------------------------------------- mock output is labelled
def test_mock_turns_label_their_work_directory(tmp_path, monkeypatch):
    work = tmp_path / "w"
    r = agents.run_agent(MOCK, work, "x", name="t1")
    note = (work / mock.MARK_FILE).read_text(encoding="utf-8")
    assert r["status"] == "ok" and r["model"] == "mock"
    assert note.startswith(mock.MARK) and "not by a model" in note and "模拟运行" in note
    assert mock.MARK in Path(r["log"]).read_text(encoding="utf-8").splitlines()[0]
    (work / mock.MARK_FILE).write_text("kept", encoding="utf-8")   # written once, not on every turn
    agents.run_agent(MOCK, work, "x", name="t2")
    assert (work / mock.MARK_FILE).read_text(encoding="utf-8") == "kept"
    assert mock.is_mock(MOCK) and not mock.is_mock({"cli": "claude"}) and not mock.is_mock(None)
    assert mock.stamp("Paper title") == f"[{mock.MARK}]: Paper title"
    assert mock.stamp(mock.stamp("t")) == mock.stamp("t") and mock.stamp("") == f"[{mock.MARK}]"
