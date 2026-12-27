"""Shared helpers: atomic JSON state, logging, hashing, file locks, processes. Standard library only."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW: no console flashing up for child processes
_print_lock = threading.Lock()
_append_lock = threading.Lock()


# ---------------------------------------------------------------- text and time

def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def utf8_console() -> None:
    """Make stdout/stderr UTF-8 with replacement, so Chinese text never crashes a Windows console."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def log(msg: str, file: str | os.PathLike | None = None) -> str:
    """Print one time-stamped line (thread safe) and optionally append it to a log file."""
    line = f"[{now()}] {msg}"
    with _print_lock:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass  # a detached worker may have lost its console
        if file is not None:
            try:
                Path(file).parent.mkdir(parents=True, exist_ok=True)
                with open(file, "a", encoding="utf-8", errors="replace", newline="\n") as h:
                    h.write(line + "\n")
            except OSError:
                pass
    return line


def safe_name(s: str, limit: int = 80) -> str:
    """A file-name-safe form of an id (keys, gate ids, agent call names)."""
    out = re.sub(r"[^A-Za-z0-9._-]+", "_", str(s)).strip(".") or "x"
    if len(out) > limit:  # keep it unique when cut
        out = out[: limit - 9] + "_" + hashlib.sha256(str(s).encode("utf-8")).hexdigest()[:8]
    return out


_SURROGATE = re.compile("[\ud800-\udfff]")


