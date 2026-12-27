"""Spread a shard command over a backend: N parts at once, retries, one line per finished part, `far: end` at the end.

The contract with the user's script is three environment variables and nothing else:

    S, N, P = (int(os.environ.get(k, d)) for k, d in (("SHARD", 0), ("SHARDS", 1), ("PROCS", 1)))
    if __name__ == "__main__":
        with Pool(P) as p: ... p.imap_unordered(case, cases[S::N]) ...   # one printed line per case; write out/part_{S}.csv

`{shard}` and `{nshards}` in the command and in the result patterns stand for the part's number and the number of parts.

Backends: "local" = worker processes on this machine, sized from the free cores and `[compute] workers`;
"ssh" = the hosts of `[compute.hosts]`, filled according to their load, files moved with tar over ssh (POSIX hosts).
Both print the same lines, so a prompt that waits for `far: end` needs no change between a laptop and a fleet.

Bookkeeping lives in `<cwd>/.arkit-jobs/<job>/`: state.json, logs/shard_<i>.try<k>.log, a `stop` flag file.
Processes are ended only through that record (handles the dispatcher holds, recorded pids checked against their start
time, the job's own directory on a host), never by matching command lines: other jobs run scripts of the same names.
"""
from __future__ import annotations

import collections
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import tomllib
from pathlib import Path
from typing import Callable, Sequence

WIN = os.name == "nt"
STATE_DIR = ".arkit-jobs"
END = "far: end"
# one BLAS thread per process (a pool of P processes with all threads each would oversubscribe the machine P times)
ONE = dict(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1",
           MPLBACKEND="Agg")
WIN_POOL_MAX = 60          # a multiprocessing pool hangs above 60 workers on Windows
# seconds; tests shorten them
TIMING = {"poll": 2.0,              # nothing to hand out, parts still running (one may come back for its second try)
          "busy_poll": 15.0,        # work waits but this host has no room
          "settle": 8.0,            # let a started part's load show before the host is looked at again
          "force_after": 180.0,     # everything busy this long: one part per host goes ahead anyway
          "other_host_after": 60.0,  # a second try belongs on another host, unless it waited this long
          "lost_sleep": 60.0,       # the host could not be reached
          "wait_note": 300.0,       # say that parts wait
          "give_up": 1800.0,        # no host took anything this long and nothing runs: the rest counts as failed
          "stop_poll": 0.5}
DEFAULTS = {"backend": "local", "workers": 0, "mem_limit_pct": 80, "tries": 2, "hosts": {}}
RULE_HEAD = "Parallel computing (mandatory):"
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
_REMOTE_PATH = re.compile(r"^[\w.~$/+-]+$")
_PATTERN = re.compile(r"^[\w.*?\[\]/+-]+$")
_print_lock = threading.Lock()


class JobBusy(RuntimeError):
    """A spread of the same job is still running in this directory."""


def say(line: str) -> None:
    with _print_lock:
        try:
            print(line, flush=True)
        except UnicodeEncodeError:      # a console in a legacy code page must not end the run
            print(line.encode("ascii", "replace").decode(), flush=True)


# ------------------------------------------------------------------------------------------------ small helpers

def _jsave(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for k in range(20):                 # a reader on Windows holds the file for a moment
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (k + 1))
    os.replace(tmp, path)


def _jload(path: Path, default):
    for _ in range(5):
        try:
            return json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return default
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.05)
    return default


def jobname(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[-50:].strip("-")


def default_job(root: Path, cmd: str, nshards: int) -> str:
    """The same command in the same directory gets the same name (so a second call resumes); another command another
    name (so independent batches can run side by side)."""
    h = hashlib.sha1(f"{root}|{cmd}|{nshards}".encode("utf-8")).hexdigest()[:6]
    return f"{jobname(root.name)[:40] or 'job'}-{h}"


def popen(argv, **kw) -> subprocess.Popen:
    """Every process of a job starts as the head of its own group, so its whole tree can be ended at once."""
    kw.setdefault("stdin", subprocess.DEVNULL)
    kw.setdefault("stdout", subprocess.PIPE)
    kw.setdefault("stderr", subprocess.STDOUT)
    if WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(argv, **kw)


def kill_tree(pid: int, group: bool = True) -> None:
    if WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, stdin=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        return
    try:
        os.killpg(pid, signal.SIGKILL) if group else os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def proc_token(pid: int) -> str | None:
    """The start time of a running process, None when there is none. A recorded pid is only ended when this still
    matches, so a number the system gave to somebody else's process later is never touched."""
    try:
        if WIN:
            import ctypes
            from ctypes import wintypes as W
            k = ctypes.windll.kernel32
            k.OpenProcess.restype = W.HANDLE
            k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
            k.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
            k.GetExitCodeProcess.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
            k.CloseHandle.argtypes = [W.HANDLE]
            h = k.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return None
            try:
                t = [W.FILETIME() for _ in range(4)]
                code = W.DWORD()
                if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in t)) or not k.GetExitCodeProcess(h, ctypes.byref(code)):
                    return None
                return f"{t[0].dwHighDateTime}:{t[0].dwLowDateTime}" if code.value == 259 else None   # 259 = still active
            finally:
                k.CloseHandle(h)
        stat = Path(f"/proc/{int(pid)}/stat")
        if Path("/proc/self/stat").exists():
            f = stat.read_text().rsplit(")", 1)[1].split()
            return None if f[0] == "Z" else f[19]
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
        return r.stdout.decode("utf-8", "replace").strip() or None
    except Exception:
        return None


