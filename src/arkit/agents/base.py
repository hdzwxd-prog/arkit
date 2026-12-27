"""Agent adapter core (SPEC section 5): one call = one headless turn of an agent CLI.

``run_agent`` saves the prompt, starts the CLI in ``workdir`` with no console window, streams its raw
events to a log file, kills the whole process tree on timeout, and maps what happened to one terminal
status. The per-CLI modules (claude, codex, agy) only build the command line and read the event stream;
``mock`` starts no process at all.

Standard library only. Nothing here retries: retry, back-off, hold and follow-up turns belong to the
engine, which decides by ``status`` and ``reached_model``.
"""
from __future__ import annotations

import json
import locale
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Sequence, TypedDict

STATUSES = ("ok", "refused", "quota", "transient", "too_large", "no_session", "auth", "denied",
            "timeout", "killed", "budget", "error")
ACCESS = ("read", "write", "full")
CLIS = ("claude", "codex", "agy", "mock")
NOWIN = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW: no console flashes up on Windows
LOG_MAX_BYTES = 256 * 2**20    # a runaway event log is stopped, not left to fill the disk
DISK_MIN_BYTES = 2 * 2**30
POLL_S = 2.0
QUICK_MAX_BYTES = 2**20   # a probe answers in a few lines; never read more than this back
DETECT_MAX_S = 90.0      # detect() as a whole is back by then, whatever a CLI or a slow disk does
SELFTEST_PROMPT = 'Reply with the JSON object {"ok": true} and nothing else.'
IMAGES_NOTE = "\n\nImages to inspect (open these image files with your file or image viewing tool): "


class Usage(TypedDict):
    input: int
    cache_create: int
    cache_read: int
    output: int
    cost_usd: float | None


class AgentResult(TypedDict):
    status: str
    text: str
    session: str | None
    usage: Usage
    detail: str
    returncode: int | None
    seconds: float
    log: str
    cli: str
    model: str
    reached_model: bool


def usage(input: int = 0, cache_create: int = 0, cache_read: int = 0, output: int = 0,
          cost_usd: float | None = None) -> Usage:
    n = lambda v: max(0, int(v or 0))  # noqa: E731
    return {"input": n(input), "cache_create": n(cache_create), "cache_read": n(cache_read),
            "output": n(output), "cost_usd": cost_usd}


def dec(b: bytes | None) -> str:
    """Bytes from a CLI: utf-8, else the console code page (Windows tools still print in it), else replace."""
    b = b or b""
    for enc in ("utf-8", locale.getpreferredencoding(False) or "utf-8"):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return b.decode("utf-8", "replace")


def events(out: str):
    """JSON objects of a JSONL stream. Wrappers print banners, and a tail can start mid-line: skip those."""
    for line in out.splitlines():
        i = line.find("{")
        if i < 0:
            continue
        try:
            ev = json.loads(line[i:])
        except ValueError:
            continue
        if isinstance(ev, dict):
            yield ev


def parse_json_tail(text: str):
    """Extract the last top-level JSON object/array from text (tolerates code fences). None if absent."""
    if not text:
        return None
    t = text.strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    m = list(re.finditer(r"```(?:json)?\s*(.*?)```", t, re.S))
    for blk in reversed(m):
        try:
            return json.loads(blk.group(1))
        except ValueError:
            pass
    d = json.JSONDecoder()
    for i in [k for k, ch in enumerate(t) if ch in "{["]:
        try:
            _, end = d.raw_decode(t[i:])
        except ValueError:
            continue
        if not t[i + end:].strip().strip("`"):
            return d.raw_decode(t[i:])[0]
    return None


# ---------------------------------------------------------------- failure text -> status
_I = re.I
AUTH_RE = re.compile(r"please (run /login|sign in|log ?in)|not (logged|signed) in|invalid api key|"
                     r"authentication_error|authentication (required|failed|timed out)|failed to authenticate|unauthori[sz]ed|\b401\b|login required|no credentials|"
                     r"OAuth token.{0,30}(expired|revoked|invalid)", _I)
TOO_LARGE_RE = re.compile(r"Request (body )?too large|Autocompact is thrashing|context.?length|"
                          r"context window|maximum context|prompt is too long", _I)
QUOTA_RE = re.compile(r"(usage|session|weekly|opus|fable|5-hour|rate).{0,20}limit|limit reached|"
                      r"hit your.{0,20}limit|out of .{0,15}usage|rate.?limit|usage.?limit|quota|"
                      r"too many requests|\b429\b|credits|RESOURCE_EXHAUSTED|exhausted|额度|限流", _I)