def scrub(x: Any) -> Any:
    """Text (or JSON-like data) without lone UTF-16 surrogates; each becomes U+FFFD.
    json.loads accepts a broken escape such as "\\ud83d" from an agent, but the result cannot be encoded as
    UTF-8, so it would crash the first file write that carries it."""
    if isinstance(x, str):
        return _SURROGATE.sub("\ufffd", x) if _SURROGATE.search(x) else x
    if isinstance(x, dict):
        return {scrub(k): scrub(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [scrub(v) for v in x]
    return x


def utf8(text: str) -> bytes:
    """UTF-8 bytes of a text; never fails (see scrub)."""
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError:
        return scrub(text).encode("utf-8")


def rel(path: str | os.PathLike, root: str | os.PathLike) -> str:
    """Path relative to root with forward slashes when inside it, else absolute with forward slashes."""
    p, r = Path(path).resolve(), Path(root).resolve()
    try:
        return p.relative_to(r).as_posix()
    except ValueError:
        return p.as_posix()


# ---------------------------------------------------------------- files

def _replace(tmp: str, path: str) -> None:
    # antivirus and indexers hold files open for a moment on Windows; retry instead of failing the run
    for k in range(60):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 if k < 40 else 0.25)
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise OSError(f"cannot replace {path} (still locked by another program)")


def rename(src: str | os.PathLike, dst: str | os.PathLike) -> None:
    """Move a finished temporary directory (or file) to its place. dst must not exist.
    Same reason as _replace: on Windows a scanner may hold a freshly written file for a moment, and then the
    rename of its directory is refused."""
    for k in range(60):
        try:
            os.rename(src, dst)
            return
        except PermissionError:
            time.sleep(0.05 if k < 40 else 0.25)
    os.rename(src, dst)


def write_bytes(path: str | os.PathLike, data: bytes) -> None:
    """Atomic write: temporary file in the same directory, fsync, replace."""
    path = str(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}_{threading.get_ident()}"
    with open(tmp, "wb") as h:
        h.write(data)
        h.flush()
        try:
            os.fsync(h.fileno())
        except OSError:
            pass
    _replace(tmp, path)


def write_text(path: str | os.PathLike, text: str) -> None:
    write_bytes(path, utf8(text))


# write_bytes names its temporary file <name>.tmp<pid>_<thread id>; a process killed between the write and the
# replace leaves it behind
_TMP_NAME = re.compile(r"\.tmp(\d+)_\d+$")


def is_tmp_name(name: str) -> bool:
    """True for a temporary file of an atomic write (to be skipped when copying, hashing or packing a tree)."""
    return bool(_TMP_NAME.search(str(name)))


def ignore_tmp(_dir: str, names: list[str]) -> list[str]:
    """`ignore=` function for shutil.copytree that leaves such temporary files out."""
    return [n for n in names if is_tmp_name(n)]


def sweep_tmp(root: str | os.PathLike, min_age_s: float = 120.0) -> list[str]:
    """Remove the temporary files that killed writers left under root; returns what was removed.
    A file is stale when the process that wrote it is gone, or when it is older than any write can take
    (which also covers a reused pid number and this process's own threads)."""
    root, out, alive = Path(root), [], {}
    if not root.is_dir():
        return out
    for p in root.rglob("*.tmp*"):
        m = _TMP_NAME.search(p.name)
        try:
            if not m or not p.is_file():
                continue
            pid = int(m.group(1))
            stale = time.time() - p.stat().st_mtime > min_age_s
            if not stale and pid != os.getpid():
                if pid not in alive:
                    alive[pid] = pid_alive(pid)
                stale = not alive[pid]
            if stale:
                p.unlink()
                out.append(str(p))
        except OSError:
            pass
    return out


def read_text(path: str | os.PathLike, default: str | None = None) -> str | None:
    try:
        return Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return default


def jsave(path: str | os.PathLike, obj: Any, *, backup: bool = False) -> None:
    """Atomic JSON write. backup=True keeps the previous version as <path>.bak (rolling backup for state files)."""
    data = utf8(json.dumps(obj, indent=1, ensure_ascii=False))
    if backup and os.path.isfile(path):
        try:
            shutil.copyfile(path, f"{path}.bak")
        except OSError:
            pass
    write_bytes(path, data)


def jload(path: str | os.PathLike, default: Any = None, *, backup: bool = False, strict: bool = False) -> Any:
    """Read JSON. A missing file gives default. A file that stays unreadable gives the .bak copy (backup=True),
    then default, or raises ValueError when strict (never silently restart from empty state)."""
    path = str(path)
    err: Exception | None = None
    for cand in ([path, f"{path}.bak"] if backup else [path]):
        if not os.path.exists(cand):
            continue
        for _ in range(5):
            try:
                with open(cand, "rb") as h:
                    return json.loads(h.read().decode("utf-8-sig"))
            except (OSError, ValueError) as e:  # a writer may be replacing it right now
                err = e
                time.sleep(0.05)
    if strict and err is not None:
        raise ValueError(f"cannot read {path}: {err}")
    return default


def jappend(path: str | os.PathLike, row: dict) -> None:
    """Append one JSON line; safe against threads here and other processes (lock file beside it)."""
    path = str(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    line = utf8(json.dumps(row, ensure_ascii=False) + "\n")
    with _append_lock, FileLock(path + ".lock", timeout=30):
        with open(path, "ab") as h:
            h.write(line)
            h.flush()


def jlines(path: str | os.PathLike) -> list[dict]:
    """Rows of a .jsonl file; a cut or broken line is skipped."""
    out = []
    try:
        raw = Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return out
    for ln in raw.splitlines():
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return out


def tail(path: str | os.PathLike, n: int = 10, max_bytes: int = 65536) -> list[str]:
    """Last n lines of a text file without reading all of it."""
    try:
        with open(path, "rb") as h:
            h.seek(0, os.SEEK_END)
            size = h.tell()
            h.seek(max(0, size - max_bytes))
            lines = h.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-n:] if n > 0 else []


def last_json_object(text: str) -> dict | None:
    """The last top-level JSON object embedded in a text (the fallback when an agent did not write its reply file)."""
    dec, last, i = json.JSONDecoder(), None, 0
    text = text or ""
    while True:
        i = text.find("{", i)
        if i < 0:
            return last
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            last = scrub(obj)
        i = end


# ---------------------------------------------------------------- hashing

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(utf8(text))


def sha256(path: str | os.PathLike) -> str:
    """sha256 of a file's bytes."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


sha256_file = sha256


def sha256_tree(root: str | os.PathLike, skip: Iterable[str] = ("__pycache__",)) -> dict[str, str]:
    """{relative posix path: sha256} for every file under root (to prove read-only inputs stayed unchanged).
    Temporary files of atomic writes are not part of a tree."""
    root, skip, out = Path(root), set(skip), {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not (set(p.relative_to(root).parts) & skip) and not is_tmp_name(p.name):
            out[p.relative_to(root).as_posix()] = sha256(p)
    return out


# ---------------------------------------------------------------- token arithmetic

USAGE_KEYS = ("input", "cache_create", "cache_read", "output")


def eff_tokens(u: dict | None) -> float:
    """Effective tokens = input + cache_create + 0.1 * cache_read + output (SPEC section 6)."""
    u = u or {}
    g = lambda k: float(u.get(k) or 0)
    return g("input") + g("cache_create") + 0.1 * g("cache_read") + g("output")


# ---------------------------------------------------------------- file lock

try:
    import msvcrt as _msvcrt
except ImportError:
    _msvcrt = None
try:
    import fcntl as _fcntl
except ImportError:
    _fcntl = None


class FileLock:
    """Advisory lock on a file, between threads and between processes; the OS drops it when the holder dies.

        with FileLock(path, timeout=30): ...
        lk = FileLock(path); lk.acquire(blocking=False) -> bool; lk.release()
    """

    def __init__(self, path: str | os.PathLike, timeout: float | None = None, poll: float = 0.05):
        self.path, self.timeout, self.poll, self._h = str(path), timeout, poll, None

    def _try(self) -> bool:
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        if _msvcrt is None and _fcntl is None:  # no OS lock available: exclusive-create with stale detection
            try:
                fd = os.open(self.path + ".x", os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                owner = read_text(self.path + ".x", "") or ""
                if owner.strip().isdigit() and not pid_alive(int(owner)):
                    try:
                        os.unlink(self.path + ".x")
                    except OSError:
                        pass
                return False
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            self._h = True
            return True
        try:
            h = open(self.path, "a+b")
        except OSError:
            return False
        try:
            if _msvcrt is not None:
                h.seek(0)
                _msvcrt.locking(h.fileno(), _msvcrt.LK_NBLCK, 1)
            else:
                _fcntl.flock(h.fileno(), _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        except OSError:
            h.close()
            return False
        self._h = h
        return True

    def acquire(self, blocking: bool = True) -> bool:
        if self._h is not None:
            raise RuntimeError("lock already held by this object")
        t0 = time.monotonic()
        while not self._try():
            if not blocking:
                return False
            if self.timeout is not None and time.monotonic() - t0 > self.timeout:
                raise TimeoutError(f"could not lock {self.path} within {self.timeout}s")
            time.sleep(self.poll)
        return True

    def release(self) -> None:
        h, self._h = self._h, None
        if h is None:
            return
        if h is True:
            try:
                os.unlink(self.path + ".x")
            except OSError:
                pass
            return
        try:
            if _msvcrt is not None:
                h.seek(0)
                _msvcrt.locking(h.fileno(), _msvcrt.LK_UNLCK, 1)
            else:
                _fcntl.flock(h.fileno(), _fcntl.LOCK_UN)
        except OSError:
            pass
        h.close()

    @property
    def held(self) -> bool:
        return self._h is not None

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


file_lock = FileLock


# ---------------------------------------------------------------- processes

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]

    class _PE32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PE32)]
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PE32)]

    def _win_start(pid: int) -> int | None:
        h = _k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
                return None
            c, e, k, u = (wintypes.FILETIME() for _ in range(4))
            if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return None
            return (c.dwHighDateTime << 32) | c.dwLowDateTime
        finally:
            _k32.CloseHandle(h)

    def _ppid_table() -> list[tuple[int, int]]:
        snap = _k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == wintypes.HANDLE(-1).value:
            return []
        out, pe = [], _PE32()
        pe.dwSize = ctypes.sizeof(_PE32)
        try:
            ok = _k32.Process32FirstW(snap, ctypes.byref(pe))
            while ok:
                out.append((pe.th32ProcessID, pe.th32ParentProcessID))
                ok = _k32.Process32NextW(snap, ctypes.byref(pe))
        finally:
            _k32.CloseHandle(snap)
        return out

    def _kill(pid: int, hard: bool = True) -> None:
        h = _k32.OpenProcess(0x1, False, int(pid))  # PROCESS_TERMINATE
        if h:
            _k32.TerminateProcess(h, 1)
            _k32.CloseHandle(h)
else:
    def _ppid_table() -> list[tuple[int, int]]:
        try:
            raw = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        out = []
        for ln in raw.decode("utf-8", errors="replace").splitlines():
            f = ln.split()
            if len(f) == 2 and f[0].isdigit() and f[1].isdigit():
                out.append((int(f[0]), int(f[1])))
        return out

    def _kill(pid: int, hard: bool = True) -> None:
        try:
            os.kill(pid, signal.SIGKILL if hard else signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


def proc_start(pid: int | None) -> str | None:
    """An opaque token of when the process started; None when it is not running.
    (pid, token) identifies a process even after the pid number has been reused."""
    if not pid or int(pid) <= 0:
        return None
    pid = int(pid)
    if WINDOWS:
        t = _win_start(pid)
        return None if t is None else str(t)
    try:  # Linux: field 22 of /proc/<pid>/stat, counted after the ")" that ends the command name
        f = Path(f"/proc/{pid}/stat").read_text(errors="replace").rsplit(")", 1)[1].split()
        return None if f[0] == "Z" else f[19]
    except (OSError, IndexError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass
    except OSError:
        return None
    try:  # macOS and other POSIX
        r = subprocess.run(["ps", "-o", "stat=,lstart=", "-p", str(pid)], capture_output=True, timeout=20)
        s = r.stdout.decode("utf-8", errors="replace").strip()
        if not s or s.startswith("Z"):
            return None
        return s.split(None, 1)[1] if " " in s else s
    except (OSError, subprocess.SubprocessError, IndexError):
        return "unknown"


def pid_alive(pid: int | None, start: str | None = None) -> bool:
    """True when the process runs; with start given, only when it is the same process (not a reused pid)."""
    s = proc_start(pid)
    if s is None:
        return False
    return start is None or s == "unknown" or str(start) == s


def proc_tree(pid: int) -> list[int]:
    """pid and all its descendants (parents first)."""
    kids: dict[int, list[int]] = {}
    for c, p in _ppid_table():
        kids.setdefault(p, []).append(c)
    t0 = _win_start(pid) if WINDOWS else None
    out, todo, seen = [], [int(pid)], set()
    while todo:
        p = todo.pop(0)
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
        for c in kids.get(p, []):
            if c in (0, p):
                continue
            if WINDOWS and t0 is not None:
                # Windows keeps the parent pid of a dead parent; a "child" older than the root is a reused number
                tc = _win_start(c)
                if tc is not None and tc < t0:
                    continue
            todo.append(c)
    return out


def kill_tree(pid: int | None, grace: float = 3.0) -> list[int]:
    """Stop a process and everything it started. Returns the pids that were signalled."""
    if not pid or not pid_alive(pid):
        return []
    pids = proc_tree(int(pid))
    if WINDOWS:
        for p in pids:
            _kill(p)
    else:
        for p in pids:
            _kill(p, hard=False)
        t0 = time.monotonic()
        while time.monotonic() - t0 < grace and any(pid_alive(p) for p in pids):
            time.sleep(0.1)
        for p in pids:
            if pid_alive(p):
                _kill(p)
    t0 = time.monotonic()
    while time.monotonic() - t0 < grace and pid_alive(pid):
        time.sleep(0.05)
    return pids


def decode(b: bytes | None) -> str:
    return (b or b"").decode("utf-8", errors="replace")


def run(argv: Sequence[str], *, cwd: str | os.PathLike | None = None, timeout: float | None = None,
        env: dict | None = None, input: bytes | str | None = None) -> tuple[int, str]:
    """Run a command (argv list, never a shell string); returns (returncode, stdout+stderr as text).
    On timeout the whole process tree is stopped and TimeoutError is raised with the output so far."""
    if isinstance(input, str):
        input = input.encode("utf-8")
    kw: dict = {"start_new_session": True} if not WINDOWS else {"creationflags": NO_WINDOW}
    p = subprocess.Popen([str(a) for a in argv], cwd=None if cwd is None else str(cwd), env=env,
                         stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    try:
        out, _ = p.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        try:
            out, _ = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            out = b""
        raise TimeoutError(decode(out)[-4000:]) from None
    except BaseException:
        kill_tree(p.pid)
        raise
    return p.returncode, decode(out)