def _cores() -> int:
    for f in (getattr(os, "process_cpu_count", None), lambda: len(os.sched_getaffinity(0)), os.cpu_count):
        try:
            n = f() if f else None
            if n:
                return int(n)
        except (AttributeError, OSError):
            pass
    return 1


def _win_busy(sample_s: float = 0.25) -> float:
    import ctypes
    from ctypes import wintypes as W

    def times():
        a, b, c = W.FILETIME(), W.FILETIME(), W.FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(a), ctypes.byref(b), ctypes.byref(c))
        return [(x.dwHighDateTime << 32) + x.dwLowDateTime for x in (a, b, c)]
    i0, k0, u0 = times()
    time.sleep(sample_s)
    i1, k1, u1 = times()
    total = (k1 - k0) + (u1 - u0)           # kernel time includes idle time
    return max(0.0, min(1.0, 1 - (i1 - i0) / total)) if total > 0 else 0.0


def _mem_pct() -> float | None:
    try:
        if WIN:
            import ctypes
            from ctypes import wintypes as W

            class M(ctypes.Structure):
                _fields_ = [("n", W.DWORD), ("load", W.DWORD)] + [(x, ctypes.c_ulonglong) for x in "abcdefg"]
            m = M()
            m.n = ctypes.sizeof(M)
            return float(m.load) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)) else None
        d = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
        return 100.0 * (1 - int(d["MemAvailable"].split()[0]) / int(d["MemTotal"].split()[0]))
    except Exception:
        return None                          # unknown (e.g. macOS): memory does not hold work back


def local_load() -> tuple[int | None, int, float | None]:
    """Busy cores (None = cannot tell), cores this process may use, percent of memory in use (None = cannot tell)."""
    cores, busy = _cores(), None
    try:
        if hasattr(os, "getloadavg"):
            busy = os.getloadavg()[0]
        elif WIN:
            busy = _win_busy() * (os.cpu_count() or cores)
    except Exception:
        busy = None
    return (None if busy is None else min(cores, int(round(busy)))), cores, _mem_pct()


def local_workers(cfg: dict, load=None) -> int:
    """[compute] workers, or the free cores less two for the user and the system (at least one)."""
    env = os.environ.get("ARKIT_WORKERS", "")
    if env.isdigit() and int(env) > 0:
        return int(env)
    if int(cfg.get("workers") or 0) > 0:
        return int(cfg["workers"])
    busy, cores, _ = load or local_load()
    return max(1, min(cores - 2, cores - (busy or 0)))


# ------------------------------------------------------------------------------------------------ configuration

def find_project(start: Path) -> Path | None:
    p = Path(start).resolve()
    for d in (p, *p.parents):
        if (d / "arkit.toml").is_file():
            return d
    return None


def compute_config(project=None, cwd: Path | None = None) -> dict:
    """The [compute] table over the defaults. `project` may be a project object (.config), a config dict (whole or the
    compute table), a project directory, or None (found by walking up from `cwd`)."""
    c = None
    if project is not None and not isinstance(project, (str, Path, dict)):
        c = getattr(project, "config", None)
        project = getattr(project, "root", None) if c is None else None
    if isinstance(project, dict):
        c = project
    if c is None:
        root = Path(project) if project else find_project(Path(cwd or "."))
        c = {}
        if root and (Path(root) / "arkit.toml").is_file():
            try:
                from arkit.config import load as _load           # the project's merged view when the core is there
                c = _load(Path(root))
            except Exception:
                c = tomllib.loads((Path(root) / "arkit.toml").read_text("utf-8"))
    if isinstance(c.get("compute"), dict):
        c = c["compute"]
    elif not {"backend", "hosts", "workers"} & set(c):
        c = {}                                # a whole config without a [compute] table
    out = {**DEFAULTS, **{k: v for k, v in c.items() if v is not None}}
    if out["backend"] not in ("local", "ssh"):
        raise ValueError(f"[compute] backend 只能是 local 或 ssh (unknown backend: {out['backend']!r})")
    if out["backend"] == "ssh" and not out["hosts"]:
        raise ValueError("[compute] backend = \"ssh\" 但 [compute.hosts] 为空 (no hosts configured)")
    return out


# ------------------------------------------------------------------------------------------------ backends