# Tested before the refusal patterns: a TLS EOF saying "in violation of protocol" is not a refusal.
NET_RE = re.compile(r"URLError|SSLError|SSLEOFError|in violation of protocol|"
                    r"Connection(Reset|Aborted|Refused)Error|connection (reset|refused|aborted|error|closed)|"
                    r"stream disconnected|timed out|ECONNRESET|ETIMEDOUT|ENOTFOUND|socket hang up|fetch failed", _I)
REFUSAL_RE = re.compile(r"safeguard|usage polic|content.?polic|safety polic|policy violation|violat|blocked by|"
                        r"unable to respond to this request|stop_reason.{0,20}refusal|reasoning_extraction|"
                        r"\bI(?: am|'m|’m)? (?:cannot|can.t|unable to|not able to|won.t) (?:assist|help)|"
                        r"cannot (help|assist)|unable to (help|assist)", _I)
SOFT_RE = re.compile(r"API Error|\b(50[0-9]|529)\b|overloaded|temporarily unavailable|unavailable|\bEOF\b|"
                     r"timeout|\[Historical tool calls", _I)
POLITE_MAX = 600  # a refusal inside a normally finished turn is short; long answers may merely quote one


def classify(text: str, extra_refusal: Sequence[str] = ()) -> str | None:
    """Status for an error text, or None when nothing is recognised. The order is the lesson."""
    t = text or ""
    if AUTH_RE.search(t):
        return "auth"
    if TOO_LARGE_RE.search(t):
        return "too_large"
    if QUOTA_RE.search(t):
        return "quota"
    if NET_RE.search(t):
        return "transient"
    if REFUSAL_RE.search(t) or any(re.search(p, t, _I) for p in extra_refusal):
        return "refused"
    if SOFT_RE.search(t):
        return "transient"
    return None


def polite_refusal(text: str, extra_refusal: Sequence[str] = ()) -> bool:
    """Some models decline inside a successful turn. Only the agent's own short final message counts."""
    t = (text or "").strip()
    return bool(t) and len(t) <= POLITE_MAX and not NET_RE.search(t) and (
        bool(REFUSAL_RE.search(t)) or any(re.search(p, t, _I) for p in extra_refusal))


def last_line(text: str, n: int = 300) -> str:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    return lines[-1][:n] if lines else ""


# ---------------------------------------------------------------- binaries and processes
def is_shim(path: str) -> bool:
    return os.name == "nt" and path.lower().endswith((".cmd", ".bat"))


def which(name: str, *more: str) -> str | None:
    """PATH lookup, then well-known install places. A .ps1 shim is never returned (not startable)."""
    w = shutil.which(name)
    if w and not w.lower().endswith(".ps1"):
        return w
    for p in more:
        if p and os.path.isfile(p):
            return p
    return None


def run_quick(argv: Sequence[str], timeout: float = 30, env: dict | None = None) -> tuple[int | None, str, str]:
    """A short helper call (--version, login status). Never raises, and is back at `timeout` whatever
    the CLI does: (None, partial stdout, "... TimeoutExpired ...") then.

    Output goes to temp files, not pipes. A CLI is often a launcher (.cmd shim, proxy, node wrapper)
    whose child inherits the pipes; reading them after killing the launcher blocks until that child
    exits (measured: a 3 s timeout returned after 40 s). On timeout the whole tree is killed."""
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=out, stderr=err, env=env,
                                    creationflags=NOWIN, start_new_session=(os.name != "nt"))
            note = ""
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                note = f"TimeoutExpired: {os.path.basename(str(argv[0]))} gave no answer in {timeout:g} s"
            finally:  # also on Ctrl-C: a probe must not outlive the command that started it
                kill_tree(proc)
            if note:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass

            def text(f) -> str:
                f.seek(0)
                return dec(f.read(QUICK_MAX_BYTES))
            return (None if note else proc.returncode), text(out), (text(err) + "\n" + note).strip() if note \
                else text(err)
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", f"{type(e).__name__}: {e}"


