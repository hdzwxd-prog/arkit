"""Antigravity CLI: `agy -p "<one line>" --output-format stream-json`.

agy takes the prompt as an argument, never as text on stdin, so the prompt stays in its file and the
argument is one fixed sentence naming that file (long prompts would hit the command-line limit, and
quoting them is where Windows breaks).

The model is passed as agy shows it in `agy models`, e.g. a display name with the effort in brackets.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import base

STDIN_PROMPT = False
INSTALL_HINT = "Antigravity CLI (agy) not found: install it, then start `agy` once to sign in"
ACCESS = {"read": ["--mode", "plan"], "write": ["--mode", "accept-edits"],
          "full": ["--dangerously-skip-permissions"]}
POINTER = "Read the UTF-8 file {path} and carry out the task in it."


def find(hint: str = "") -> str | None:
    if hint:
        return hint if os.path.isfile(hint) else base.which(hint)
    env = os.environ.get("AGY_BIN")
    if env and os.path.isfile(env):
        return env
    home = os.path.expanduser("~")
    return base.which("agy", os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.exe")
                      if os.name == "nt" else os.path.join(home, ".local", "bin", "agy"))


def build(ctx: dict) -> list[str]:
    a = ["--output-format", "stream-json", "--disable-slash-commands"] + ACCESS[ctx["access"]]
    if ctx["model"]:
        a += ["--model", ctx["model"]]
    if ctx["effort"]:
        a += ["--effort", ctx["effort"]]
    if ctx["session"]:
        a += ["--conversation", ctx["session"]]
    if ctx.get("timeout_s"):
        a += ["--print-timeout", f"{int(ctx['timeout_s'])}s"]
    return a + ctx["extra_args"] + ["-p", POINTER.format(path=Path(ctx["prompt_file"]).as_posix())]


def _usage(u) -> base.Usage | None:
    """Token field names differ between agy versions; take whichever is present."""
    if not isinstance(u, dict):
        return None
    g = lambda *ks: next((u[k] for k in ks if isinstance(u.get(k), (int, float))), 0)  # noqa: E731
    cached = g("cache_read_tokens", "cached_input_tokens", "cache_read_input_tokens", "cachedContentTokenCount")
    inp = g("input_tokens", "prompt_tokens", "promptTokenCount", "inputTokens")
    out = g("output_tokens", "completion_tokens", "candidatesTokenCount", "outputTokens")
    think, total = g("thinking_tokens", "thoughtsTokenCount"), g("total_tokens", "totalTokenCount")
    if think and (not total or total >= inp + out + think):  # else the output count already holds them
        out += think
    return base.usage(max(0, inp - cached), g("cache_creation_input_tokens", "cache_write_input_tokens"),
                      cached, out, u.get("cost_usd") if isinstance(u.get("cost_usd"), (int, float)) else None)


def parse(out: str, err: str, rc: int | None, ctx: dict) -> dict:
    sid = res = model = None
    steps = 0
    for ev in base.events(out):
        kind = ev.get("event") or ev.get("type")
        sid = ev.get("conversation_id") or ev.get("conversationId") or sid
        if kind == "init":
            res, steps, model = None, 0, ev.get("model") or model
        elif kind == "result" or (kind is None and ("response" in ev or "status" in ev)):
            res = ev  # the second form is the single object of --output-format json
        elif kind == "step_update" or "step_update" in ev:
            steps += 1
    p = {"session": sid, "model": model or "", "text": "", "reached_model": bool(sid) and steps > 0}
    blob = err + "\n" + "\n".join(x for x in out.splitlines() if not x.lstrip().startswith("{"))
    if res is None:
        if not sid:
            # no conversation id = it failed before a session existed (login, quota, network)
            st = base.classify(blob, ())
            st = st if st in ("auth", "quota", "transient") else "no_session"
            return {**p, "status": st, "detail": base.last_line(blob) or f"no output from agy (exit {rc})"}
        return {**p, "status": "killed", "detail": base.last_line(blob) or f"no result event (exit {rc})"}
    r = res.get("result") if isinstance(res.get("result"), dict) else res
    p["session"] = r.get("conversation_id") or sid
    text = next((r[k] for k in ("response", "result", "text") if isinstance(r.get(k), str)), "")
    p["text"] = text
    p["usage"] = _usage(r.get("usage") or res.get("usage"))
    status = str(r.get("status") or ("SUCCESS" if text and not r.get("error") else ""))
    p["reached_model"] = p["reached_model"] or bool(text)
    if status.upper() == "SUCCESS" and not r.get("is_error"):
        if not text.strip():
            return {**p, "status": "error", "detail": "turn ended without a final message"}
        if base.polite_refusal(text, ctx["extra_refusal"]):
            return {**p, "status": "refused", "detail": base.last_line(text)}
        return {**p, "status": "ok", "detail": ""}
    why = str(r.get("error") or status or "no status")
    if not p["session"] and re.search(r"conversation.{0,40}(not found|does not exist|unknown)", why + blob, re.I):
        return {**p, "status": "no_session", "detail": why}
    return {**p, "status": base.classify(why + "\n" + blob, ctx["extra_refusal"]) or "error", "detail": why}


def probe(exe: str, env: dict | None = None) -> dict:
    (rc, out, err), status = base.together(
        lambda: base.run_quick([exe, "--version"], timeout=20),
        lambda: base.run_quick([exe, "models"], timeout=45))  # lists models; needs a login, calls none
    m = re.search(r"\d+\.\d+\.\d+\S*", out + err)
    info = {"version": m[0] if m else "" if rc is None else base.last_line(out + err), "logged_in": None, "note": ""}
    rc, out, err = status
    both = out + "\n" + err
    if re.search(r"please sign in|not signed in", both, re.I):
        info["logged_in"], info["note"] = False, "not signed in: start `agy` once without arguments"
    elif rc == 0:
        names = [x.strip() for x in out.splitlines() if x.strip() and not x.lower().startswith("fetching")]
        info["logged_in"] = True
        info["note"] = "models: " + "; ".join(names[:8])
    else:
        info["note"] = base.last_line(both)
    return info
