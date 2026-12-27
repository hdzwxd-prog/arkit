"""Claude Code: `claude -p --output-format stream-json --verbose`, prompt on stdin."""
from __future__ import annotations

import json
import os
import re

from . import base

STDIN_PROMPT = True
INSTALL_HINT = "Claude Code not found: npm install -g @anthropic-ai/claude-code, then run `claude` once to sign in"
# read: no editing or command tools exist at all; write: edits pass, whatever would prompt is denied;
# full: edits, shell and network without prompts.
ACCESS = {"read": ["--permission-mode", "dontAsk", "--tools", "Read,Glob,Grep"],
          "write": ["--permission-mode", "acceptEdits", "--permission-prompts", "none"],
          "full": ["--permission-mode", "bypassPermissions"]}


def find(hint: str = "") -> str | None:
    if hint:
        return hint if os.path.isfile(hint) else base.which(hint)
    env = os.environ.get("CLAUDE_BIN")
    if env and os.path.isfile(env):
        return env
    home = os.path.expanduser("~")
    exe = ".exe" if os.name == "nt" else ""
    return base.which("claude", os.path.join(home, ".local", "bin", "claude" + exe),
                      os.path.join(home, ".claude", "local", "claude" + exe),
                      os.path.join(os.environ.get("APPDATA", ""), "npm", "claude.cmd") if os.name == "nt" else "")


def clean_env(env: dict) -> dict:
    """When arkit itself runs inside a hosted Claude Code session (desktop app, SDK), that session's own
    token, endpoint and bare-mode switches are in the environment. A child CLI given them answers
    "401 Invalid bearer token" (measured) instead of using the user's login, so they are left out.
    A plain terminal session, and variables the user set on purpose, are not touched."""
    if not env.get("CLAUDE_CODE_SDK_HAS_HOST_AUTH_REFRESH"):
        return env

    def host(k: str) -> bool:
        k = k.upper()
        if k.startswith("CLAUDE_CODE_USE_"):  # provider choice (Bedrock, Vertex ...) is the user's
            return False
        return k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_SDK")) or k in (
            "CLAUDECODE", "CLAUDE_PID", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")
    return {k: v for k, v in env.items() if not host(k)}


def build(ctx: dict) -> list[str]:
    a = ["-p", "--output-format", "stream-json", "--verbose"] + ACCESS[ctx["access"]]
    if ctx["model"]:
        a += ["--model", ctx["model"]]
    if ctx["effort"]:
        a += ["--effort", ctx["effort"]]
    if ctx["session"]:
        a += ["--resume", ctx["session"]]
    return a + ctx["extra_args"]


def parse(out: str, err: str, rc: int | None, ctx: dict) -> dict:
    sid = model = res = None
    texts: list[str] = []
    reached = False
    for ev in base.events(out):
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            # a log can hold several run segments; only the last one describes this turn
            sid, model, res, texts = ev.get("session_id") or sid, ev.get("model") or model, None, []
        elif t == "assistant":
            msg = ev.get("message") or {}
            if msg.get("model") and msg["model"] != "<synthetic>":
                reached, model = True, model or msg["model"]
            texts += [b.get("text", "") for b in msg.get("content") or []
                      if isinstance(b, dict) and b.get("type") == "text"]
        elif t == "result":
            res = ev
    last_text = next((x for x in reversed(texts) if x.strip()), "")
    p = {"session": sid, "model": model or "", "reached_model": reached, "text": last_text}
    if res is None:
        blob = err + "\n" + out[-2000:]
        if re.search(r"No conversation found|session.{0,40}(not found|does not exist)", blob, re.I):
            return {**p, "status": "no_session", "detail": base.last_line(err) or "session not found"}
        if not reached:
            # nothing reached the model: the same prompt can be sent again without having spent anything
            st = "auth" if base.AUTH_RE.search(blob) else "no_session"
            return {**p, "status": st, "detail": base.last_line(err) or f"no output from claude (exit {rc})"}
        return {**p, "status": "killed", "detail": base.last_line(err) or f"no result event (exit {rc})"}
    u = res.get("usage") or {}
    since = res.get("model_usage_since_last_result")
    if isinstance(since, dict) and since:
        # this turn only, every model included: subagents and web search run on other models than the main one
        tot = lambda k: sum(v.get(k) or 0 for v in since.values() if isinstance(v, dict))  # noqa: E731
        p["usage"] = base.usage(tot("inputTokens"), tot("cacheCreationInputTokens"), tot("cacheReadInputTokens"),
                                tot("outputTokens"), round(tot("costUSD"), 6))
    else:
        # total_cost_usd is the whole session's cost once a session is resumed, so it is not this turn's
        cost = res.get("total_cost_usd") if not ctx.get("session") else None
        p["usage"] = base.usage(u.get("input_tokens"), u.get("cache_creation_input_tokens"),
                                u.get("cache_read_input_tokens"), u.get("output_tokens"), cost)
    p["session"] = res.get("session_id") or sid
    p["reached_model"] = reached or bool(u.get("output_tokens"))
    text = res.get("result") if isinstance(res.get("result"), str) else ""
    p["text"] = text or last_text
    sub, is_err = str(res.get("subtype") or ""), bool(res.get("is_error"))
    denials = res.get("permission_denials") or []
    blob = " ".join([p["text"], json.dumps(res.get("errors") or "", ensure_ascii=False), sub,
                     str(res.get("api_error_status") or "")])
    if "budget" in sub:
        st, why = "budget", sub
    elif res.get("stop_reason") == "refusal":
        st, why = "refused", "stop_reason refusal: " + base.last_line(p["text"])
    elif not is_err and sub == "success":
        if p["text"].lstrip().startswith("API Error"):  # a relay error can arrive as a normal final message
            st, why = base.classify(p["text"], ctx["extra_refusal"]) or "transient", base.last_line(p["text"])
        elif denials:
            tools = sorted({str(d.get("tool_name")) for d in denials if isinstance(d, dict)})
            st, why = "denied", f"{len(denials)} tool call(s) denied ({', '.join(tools)}); access={ctx['access']}"
        else:
            st, why = "ok", ""
    else:
        st = base.classify(blob, ctx["extra_refusal"]) or "error"
        why = base.last_line(p["text"]) or sub or base.last_line(err)
    return {**p, "status": st, "detail": why}


def probe(exe: str, env: dict | None = None) -> dict:
    (rc, out, err), status = base.together(lambda: base.run_quick([exe, "--version"], timeout=20, env=env),
                                           lambda: base.run_quick([exe, "auth", "status"], env=env))
    m = re.search(r"\d+\.\d+\.\d+\S*", out + err)
    info = {"version": m[0] if m else "" if rc is None else base.last_line(out + err), "logged_in": None, "note": ""}
    rc, out, err = status
    st = base.parse_json_tail(out[out.find("{"):]) if "{" in out else None
    if isinstance(st, dict) and "loggedIn" in st:
        info["logged_in"] = bool(st["loggedIn"])
        info["note"] = f"auth: {st.get('authMethod') or 'unknown'}"
    else:
        info["note"] = base.last_line(err or out) or "`claude auth status` gave no answer"
    if not info["logged_in"] and any((env or os.environ).get(k) for k in
                                     ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")):
        info["logged_in"], info["note"] = True, "credentials from environment"
    elif info["logged_in"] is False:
        # a launcher or gateway may inject credentials at run time; only a live call can tell
        info["note"] += "; `claude auth status` says not signed in (run `arkit doctor --live` to be sure)"
    return info