def together(*calls):
    """Run zero-argument callables at the same time and return their results in order. Probes are
    independent and each can take its whole timeout, so the wait is the slowest one, not the sum."""
    res: list = [None] * len(calls)

    def work(i: int) -> None:
        try:
            res[i] = calls[i]()
        except BaseException as e:  # re-raised in the caller's thread below
            res[i] = _Raised(e)
    threads = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(1, len(calls))]
    for t in threads:
        t.start()
    if calls:
        work(0)
    for t in threads:
        t.join()
    for r in res:
        if isinstance(r, _Raised):
            raise r.exc
    return res


class _Raised:
    def __init__(self, exc: BaseException):
        self.exc = exc


def kill_tree(proc: subprocess.Popen) -> None:
    """The CLI starts node, shells and compute children; killing only the parent leaves them running."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:  # no pipes here, so this timeout holds; not run_quick, which calls kill_tree itself
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, creationflags=NOWIN)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            try:
                proc.wait(timeout=5)
                break
            except subprocess.TimeoutExpired:
                continue
    try:  # taskkill can be denied on locked-down accounts; the direct kill still stops the parent
        proc.kill()
    except OSError:
        pass


def child_env(cli: str, extra: dict | None = None) -> dict:
    """Environment of the CLI process: ours, minus what the adapter says must not leak, plus the call's own."""
    env = dict(os.environ)
    clean = getattr(_adapter(cli), "clean_env", None)
    if clean and not (extra or {}).get("ARKIT_KEEP_HOST_ENV"):
        env = clean(env)
    return {**env, **{k: str(v) for k, v in (extra or {}).items()}, "PYTHONUTF8": "1"}


_SEMS: dict[str, threading.BoundedSemaphore] = {}
_SEM_LOCK = threading.Lock()


def _sem(profile: dict) -> threading.BoundedSemaphore:
    """One semaphore per profile: `max_parallel` turns of that login at once, across all threads."""
    key = str(profile.get("name") or f"{profile.get('cli')}|{profile.get('bin') or ''}")
    with _SEM_LOCK:
        if key not in _SEMS:
            _SEMS[key] = threading.BoundedSemaphore(max(1, int(profile.get("max_parallel") or 1)))
        return _SEMS[key]


def tier_of(profile: dict, tier: str) -> tuple[str, str]:
    """(model, effort) of a tier; a missing tier falls back to standard; empty = the account default."""
    tiers = profile.get("tiers") or {}
    t = tiers.get(tier) or tiers.get("standard") or {}
    return str(t.get("model") or ""), str(t.get("effort") or "")


def _keep_old(path: Path) -> None:
    """A second turn under the same name must not erase the audit trail of the first."""
    if not path.exists():
        return
    k = 1
    while (old := path.with_name(f"{path.name}.prev{k}")).exists():
        k += 1
    try:
        path.replace(old)
    except OSError:
        pass


def _adapter(cli: str):
    from . import agy, claude, codex
    return {"claude": claude, "codex": codex, "agy": agy}[cli]


def make_result(cli: str, status: str, *, text: str = "", session: str | None = None, use: Usage | None = None,
                detail: str = "", returncode: int | None = None, seconds: float = 0.0, log: str = "",
                model: str = "", reached_model: bool = False) -> AgentResult:
    assert status in STATUSES, status
    return {"status": status, "text": text or "", "session": session or None, "usage": use or usage(),
            "detail": (detail or "")[:500], "returncode": returncode, "seconds": round(seconds, 2),
            "log": log, "cli": cli, "model": model or "", "reached_model": bool(reached_model)}