class LocalHost:
    """This machine. The job directory is the working directory itself, so nothing is copied."""
    remote = False
    force = True

    def __init__(self, root: Path, slots: int, procs: int):
        self.name, self.root, self.slots, self.procs = "local", root, slots, procs
        self.gate = threading.Lock()

    def room(self):
        return True                          # sized from the free cores when the spread started

    def deliver(self):
        return None

    def start(self, i: int, n: int, cmd: str) -> subprocess.Popen:
        env = dict(os.environ, **ONE, SHARD=str(i), SHARDS=str(n), PROCS=str(self.procs))
        # `python` in the command means the interpreter that runs the kit
        env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
        if WIN:                               # the command is a shell line by contract; cmd.exe needs it unquoted
            return popen(cmd, shell=True, cwd=self.root, env=env)
        return popen(["/bin/sh", "-c", cmd], cwd=self.root, env=env)

    def pull(self, patterns):
        return True

    def stop(self):
        return None

    def clean(self):
        return None

    def load(self):
        return local_load()


class SshTransport:
    """How a command reaches a host. Tests and other transports replace `popen`."""
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=30"]

    def popen(self, dest: str, remote_cmd: str, **kw) -> subprocess.Popen:
        return popen(["ssh", *self.opts, dest, remote_cmd], **kw)


# ends what runs inside the job's directory on a host: by current directory where /proc tells it, else by the recorded pids
_REMOTE_STOP = r"""D=$(cd %s 2>/dev/null && pwd -P) || { echo "0 processes ended"; exit 0; }
n=0
if [ -e /proc/self/cwd ]; then
  for p in /proc/[0-9]*; do pid=${p#/proc/}; [ "$pid" = "$$" ] && continue
    c=$(readlink "$p/cwd" 2>/dev/null) || continue
    case "$c" in "$D"|"$D"/*) kill -9 "$pid" 2>/dev/null && n=$((n+1));; esac
  done
else
  for f in "$D"/.arkit-pids/*.pid; do [ -f "$f" ] || continue; pid=$(cat "$f")
    pkill -9 -P "$pid" 2>/dev/null; kill -9 "$pid" 2>/dev/null && n=$((n+1))
  done
fi
rm -f "$D"/.arkit-pids/*.pid; echo "$n processes ended"
"""
_REMOTE_LOAD = ("echo L $(cat /proc/loadavg 2>/dev/null || uptime | sed 's/.*load average[s]*: *//; s/,/ /g'); "
                "echo N $(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN); "
                "echo M $(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{if (t && a) print 100*(1-a/t)}' /proc/meminfo 2>/dev/null)")


