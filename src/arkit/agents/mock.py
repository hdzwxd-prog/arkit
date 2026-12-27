"""The mock CLI: no process, no network, no login.

A turn is answered by the capability's own `arkit.caps.<cap>.mock.respond(call)`, which writes the files
a real agent would write and returns the final text. The engine names the capability through the call's
environment: ARKIT_CAP, ARKIT_ROLE, ARKIT_KEY, ARKIT_REPLY (and optionally ARKIT_TASK, ARKIT_SCHEMA).

Faults for tests of the retry and resume paths:
- `respond` may raise `MockStatus("quota", "why")` to end the turn with that status;
- ARKIT_MOCK_FAULTS names a JSON file `{"<key or *>": ["killed", "transient", ...]}`: each call takes
  the next status of its key off the list and fails with it, before `respond` is called.

What a mock turn writes looks like a result and is none. Every directory a mock turn worked in therefore
gets the file MARK_FILE, and `MARK` / `is_mock` / `stamp` are here for the modules that show mock output
to the user (gate titles, deliverable lists, paper titles), so that all of them use one wording.
"""
from __future__ import annotations

import importlib
import json
import os
import threading
import uuid
from pathlib import Path

from . import base

_LOCK = threading.Lock()
MARK = "MOCK RUN, synthetic content"
MARK_FILE = "MOCK_RUN.txt"
MARK_NOTE = (MARK + "\n\nThe files in this directory were written by arkit's offline mock agent (cli = \"mock\"), "
             "not by a model.\nThey only show that the pipeline runs: numbers, titles, citations and conclusions "
             "are made up.\nNothing here is a research result. For real work choose a real agent profile in "
             "arkit.toml and run `arkit doctor`.\n\n"
             "模拟运行，内容是合成的：本目录的文件由离线模拟智能体写出，不是模型的结果，其中的数字、标题、引用和结论都是编的。\n")


def is_mock(profile: dict | None) -> bool:
    return str((profile or {}).get("cli") or "") == "mock"


def stamp(text: str, sep: str = ": ") -> str:
    """`text` with the mock marker in front, once. For lines and titles shown to the user."""
    return text if MARK in (text or "") else f"[{MARK}]{sep}{text}" if text else f"[{MARK}]"


def mark_dir(workdir: Path) -> None:
    f = Path(workdir) / MARK_FILE
    try:
        if not f.is_file():
            f.write_text(MARK_NOTE, encoding="utf-8", newline="\n")
    except OSError:  # a read-only work directory must not fail the turn over a label
        pass


class MockStatus(Exception):
    def __init__(self, status: str, detail: str = "", text: str = ""):
        assert status in base.STATUSES, status
        super().__init__(detail or status)
        self.status, self.detail, self.text = status, detail or f"mock {status}", text


def default_respond(call: dict) -> str:
    """Used when no capability is named (selftest, doctor --live with a mock profile)."""
    if call.get("reply_path"):
        p = Path(call["reply_path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"ok": true}', encoding="utf-8")
    return '{"ok": true}'


def _next_fault(path: str, key: str) -> str | None:
    with _LOCK:
        try:
            plan = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        for k in (key, "*"):
            if isinstance(plan.get(k), list) and plan[k]:
                st = plan[k].pop(0)
                Path(path).write_text(json.dumps(plan), encoding="utf-8")
                return st
    return None


def run(profile: dict, workdir: Path, prompt: str, *, name: str, session: str | None, env: dict,
        log: Path) -> base.AgentResult:
    get = lambda k: env.get(k) or os.environ.get(k) or ""  # noqa: E731
    cap, schema = get("ARKIT_CAP"), None
    if get("ARKIT_SCHEMA"):
        try:
            schema = json.loads(get("ARKIT_SCHEMA"))
        except ValueError:
            schema = None
    call = {"cap": cap, "role": get("ARKIT_ROLE"), "key": get("ARKIT_KEY") or name, "workdir": str(workdir),
            "task": get("ARKIT_TASK") or prompt, "prompt": prompt, "schema": schema,
            "reply_path": get("ARKIT_REPLY"), "session": session, "name": name}
    sid = session or "mock-" + uuid.uuid4().hex[:12]
    mark_dir(workdir)
    st, text, detail = "ok", "", ""
    fault = _next_fault(get("ARKIT_MOCK_FAULTS"), call["key"]) if get("ARKIT_MOCK_FAULTS") else None
    if fault:
        st, detail = (fault, "mock fault") if fault in base.STATUSES else ("error", f"bad mock fault {fault!r}")
    else:
        try:
            respond = importlib.import_module(f"arkit.caps.{cap}.mock").respond if cap else default_respond
            text = respond(call) or ""
        except MockStatus as e:
            st, detail, text = e.status, e.detail, e.text
        except ModuleNotFoundError as e:
            st, detail = "error", f"capability {cap!r} has no mock.py ({e})"
        except Exception as e:  # a bug in a mock is a failed turn with a readable reason, not a crash
            st, detail = "error", f"mock respond failed: {type(e).__name__}: {e}"
    reached = st not in ("no_session", "auth")
    use = base.usage(len(prompt) // 4, 0, 0, len(text) // 4) if reached else base.usage()
    with open(log, "w", encoding="utf-8", newline="\n") as fh:
        for ev in ({"type": "init", "session": sid, "note": MARK, **{k: call[k] for k in ("cap", "role", "key", "workdir")}},
                   {"type": "result", "status": st, "detail": detail, "text": text, "usage": use}):
            fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return base.make_result("mock", st, text=text, session=sid if reached else None, use=use, detail=detail,
                            returncode=0, log=str(log), model="mock", reached_model=reached)