def run_agent(profile: dict, workdir: Path, prompt: str, *, name: str, tier: str = "standard",
              access: str = "full", session: str | None = None, images: Sequence[str] = (),
              timeout_s: int = 6 * 3600, env: dict | None = None, log_dir: Path | None = None) -> AgentResult:
    """Run one turn and return its AgentResult. Raises only for caller mistakes (unknown cli or access)."""
    cli = str(profile.get("cli") or "")
    if cli not in CLIS:
        raise ValueError(f"unknown agent cli {cli!r}; expected one of {CLIS}")
    if access not in ACCESS:
        raise ValueError(f"unknown access {access!r}; expected one of {ACCESS}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name):
        raise ValueError(f"agent call name {name!r} must be a plain file-name stem")
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    log_dir = Path(log_dir).resolve() if log_dir else workdir / ".arkit" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    model, effort = tier_of(profile, tier)
    images = [str(i) for i in images]
    if images and cli != "codex":  # codex attaches them for real; the others open them from disk
        prompt += IMAGES_NOTE + ", ".join(images)
    pfile, logf = log_dir / f"{name}.prompt.md", log_dir / f"{name}.events.jsonl"
    for f in (pfile, logf, log_dir / f"{name}.stderr.txt"):
        _keep_old(f)
    with open(pfile, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(prompt)
    call_env = {**(profile.get("env") or {}), **(env or {})}
    t0 = time.time()
    with _sem(profile):
        if cli == "mock":
            from . import mock
            r = mock.run(profile, workdir, prompt, name=name, session=session, env=call_env, log=logf)
        else:
            r = _run_cli(cli, profile, workdir, name=name, model=model, effort=effort, access=access,
                         session=session, images=images, timeout_s=timeout_s, env=call_env,
                         pfile=pfile, logf=logf)
    r["seconds"] = round(time.time() - t0, 2)
    r["model"] = r["model"] or model
    return r


def _run_cli(cli, profile, workdir, *, name, model, effort, access, session, images, timeout_s, env,
             pfile, logf) -> AgentResult:
    ad = _adapter(cli)
    fail = lambda detail, status="error": make_result(cli, status, detail=detail, log=str(logf), model=model)  # noqa: E731
    exe = ad.find(profile.get("bin") or "")
    if not exe:
        return fail(f"{cli} binary not found; install it or set [agents.<profile>] bin in arkit.toml")
    for i in images:
        if not (workdir / i).is_file():
            return fail(f"image not found: {i}")
    ctx = {"workdir": workdir, "name": name, "model": model, "effort": effort, "access": access,
           "session": session, "images": images, "prompt_file": pfile, "log_dir": logf.parent, "log_file": logf,
           "timeout_s": timeout_s, "extra_args": [str(a) for a in profile.get("extra_args") or ()],
           "extra_refusal": list(profile.get("refusal_patterns") or ())}
    argv = [exe] + ad.build(ctx)
    if is_shim(exe) and any(re.search(r'[%^&|<>"\r\n]', a) for a in argv[1:]):
        # cmd.exe re-parses the line of a .cmd shim; such characters would change the command
        return fail(f"{cli} is a .cmd shim and an argument has a cmd.exe special character; "
                    "set bin to the real executable")
    errf = logf.with_name(f"{name}.stderr.txt")
    full_env = child_env(cli, env)
    stall_s = float(profile.get("stall_s") or 0)
    why = ""
    try:
        # stdin is the prompt file itself: bytes exactly as written, EOF at the end, no pipe to deadlock on
        with open(logf, "wb") as out, open(errf, "wb") as err, \
                (open(pfile, "rb") if ad.STDIN_PROMPT else open(os.devnull, "rb")) as stdin:
            try:
                proc = subprocess.Popen(argv, cwd=str(workdir), stdin=stdin, stdout=out, stderr=err, env=full_env,
                                        creationflags=NOWIN, start_new_session=(os.name != "nt"))
            except OSError as e:
                return fail(f"cannot start {exe}: {e}")
            t0 = seen_t = last_disk = time.time()
            seen = 0
            try:
                while True:
                    try:
                        proc.wait(timeout=POLL_S)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    now, size = time.time(), _size(logf)
                    if size != seen:
                        seen, seen_t = size, now
                    if now - t0 > timeout_s:
                        why = f"timeout after {int(timeout_s)} s"
                    elif size > LOG_MAX_BYTES:
                        why = f"event log over {LOG_MAX_BYTES >> 20} MB"
                    elif stall_s and now - seen_t > stall_s:
                        why = f"stalled: no output for {int(stall_s)} s"
                    elif now - last_disk > 60:
                        last_disk = now
                        if shutil.disk_usage(logf.parent).free < DISK_MIN_BYTES:
                            why = "disk nearly full"
                    if why:
                        kill_tree(proc)
                        try:
                            proc.wait(timeout=30)
                        except subprocess.TimeoutExpired:
                            pass
                        break
            except BaseException:  # Ctrl-C or a stop of the orchestrator must not orphan the agent
                kill_tree(proc)
                raise
    except OSError as e:
        return fail(f"log files not writable: {e}")
    out_s, err_s = dec(_read(logf)), dec(_read(errf))
    p = ad.parse(out_s, err_s, proc.returncode, ctx)
    r = make_result(cli, p["status"], text=p.get("text", ""), session=p.get("session") or None,
                    use=p.get("usage"), detail=p.get("detail", ""), returncode=proc.returncode,
                    log=str(logf), model=p.get("model") or model, reached_model=p.get("reached_model", False))
    if why and r["status"] != "ok":  # a turn that finished just before the kill keeps its result
        r["status"] = "timeout" if why.startswith("timeout") else "error" if "log" in why or "disk" in why \
            else "killed"
        r["detail"] = why
    return r


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _read(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError:
        return b""


# ---------------------------------------------------------------- detect / selftest
def detect(bins: dict | None = None, only: Sequence[str] | None = None,
           max_s: float | None = None) -> dict:
    """For each CLI: found, path, version, logged_in (True / False / None = unknown), note.

    Best effort and free: only --version and the CLI's own login-status command run, never a model call.
    ``bins`` maps a CLI name to a configured binary path. ``only`` names the CLIs to look at (default
    all three); the others are left out of the answer, `mock` is always in it.

    The CLIs are probed at the same time and the whole call is back within ``max_s`` (DETECT_MAX_S):
    a CLI that has not answered by then is reported as such, so one unresponsive install cannot stall
    `arkit doctor`, `init` or a plan check.
    """
    names = [c for c in ("claude", "codex", "agy") if only is None or c in only]
    max_s = DETECT_MAX_S if max_s is None else max_s
    out = {c: {"found": False, "path": "", "version": "", "logged_in": None, "note": ""} for c in names}

    def one(cli: str) -> None:
        info = out[cli]
        try:
            ad = _adapter(cli)
            exe = ad.find((bins or {}).get(cli) or "")
            info.update(found=bool(exe), path=exe or "")
            if exe:
                info.update(ad.probe(exe, child_env(cli)))
            else:
                info["note"] = ad.INSTALL_HINT
        except Exception as e:  # a broken install must not break `arkit doctor`
            info["note"] = f"probe failed: {type(e).__name__}: {e}"
    threads = {c: threading.Thread(target=one, args=(c,), daemon=True, name=f"arkit-detect-{c}") for c in names}
    for t in threads.values():
        t.start()
    end = time.monotonic() + max_s
    for c, t in threads.items():
        t.join(max(0.0, end - time.monotonic()))
        if t.is_alive():  # hand out a copy: the late thread keeps writing into its own dict
            late = dict(out[c])
            late["timed_out"] = True
            late["note"] = (f"{c} did not answer within {max_s:g} s"
                            + (f" ({late['path']})" if late["path"] else "")
                            + "; start it once by hand to see why, or set bin to another install")
            out[c] = late
    out["mock"] = {"found": True, "path": "", "version": "builtin", "logged_in": True,
                   "note": "offline stand-in; starts no process"}
    return out


def selftest(profile: dict, *, tier: str = "cheap", timeout_s: int = 300) -> AgentResult:
    """One tiny real call in an empty temp directory. `ok` only if the reply carries {"ok": true}."""
    with tempfile.TemporaryDirectory(prefix="arkit-selftest-", ignore_cleanup_errors=True) as d:
        r = run_agent(profile, Path(d) / "work", SELFTEST_PROMPT, name="selftest", tier=tier, access="read",
                      timeout_s=timeout_s, log_dir=Path(d) / "log")
        try:  # the temp dir goes away; keep the short stream inside the result for the caller
            raw = Path(r["log"]).read_text(encoding="utf-8", errors="replace")[-4000:]
        except OSError:
            raw = ""
        r["log"] = ""
    if r["status"] == "ok":
        reply = parse_json_tail(r["text"])
        if not (isinstance(reply, dict) and reply.get("ok") is True):
            r["status"], r["detail"] = "error", "unexpected reply: " + r["text"][:200]
    if r["status"] != "ok" and not r["detail"]:
        r["detail"] = last_line(raw)
    return r


def _main(argv: Sequence[str] | None = None) -> int:
    """python -m arkit.agents detect | selftest <cli> [model] [effort]   (debug aid; `arkit doctor` is the user door)"""
    a = list(sys.argv[1:] if argv is None else argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    if a[:1] == ["detect"]:
        print(json.dumps(detect(), ensure_ascii=False, indent=1))
        return 0
    if a[:1] == ["selftest"] and len(a) >= 2:
        prof = {"cli": a[1], "tiers": {"cheap": {"model": a[2] if len(a) > 2 else "",
                                                 "effort": a[3] if len(a) > 3 else ""}}}
        r = selftest(prof)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["status"] == "ok" else 1
    print(_main.__doc__)
    return 2