class SshHost:
    """A POSIX host reached over ssh. Its job directory is <dir>/<job>; files go there and back as tar streams."""
    remote = True

    def __init__(self, name: str, cfg: dict, root: Path, job: str, transport, mem_limit: float = 80, push: Sequence[str] = ()):
        self.name, self.root, self.job, self.transport, self.mem_limit = name, root, job, transport, mem_limit
        self.dest = str(cfg.get("ssh") or name)
        base = str(cfg.get("dir") or "arkit-jobs").rstrip("/")
        self.path = str(cfg.get("path") or "")
        self.shell = str(cfg.get("shell") or "sh")
        for what, v in (("dir", base), ("path", self.path or "x"), ("shell", self.shell)):
            if not _REMOTE_PATH.match(v) or ".." in v.split("/"):
                raise ValueError(f"[compute.hosts.{name}] {what} 含不允许的字符 (letters, digits, / . _ - ~ $ only): {v!r}")
        if not _NAME.match(name) or not _NAME.match(job):
            raise ValueError(f"host or job name not usable: {name!r} {job!r}")
        self.d = f"{base}/{job}"
        self.slots = max(1, int(cfg.get("slots") or 1))
        self.procs = int(cfg.get("procs") or 0)                # 0 = the host's threads shared among its slots
        self.nice = int(cfg.get("nice") or 0)
        self.headroom = float(cfg.get("headroom") or 1.0)
        self.force = not cfg.get("polite", False)             # polite hosts are used only while they have room
        self.gate = threading.Lock()
        self.owed_file = root / STATE_DIR / job / f"owed.{name}.json"
        if push:
            self.owe(list(push))

    def _call(self, cmd: str, timeout: float = 60) -> tuple[int, str]:
        try:
            p = self.transport.popen(self.dest, cmd)
        except OSError as e:
            return 255, str(e)
        try:
            out = p.communicate(timeout=timeout)[0]
        except subprocess.TimeoutExpired:
            kill_tree(p.pid)
            p.wait()
            return 255, "no answer in time"
        return p.returncode, (out or b"").decode("utf-8", "replace")

    def load(self):
        """Busy threads, all threads, percent of memory in use; None when the host does not answer."""
        rc, out = self._call(_REMOTE_LOAD, 40)
        v = {l[:1]: l[2:].split() for l in out.splitlines() if l[:2] in ("L ", "N ", "M ")}
        try:
            if rc:
                return None
            return int(float(v["L"][0])), int(v["N"][0]), float(v["M"][0]) if v.get("M") else None
        except (KeyError, IndexError, ValueError):
            return None

    def room(self):
        """True, False, or None when the host does not answer (it then gets no work)."""
        x = self.load()
        if x is None:
            return None
        busy, threads, mem = x
        self.procs_now = self.procs or max(1, threads // self.slots)
        return (mem is None or mem < self.mem_limit) and busy + self.procs_now <= threads * self.headroom

    # a host that missed a copy gets no work until it has the files: an old copy would give wrong results
    def owed(self) -> list:
        return _jload(self.owed_file, [])

    def owe(self, items: list) -> None:
        _jsave(self.owed_file, items) if items else self.owed_file.unlink(missing_ok=True)

    def deliver(self):
        """Push what is owed. None when the host has everything, else the reason."""
        items = self.owed()
        if not items:
            return None
        missing = [a for a in items if not (self.root / a).exists()]
        if missing:
            return f"not found here: {missing}"
        try:
            p = self.transport.popen(self.dest, f"mkdir -p {self.d} && tar -xf - -C {self.d}", stdin=subprocess.PIPE)
        except OSError as e:
            return str(e)
        skip = lambda t: None if {"__pycache__", STATE_DIR} & set(t.name.split("/")) else t
        try:
            with tarfile.open(fileobj=p.stdin, mode="w|") as t:
                for a in items:
                    t.add(self.root / a, arcname=Path(a).as_posix(), filter=skip)
            p.stdin.close()
        except OSError:
            pass                              # the far end went away; its exit code says so
        out = p.stdout.read().decode("utf-8", "replace")
        if p.wait():
            return f"push failed (exit {p.returncode}): {out.strip()[-200:]}"
        self.owe([])
        return None

    def start(self, i: int, n: int, cmd: str) -> subprocess.Popen:
        procs = getattr(self, "procs_now", None) or self.procs or 1
        env = " ".join(f"{k}={v}" for k, v in dict(ONE, SHARD=i, SHARDS=n, PROCS=procs).items())
        path = f'export PATH="{self.path}:$PATH" && ' if self.path else ""
        nice = f"nice -n {self.nice} " if self.nice else ""
        return self.transport.popen(self.dest, f"mkdir -p {self.d}/.arkit-pids && cd {self.d} && echo $$ > .arkit-pids/{i}.pid && "
                                               f"{path}export {env} && exec {nice}{self.shell} -c {shlex.quote(cmd)}")

    def pull(self, patterns: Sequence[str]) -> bool:
        if not patterns:
            return True
        try:        # the patterns are checked to hold no shell syntax, so the far shell may expand their wildcards
            p = self.transport.popen(self.dest, f"cd {self.d} && tar -cf - -- {' '.join(patterns)}", stderr=subprocess.DEVNULL)
            with tarfile.open(fileobj=p.stdout, mode="r|") as t:
                try:
                    t.extractall(self.root, filter="data")
                except TypeError:             # Python 3.11 before the extraction filters
                    t.extractall(self.root)
            p.stdout.read()
            return p.wait() == 0
        except (OSError, tarfile.TarError):
            return False

    def stop(self):
        rc, out = self._call(_REMOTE_STOP % self.d, 60)
        return (out.strip().splitlines() or ["?"])[-1] if rc == 0 else None

    def clean(self):
        """None when the job directory is gone there, else the reason."""
        rc, out = self._call(f"rm -rf {self.d}", 120)
        return None if rc == 0 else f"exit {rc}: {out.strip()[-200:]}"


def _hosts(cfg: dict, root: Path, job: str, n_todo: int, transport=None, workers: int | None = None, push=()) -> list:
    if cfg["backend"] == "local":
        w = workers or local_workers(cfg)
        slots = max(1, min(n_todo or 1, w))
        return [LocalHost(root, slots, max(1, min(w // slots, WIN_POOL_MAX if WIN else w)))]
    return [SshHost(name, h, root, job, transport or SshTransport(), cfg["mem_limit_pct"], push) for name, h in cfg["hosts"].items()]


# ------------------------------------------------------------------------------------------------ the spread

def _fill(s: str, i: int, n: int) -> str:
    return s.replace("{shard}", str(i)).replace("{nshards}", str(n))


def _check_rel(paths: Sequence[str], what: str, pattern: bool) -> None:
    for a in paths:
        probe = _fill(a, 0, 1)
        if Path(probe).is_absolute() or probe.startswith("/") or ".." in Path(probe).parts or (pattern and not _PATTERN.match(probe)):
            raise ValueError(f"{what} 必须是工作目录内的相对路径，只含字母数字和 . _ - / * ? [ ] "
                             f"(relative path inside the working directory, no shell syntax): {a!r}")


def _matches(root: Path, pattern: str) -> list[str]:
    return sorted(Path(x).as_posix() for x in glob.glob(pattern, root_dir=root, recursive=True))


def _stamps(root: Path, patterns: Sequence[str]) -> dict:
    """What each result file looks like right now, to tell afterwards which ones a run wrote."""
    seen = {}
    for x in patterns:
        for m in _matches(root, x):
            try:
                st = (root / m).stat()
                seen[m] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
    return seen


class _Spread:
    def __init__(self, hosts, root, sdir, st, cmd, n, results, todo, tries, timeout_s, out):
        self.hosts, self.root, self.sdir, self.st, self.cmd, self.n = hosts, root, sdir, st, cmd, n
        self.results, self.tries, self.timeout_s, self.out = results, tries, timeout_s, out
        self.todo = collections.deque((i, None) for i in todo)
        self.cv = threading.Condition()
        self.halt = threading.Event()
        self.active, self.procs, self.bad, self.done = 0, {}, [], []
        self.fails, self.lost, self.runs = collections.Counter(), collections.Counter(), collections.Counter()
        self.before = {}
        self.stopped = self.gave_up = False
        self.progress = time.monotonic()
        self.multi = len(hosts) > 1

    def save(self):
        with self.cv:
            self.st["procs"] = {str(i): {"pid": p.pid, "token": tok, "host": h} for i, (p, tok, h) in self.procs.items()}
            _jsave(self.sdir / "state.json", self.st)

    def request_stop(self):
        with self.cv:
            self.stopped = True
            self.halt.set()
            running = [p for p, _, _ in self.procs.values()]
            self.cv.notify_all()
        for p in running:
            kill_tree(p.pid)

    def _watch(self):
        while not self.halt.is_set():
            if (self.sdir / "stop").exists():
                self.out("far: stop requested")
                self.request_stop()
                return
            time.sleep(TIMING["stop_poll"])

    def _take(self, h, idle):
        """A waiting part for this host; a part that failed here goes elsewhere when there is an elsewhere."""
        with self.cv:
            for item in self.todo:
                if not (item[1] == h.name and self.multi and idle < TIMING["other_host_after"]):
                    self.todo.remove(item)
                    self.active += 1
                    self.progress = time.monotonic()
                    return item
        return None

    def _slot(self, h, k):
        idle0 = noted = time.monotonic()
        while not self.halt.is_set():
            with self.cv:
                if not self.todo and not self.active:
                    return
                waiting = bool(self.todo)
            item = p = None
            ok = True
            if waiting:
                with h.gate:                  # one look at a time, so two slots do not see the same room
                    ok = h.room()
                    if ok is not None:
                        why = h.deliver()
                        if why:
                            ok = None         # never send work to a host that lacks the files
                            if getattr(h, "told", None) != why:
                                h.told = why
                                self.out(f"far: push to {h.name} failed, it gets no work: {why}")
                    idle = time.monotonic() - idle0
                    if ok or (ok is False and k == 0 and h.force and idle >= TIMING["force_after"]):
                        item = self._take(h, idle)
                    if item and not self.halt.is_set():
                        i = item[0]
                        self.runs[i] += 1
                        self.before[i] = _stamps(self.root, [_fill(x, i, self.n) for x in self.results])
                        try:
                            p = h.start(i, self.n, _fill(self.cmd, i, self.n))
                            with self.cv:
                                self.procs[i] = (p, proc_token(p.pid), h.name)
                            self.save()
                        except OSError as e:
                            self.out(f"far: part {i} could not start on {h.name}: {e}")
                        if p and k == 0 and h.slots > 1 and h.remote and self.todo:
                            self.halt.wait(TIMING["settle"])
            if item is None:
                now = time.monotonic()
                with self.cv:
                    if waiting and now - noted >= TIMING["wait_note"]:
                        noted = now
                        self.out(f"far: {len(self.todo)} parts wait; {h.name} " + ("does not answer" if ok is None else "is full"))
                    if waiting and not self.active and now - self.progress >= TIMING["give_up"]:
                        self.gave_up = True
                        self.halt.set()
                        self.cv.notify_all()
                        return
                    self.cv.wait(TIMING["busy_poll"] if waiting else TIMING["poll"])
                continue
            self._follow(h, item, p)
            idle0 = noted = time.monotonic()

    def _follow(self, h, item, p):
        i, failed_on = item
        t0, attempt, rc, timed = time.monotonic(), self.runs[i], 127, []
        log = self.sdir / "logs" / f"shard_{i}.try{attempt}.log"
        if p:
            timer = None
            if self.timeout_s:
                timer = threading.Timer(self.timeout_s, lambda: (timed.append(1), kill_tree(p.pid)))
                timer.daemon = True
                timer.start()
            with open(log, "w", encoding="utf-8", errors="replace") as f:
                f.write(f"# part {i} of {self.n} on {h.name}, try {attempt}: {_fill(self.cmd, i, self.n)}\n")
                for raw in p.stdout:
                    l = raw.decode("utf-8", "replace").rstrip()
                    f.write(l + "\n")
                    f.flush()
                    if l and not l.startswith(END):     # only the spread's own last line may match a waiting grep
                        self.out(f"[{h.name}:{i}] {l}")
                rc = p.wait()
                f.write(f"# exit code {rc}" + (", ended at the time limit" if timed else "") + "\n")
            if timer:
                timer.cancel()
        patterns = [_fill(x, i, self.n) for x in self.results]
        good = stale = False
        if rc == 0 and not self.stopped:
            try:
                if h.pull(patterns):
                    # A file left by an earlier run proves nothing about this one: each pattern needs a file that this
                    # run created or changed. Nothing is deleted beforehand, a pattern may also match files of others.
                    now, was = _stamps(self.root, patterns), self.before.get(i, {})
                    new = [any(m in now and now[m] != was.get(m) for m in _matches(self.root, x)) for x in patterns]
                    good = all(new)
                    stale = not good and all(_matches(self.root, x) for x in patterns)
            except Exception as e:
                self.out(f"far: part {i}: results could not be fetched from {h.name}: {e}")
        secs = time.monotonic() - t0
        lost = False
        with self.cv:
            self.procs.pop(i, None)
            rec = {"status": "done" if good else "failed", "host": h.name, "tries": attempt, "seconds": round(secs, 1), "rc": rc}
            note = ""
            if good:
                self.done.append(i)
            elif self.stopped:
                rec["status"], note = "stopped", " (stopped)"
            else:
                why = "time limit" if timed else "could not start" if p is None else f"exit {rc}" if rc else \
                    "result file not written by this run, an older one is in place" if stale else "result file missing"
                note = f" ({why}, log {log.relative_to(self.root).as_posix()})"
                if rc == 255 and h.remote and self.lost[i] < 3:      # the host went away: not the part's fault
                    self.lost[i] += 1
                    lost = True
                    self.todo.append((i, failed_on))
                    rec["status"], note = "waiting", note + "; host unreachable, sent out again"
                else:
                    self.fails[i] += 1
                    if self.fails[i] >= self.tries:
                        self.bad.append(i)
                    else:
                        self.todo.append((i, h.name))
                        rec["status"], note = "waiting", note + f"; try {self.fails[i] + 1} of {self.tries} follows"
            self.st["shards"][str(i)] = rec
            self.active -= 1
            self.progress = time.monotonic()
            self.cv.notify_all()
        self.out(f"far: part {i} on {h.name} {'done' if good else 'FAILED'} after {secs:.0f} s{note}")
        self.save()
        if lost:
            self.halt.wait(TIMING["lost_sleep"])

    def run(self):
        threads = [threading.Thread(target=self._slot, args=(h, k), daemon=True)
                   for k, h in sorted(((k, h) for h in self.hosts for k in range(h.slots)), key=lambda x: x[0])]
        threading.Thread(target=self._watch, daemon=True).start()
        for t in threads:
            t.start()
        try:
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(0.2)
        except KeyboardInterrupt:
            self.out("far: interrupted")
            self.request_stop()
            for t in threads:
                t.join(30)
        self.halt.set()
        if self.stopped:
            for h in self.hosts:              # ending the ssh client does not end what it started over there
                try:
                    h.stop()
                except Exception:
                    pass


def spread(cmd: str, nshards: int | None = None, cwd: Path | str = ".", results: Sequence[str] | str = (), *, project=None,
           name: str | None = None, push: Sequence[str] = (), tries: int | None = None, timeout_s: float = 0,
           fresh: bool = False, workers: int | None = None, transport=None, out: Callable[[str], None] = say) -> dict:
    """Run `cmd` once per shard on the configured backend and gather the result files into `cwd`.

    Returns {"ok", "job", "nshards", "done", "failed", "skipped", "stopped", "results", "log_dir", "seconds"}.
    Called again with the same command it only runs the parts that are not done (or whose result files are gone)."""
    root = Path(cwd).resolve()
    if not root.is_dir():
        raise ValueError(f"工作目录不存在 (no such directory): {root}")
    results = [results] if isinstance(results, str) else list(results)
    push = list(push)
    _check_rel(results, "结果文件模式 (result pattern)", True)
    _check_rel(push, "--push", False)
    missing = [a for a in push if not (root / a).exists()]
    if missing:
        raise ValueError(f"not found here: {missing}")
    cfg = compute_config(project, root)
    n = int(nshards or 0)
    if n <= 0:                                # as many parts as can run at once
        n = local_workers(cfg) if cfg["backend"] == "local" else sum(max(1, int(h.get("slots") or 1)) for h in cfg["hosts"].values())
    job = jobname(name) if name else default_job(root, cmd, n)
    if not job:
        raise ValueError("give a job name of letters and digits")
    sdir = root / STATE_DIR / job
    old = _jload(sdir / "state.json", {})
    d = old.get("dispatcher") or {}
    if d.get("pid") and d.get("pid") != os.getpid() and d.get("token") and proc_token(d["pid"]) == d["token"]:
        raise JobBusy(f"作业 {job} 还在本目录运行；等 `far: end`，或 `arkit jobs stop`，或用 --name 另起一个 (job still running here)")
    same = not fresh and old.get("cmd") == cmd and old.get("nshards") == n and old.get("results") == results
    kept = {k: v for k, v in (old.get("shards") or {}).items() if same and v.get("status") == "done"
            and all(_matches(root, _fill(x, int(k), n)) for x in results)}
    skipped = sorted(int(k) for k in kept)
    todo = [i for i in range(n) if i not in skipped]
    (sdir / "logs").mkdir(parents=True, exist_ok=True)
    (sdir / "stop").unlink(missing_ok=True)
    hosts = _hosts(cfg, root, job, len(todo), transport, workers, push)
    st = {"job": job, "cmd": cmd, "nshards": n, "results": results, "backend": cfg["backend"], "hosts": [h.name for h in hosts],
          "status": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S"), "shards": kept, "procs": {},
          "dispatcher": {"pid": os.getpid(), "token": proc_token(os.getpid())}}
    t0 = time.monotonic()
    run = _Spread(hosts, root, sdir, st, cmd, n, results, todo, int(tries or cfg["tries"]), timeout_s, out)
    run.save()
    where = f"{hosts[0].slots} at once, PROCS={hosts[0].procs}" if cfg["backend"] == "local" else "hosts " + " ".join(h.name for h in hosts)
    out(f"far: job {job}: {n} parts, {where}; logs {(sdir / 'logs').relative_to(root).as_posix()}")
    for i in skipped:
        out(f"far: part {i} already done, skipped")
    try:
        if todo:
            run.run()
    finally:
        left = sorted(i for i, _ in run.todo)
        failed = sorted(set(run.bad) | set(left))
        for i in left:
            st["shards"].setdefault(str(i), {})["status"] = "stopped" if run.stopped else "failed"
        st.update(status="stopped" if run.stopped else "failed" if failed else "done", ended=time.strftime("%Y-%m-%d %H:%M:%S"),
                  dispatcher=None)
        run.save()
    ok_n = len(skipped) + len(run.done)
    tail = (f", failed: {failed}" if failed and not run.stopped else "") + (", stopped" if run.stopped else "") \
        + (", no host took the rest" if run.gave_up else "")
    out(f"{END}, {ok_n} of {n} parts done{tail}")
    found = sorted({m for i in range(n) for x in results for m in _matches(root, _fill(x, i, n))})
    return {"ok": ok_n == n, "job": job, "nshards": n, "done": sorted(run.done), "failed": failed, "skipped": skipped,
            "stopped": run.stopped, "results": found, "log_dir": str(sdir / "logs"), "seconds": round(time.monotonic() - t0, 1)}


# ------------------------------------------------------------------------------------------------ load / stop / clean

def load(cwd: Path | str = ".", *, project=None, transport=None) -> list[dict]:
    """One row per place work can go: {"host", "answers", "busy", "cores", "mem_pct", "free", "slots", "procs"}."""
    root = Path(cwd).resolve()
    cfg = compute_config(project, root)
    if cfg["backend"] == "local":
        x = local_load()
        w = local_workers(cfg, x)
        return [{"host": "local", "answers": True, "busy": x[0], "cores": x[1], "mem_pct": x[2], "free": x[1] - (x[0] or 0), "slots": w, "procs": 1}]
    hosts = _hosts(cfg, root, "load", 1, transport)
    rows: dict = {}

    def f(h):
        x = h.load()
        rows[h.name] = {"host": h.name, "answers": x is not None, "busy": x and x[0], "cores": x and x[1], "mem_pct": x and x[2],
                        "free": x and x[1] - x[0], "slots": h.slots, "procs": h.procs or (x and max(1, x[1] // h.slots))}
    T = [threading.Thread(target=f, args=(h,)) for h in hosts]
    [t.start() for t in T]
    [t.join() for t in T]
    return [rows[h.name] for h in hosts]


def _jobs_here(root: Path, name: str | None) -> list[str]:
    if name:
        return [jobname(name)] if (root / STATE_DIR / jobname(name)).is_dir() else []
    return sorted(p.parent.name for p in (root / STATE_DIR).glob("*/state.json"))


def stop(cwd: Path | str = ".", name: str | None = None, *, project=None, transport=None, wait_s: float = 20,
         out: Callable[[str], None] = say) -> dict:
    """End this directory's jobs (all of them, or the one named). The dispatcher goes first: a running spread would
    send a part that was ended out again. Returns {job: number of processes ended here}."""
    root = Path(cwd).resolve()
    ended = {}
    for job in _jobs_here(root, name):
        sdir = root / STATE_DIR / job
        st = _jload(sdir / "state.json", {})
        d = st.get("dispatcher") or {}
        live = lambda r: bool(r.get("pid") and r.get("token") and proc_token(r["pid"]) == r["token"])
        n = 0
        if live(d):
            (sdir / "stop").write_text(time.strftime("%Y-%m-%d %H:%M:%S"), "utf-8")
            t_end = time.monotonic() + wait_s
            running = lambda: live(d) and (_jload(sdir / "state.json", st).get("dispatcher") or {}).get("pid") == d["pid"]
            while running() and time.monotonic() < t_end:     # it ends its own parts, by the handles it holds
                time.sleep(0.2)
            if running() and d["pid"] != os.getpid():         # a spread inside this very process is never killed
                kill_tree(d["pid"], group=False)
                n += 1
            st = _jload(sdir / "state.json", st)
        for r in (st.get("procs") or {}).values():           # whatever a dispatcher that died left behind
            if live(r):
                kill_tree(r["pid"])
                n += 1
        far = []
        if st.get("backend") == "ssh":
            try:
                for h in _hosts(compute_config(project, root), root, job, 1, transport):
                    far.append(f"{h.name}: {h.stop() or 'no answer'}")
            except ValueError as e:
                far.append(str(e))
        if st and st.get("status") == "running":
            st.update(status="stopped", dispatcher=None, procs={})
            _jsave(sdir / "state.json", st)
        (sdir / "stop").unlink(missing_ok=True)
        ended[job] = n
        out(f"far: job {job} stopped" + (f", {n} left-over processes ended here" if n else "") + ("; " + "; ".join(far) if far else ""))
    if not ended:
        out("far: no job of this directory to stop")
    return ended


def clean(cwd: Path | str = ".", name: str | None = None, *, project=None, transport=None, out: Callable[[str], None] = say) -> bool:
    """Delete the jobs' bookkeeping and logs here and their directories on the hosts; result files stay.
    True when everything is gone."""
    root = Path(cwd).resolve()
    good = True
    for job in _jobs_here(root, name):
        sdir = root / STATE_DIR / job
        st = _jload(sdir / "state.json", {})
        d = st.get("dispatcher") or {}
        if d.get("pid") and d.get("token") and proc_token(d["pid"]) == d["token"]:
            out(f"far: job {job} is still running; stop it first")
            good = False
            continue
        bad = []
        if st.get("backend") == "ssh":
            try:
                for h in _hosts(compute_config(project, root), root, job, 1, transport):
                    why = h.clean()
                    if why:
                        bad.append(f"{h.name} ({why})")
            except ValueError as e:
                bad.append(str(e))
        if bad:                                # keep the record, so the clean can be repeated
            out(f"far: job {job} not cleaned on: {', '.join(bad)}")
            good = False
            continue
        shutil.rmtree(sdir, ignore_errors=True)
        out(f"far: job {job} cleaned")
    try:
        (root / STATE_DIR).rmdir()            # only when empty
    except OSError:
        pass
    return good


# ------------------------------------------------------------------------------------------------ the rule paragraph

def arkit_command() -> str:
    """How a shell starts this kit: the interpreter running it now, by its full path. An install does not put `arkit`
    on PATH, so the bare name would not be found by the agent that reads the rule. Forward slashes, because a
    backslash path does not survive an unquoted POSIX shell on Windows."""
    exe = Path(sys.executable).as_posix()
    if re.fullmatch(r"[\w@%+=:,./-]+", exe):
        return f"{exe} -m arkit"
    if os.name == "nt":
        return f'"{exe}" -m arkit'
    return f"{shlex.quote(exe)} -m arkit"


def rule_text(project=None, *, cwd: Path | str | None = None, arkit: str | None = None) -> str:
    """The parallel-compute paragraph for prompts that start computations, worded for the configured backend.
    `arkit` is the command the reader of the prompt types; default: `arkit_command()`."""
    arkit = arkit or arkit_command()
    cfg = compute_config(project, Path(cwd) if cwd else None)
    if cfg["backend"] == "ssh":
        names = ", ".join(cfg["hosts"])
        backend = (f"over the {len(cfg['hosts'])} compute host(s) configured for this project ({names}), which are filled according to "
                   f"their load (`{arkit} jobs load` shows it), all of them at once.")
        push = ", naming the code and data the hosts need with `--push <path>`"
    else:
        w = int(cfg.get("workers") or 0)
        backend = (f"over the cores of this machine, {'at most ' + str(w) + ' worker processes' if w else 'all free cores but two'} "
                   f"at once (`{arkit} jobs load` shows what is free).")
        push = ""
    text = (Path(__file__).with_name("rule.md")).read_text("utf-8").strip()
    for k, v in {"BACKEND": backend, "ARKIT": arkit, "PUSH": push}.items():
        text = text.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", text)
    if left:
        raise ValueError(f"rule.md has slots nobody filled: {left}")
    return text


def has_rule(text: str, project=None, *, cwd: Path | str | None = None, arkit: str | None = None) -> bool:
    """True when a prompt carries the current paragraph (not an older wording of it)."""
    return rule_text(project, cwd=cwd, arkit=arkit) in text
