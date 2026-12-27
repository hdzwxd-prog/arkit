"""Codex: `codex exec --json`, prompt on stdin ('-'), final message read from the -o file."""
from __future__ import annotations

import glob
import os
import re
import sys
from pathlib import Path

from . import base

STDIN_PROMPT = True
INSTALL_HINT = ("Codex not found: npm install -g @openai/codex (or install the Codex editor extension), "
                "then `codex login`; or set CODEX_BIN")
# On Windows the workspace-write sandbox gives shell commands no network; only `full` has it.
ACCESS = {"read": ["--sandbox", "read-only"], "write": ["--sandbox", "workspace-write"],
          "full": ["--dangerously-bypass-approvals-and-sandbox"]}
NOISE = "arg0 temp"  # benign warning printed by every Windows run, --version included


def _version(exe: str) -> tuple:
    rc, out, err = base.run_quick([exe, "--version"], timeout=20)
    m = re.search(r"codex-cli (\d+(?:\.\d+)*)(-\S+)?", out + err)
    if not m:
        return ((0,), False, (0,))
    return (tuple(map(int, m[1].split("."))), not m[2], tuple(map(int, re.findall(r"\d+", m[2] or "0"))))


def candidates() -> list[str]:
    """Bundled binaries: editor extensions, the npm package, the desktop app. Often not on PATH."""
    home = os.path.expanduser("~")
    plat = {"win32": "windows-*", "darwin": "*", "linux": "linux-*"}.get(sys.platform, "*")
    exe = "codex.exe" if os.name == "nt" else "codex"
    pats = [os.path.join(home, d, "extensions", "openai.chatgpt-*", "bin", plat, exe)
            for d in (".vscode", ".vscode-insiders", ".vscode-server", ".cursor", ".windsurf")]
    if os.name == "nt":
        pats += [os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules", "@openai", "codex", "**", exe),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "OpenAI", "Codex", "bin", "*", exe)]
    found = [p for pat in pats for p in glob.glob(pat, recursive=True) if os.path.isfile(p)]
    if sys.platform == "darwin":  # the extension ships binaries for other systems side by side
        found = [p for p in found if re.search(r"mac|darwin|apple", Path(p).parent.name, re.I)]
    return found


def find(hint: str = "") -> str | None:
    """CODEX_BIN, PATH (real binaries only), then bundled binaries: those with the Windows sandbox
    helper beside them first, newest version first. A .cmd shim is the last resort."""
    if hint:
        return hint if os.path.isfile(hint) else base.which(hint)
    env = os.environ.get("CODEX_BIN")
    if env and os.path.isfile(env):
        return env
    w = base.which("codex")
    if w and not base.is_shim(w):
        return w
    cands = candidates()
    if cands:
        helper = lambda p: os.path.exists(os.path.join(os.path.dirname(p), "codex-windows-sandbox-setup.exe"))  # noqa: E731
        vers = base.together(*(lambda p=p: _version(p) for p in cands))  # each can take its whole timeout
        ranked = sorted(((helper(p), v, p) for p, v in zip(cands, vers)), reverse=True)
        if ranked[0][1][0] != (0,):
            return ranked[0][2]
    return w


def last_file(ctx: dict) -> Path:
    return Path(ctx["log_dir"]) / f"{ctx['name']}.last.txt"


def build(ctx: dict) -> list[str]:
    last = last_file(ctx)
    last.unlink(missing_ok=True)  # a stale answer of an earlier turn must never be read as this one's
    a = ["exec", "--json", "--skip-git-repo-check", "--color", "never", "-C", str(ctx["workdir"])] \
        + ACCESS[ctx["access"]]
    if ctx["model"]:
        a += ["-m", ctx["model"]]
    if ctx["effort"]:
        a += ["-c", f"model_reasoning_effort={ctx['effort']}"]
    a += ctx["extra_args"]
    imgs = [x for i in ctx["images"] for x in ("-i", str((Path(ctx["workdir"]) / i).resolve()))]
    # `resume` takes neither -C nor -s, so every exec-level flag stays in front of it.
    # -o sits between the images and '-' so that '-' is never taken as one more image (-i is variadic).
    if ctx["session"]:
        return a + ["-o", str(last), "resume", ctx["session"]] + imgs + ["-"]
    return a + imgs + ["-o", str(last), "-"]


USAGE_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")


def prior_total(ctx: dict, sid: str, total: list[int]) -> list[int] | None:
    """`turn.completed.usage` counts the whole thread, earlier turns included (measured over three turns
    of one thread). The earlier turns' logs beside this one are the ledger: take the largest total they
    show for the same thread that does not exceed this turn's, so a resumed turn reports only its own."""
    best = None
    cur = Path(ctx["log_file"]).resolve() if ctx.get("log_file") else None
    for f in Path(ctx["log_dir"]).glob("*.events.jsonl*"):
        try:
            if f.resolve() == cur:
                continue
            with open(f, "rb") as fh:
                if sid.encode() not in fh.read(2000):  # thread.started is the first event
                    continue
                fh.seek(max(0, f.stat().st_size - 65536))
                tail = base.dec(fh.read())
        except OSError:
            continue
        for ev in base.events(tail):
            if ev.get("type") == "turn.completed":
                t = [int((ev.get("usage") or {}).get(k) or 0) for k in USAGE_KEYS]
                if all(a >= b for a, b in zip(total, t)) and (best is None or t[0] + t[3] > best[0] + best[3]):
                    best = t
    return best


def parse(out: str, err: str, rc: int | None, ctx: dict) -> dict:
    sid, errors, done, msg, total, note = None, [], False, "", None, ""
    for ev in base.events(out):
        t = ev.get("type")
        if t == "thread.started":
            sid = ev.get("thread_id") or sid
        elif t == "item.completed":
            it = ev.get("item") or {}
            if it.get("type") == "agent_message" and it.get("text"):
                msg = it["text"]
        elif t == "turn.completed":
            done, u = True, ev.get("usage") or {}
            total = [int(u.get(k) or 0) for k in USAGE_KEYS]
        elif t in ("turn.failed", "error"):
            e = ev.get("error")
            errors.append(str(ev.get("message") or (e.get("message") if isinstance(e, dict) else e) or ev))
            if t == "turn.failed":
                done = False
    try:
        text = last_file(ctx).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    text = text.strip() and text or msg
    use = None
    if total:
        if ctx.get("session"):
            prev = prior_total(ctx, sid or ctx["session"], total)
            if prev:
                total = [a - b for a, b in zip(total, prev)]
            else:
                note = "usage is the whole thread's total (no earlier log of this session beside this one)"
        inp, cached, write, out_t = total
        # input_tokens counts the cached part too; report the two apart
        use = base.usage(inp - cached, write, cached, out_t)
    err = "\n".join(x for x in err.splitlines() if NOISE not in x)
    p = {"session": sid or ctx.get("session"), "text": text, "usage": use, "model": "",
         "reached_model": bool(sid) and (done or bool(msg) or bool(errors))}
    blob = "\n".join(errors) + "\n" + err
    if not sid:
        if re.search(r"(session|thread|conversation|rollout).{0,60}(not found|no such|does not exist)|"
                     r"no (saved )?session", blob, re.I):
            return {**p, "status": "no_session", "detail": base.last_line(blob)}
        # no thread id = it failed before the model saw anything (login, network, launch)
        st = base.classify(blob, ()) if errors or err.strip() else None
        st = st if st in ("auth", "quota", "transient") else "no_session"
        return {**p, "session": None, "status": st, "reached_model": False,
                "detail": base.last_line(blob) or f"no thread started (exit {rc})"}
    if done and rc == 0 and text.strip():
        if base.polite_refusal(text, ctx["extra_refusal"]):
            return {**p, "status": "refused", "detail": base.last_line(text)}
        # an `error` event can be a mere reconnect notice: with a completed turn it is only a warning
        return {**p, "status": "ok", "detail": ("warning: " + errors[-1]) if errors else note}
    if errors:
        return {**p, "status": base.classify("\n".join(errors), ctx["extra_refusal"]) or "error",
                "detail": errors[-1]}
    if done:
        return {**p, "status": "error", "detail": f"turn completed without a final message (exit {rc})"}
    return {**p, "status": "killed", "detail": base.last_line(err) or f"no turn.completed (exit {rc})"}


def probe(exe: str, env: dict | None = None) -> dict:
    (rc, out, err), status = base.together(lambda: base.run_quick([exe, "--version"], timeout=20),
                                           lambda: base.run_quick([exe, "login", "status"]))
    m = re.search(r"codex-cli (\S+)", out + err)
    info = {"version": m[1] if m else "", "logged_in": None, "note": ""}
    slow = "" if rc is not None else "; `--version` gave no answer"
    rc, out, err = status
    line = base.last_line("\n".join(x for x in (out + "\n" + err).splitlines() if NOISE not in x))
    if rc is not None:
        info["logged_in"] = rc == 0 and bool(re.search(r"logged in", line, re.I)) \
            and not re.search(r"not logged in", line, re.I)
    info["note"] = line  # on a timeout this is the reason the login state is unknown
    info["note"] += slow
    if base.is_shim(exe):
        info["note"] += " (a .cmd shim; set bin to the real codex executable if calls fail)"
    return info
