"""Package protection and binding re-scoring for the route race.

The orchestrator never trusts a self-reported number. Three layers, in the order they bind:
1. the package is taken from the trusted source (problems/<pid>), compared with the fingerprint taken at race start,
   and unpacked fresh into a temporary directory the route does not work in;
2. the evaluator runs there with "python -I -B", an argv list (no shell), a minimal environment and a time limit;
3. a score counts only when the evaluator itself reports hash_ok == true and isolation == "I", and its
   primary.value is a finite number (arkit.artifacts.race.accepted, the same rule the package check uses).
The copy of the package that routes read (runs/<pid>/_pkg) is checked before every re-scoring and repaired from the
source; edits there can never reach a binding score, they are only detected and logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from arkit.artifacts.race import accepted, tree_digest  # noqa: F401  (tree_digest is part of this module's interface)

SKIP = re.compile(r"(__pycache__|\.pyc$|/fig/|/runs?/|\.log$)")
CACHE = re.compile(r"(^|/)__pycache__/|\.py[co]$")
# Not fingerprinted byte by byte. contract.json and routes.json are locked by content instead (everything but the
# budget, and every route entry: arkit.artifacts.race.lock_drift); design.md and lit/ are reading material whose
# changes are logged, not refused.
FREE = ("contract.json", "routes.json", "design.md")
MAX_FILE = 50 << 20
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
THREAD_VARS = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
               "RAYON_NUM_THREADS", "NUMBA_NUM_THREADS")
BOUND_KEYS = ("bound_gain", "n_refuted", "mean_tightness", "complete", "reproducible", "ok", "n_instances")


def sha256(p: Path, normalize: bool = False) -> str:
    b = Path(p).read_bytes()
    if normalize:   # packages hash text with CRLF folded to LF so Windows and POSIX checkouts agree
        b = b.replace(b"\r\n", b"\n")
    return hashlib.sha256(b).hexdigest()


def jload(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def protected(arc: str) -> bool:
    return not (arc in FREE or arc.startswith("lit/"))


def trusted_files(root: Path, pkg: Path, contract: dict, domain: Path | None = None) -> dict[str, Path]:
    """arcname -> source file of the trusted package: the problem directory, the project directories the contract
    lists in pkg_include, and the domain pack's proof_levels.md when it exists."""
    out: dict[str, Path] = {}
    root = Path(root).resolve()
    srcs = [(Path(pkg), "")]
    for p in contract.get("pkg_include") or []:
        src = (root / p).resolve()
        if not src.is_relative_to(root):
            raise ValueError(f"pkg_include leaves the project: {p}")
        srcs.append((src, Path(p).as_posix().strip("/")))
    for src, arc in srcs:
        for f in sorted(src.rglob("*")):
            rel = f.relative_to(src).as_posix()
            top = rel.split("/")[0]
            if f.is_symlink() or not f.is_file() or SKIP.search("/" + rel) or top == "routes" or (not arc and top == "work"):
                continue
            out[f"{arc}/{rel}" if arc else rel] = f
    pl = Path(domain) / "proof_levels.md" if domain else None
    if pl and pl.is_file() and "proof_levels.md" not in out:
        out["proof_levels.md"] = pl
    return out


def fingerprint(files: dict[str, Path]) -> dict[str, str]:
    return {arc: sha256(f) for arc, f in files.items()}


def source_drift(files: dict[str, Path], fp: dict[str, str]) -> list[str]:
    """protected files of the trusted source that differ from the fingerprint taken at race start"""
    bad = [a for a in fp if protected(a) and (a not in files or sha256(files[a]) != fp[a])]
    bad += [a for a in files if protected(a) and a not in fp]
    return sorted(bad)


def check_hashes(pkg: Path) -> list[str]:
    """verify eval/HASHES.json ({relative path: sha256}); a path may be relative to the package or to eval/"""
    pkg = Path(pkg)
    h = jload(pkg / "eval" / "HASHES.json")
    if not isinstance(h, dict):
        return ["eval/HASHES.json missing or not a JSON object"]
    h = h.get("files", h) if isinstance(h.get("files", None), dict) else h
    bad = []
    for rel, want in h.items():
        if not isinstance(want, str):
            continue
        f = next((x for x in (pkg / rel, pkg / "eval" / rel) if x.is_file()), None)
        if f is None:
            bad.append(f"{rel}: missing")
        elif want.lower() not in (sha256(f), sha256(f, True)):
            bad.append(f"{rel}: sha256 differs")
    return bad


def _unlock(p: Path) -> None:
    try:
        os.chmod(p, stat.S_IWRITE | stat.S_IREAD | (stat.S_IEXEC if p.is_dir() else 0))
    except OSError:
        pass


def rmtree(p: Path) -> None:
    def onexc(fn, path, _exc):   # read-only copies and Windows attributes
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            os.chmod(os.path.dirname(path), stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
            fn(path)
        except OSError:
            pass
    shutil.rmtree(p, onexc=onexc) if sys.version_info >= (3, 12) else shutil.rmtree(p, onerror=onexc)


def sync_copy(files: dict[str, Path], dst: Path, last: dict[str, str] | None) -> tuple[list[str], list[str], dict[str, str]]:
    """Make dst identical to the trusted files, file by file (routes may be reading it), and leave it read-only.
    `last` is what the previous sync wrote; None means the first unpack. Returns (tampered, cleaned, written):
    tampered = files of the copy that no longer were what we wrote, or foreign files; cleaned = byte-code caches removed."""
    dst = Path(dst)
    first = last is None or not dst.is_dir()
    tampered, cleaned, now = [], [], {}
    have = {f.relative_to(dst).as_posix(): f for f in dst.rglob("*") if f.is_file() or f.is_symlink()} if dst.is_dir() else {}
    for d in [dst] + ([x for x in dst.rglob("*") if x.is_dir()] if dst.is_dir() else []):
        _unlock(d)
    for arc, f in have.items():
        if arc not in files:
            (cleaned if CACHE.search(arc) else tampered).append(arc)
            _unlock(f)
            f.unlink(missing_ok=True)
    for arc, src in files.items():
        want = sha256(src)
        now[arc] = want
        cur = have.get(arc)
        got = sha256(cur) if cur is not None and not cur.is_symlink() else None
        if got == want:
            continue
        if not first and got != (last or {}).get(arc):
            tampered.append(arc)
        out = dst / arc
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists() or out.is_symlink():
            _unlock(out)
            out.unlink()
        shutil.copyfile(src, out)
    for d in sorted((x for x in dst.rglob("*") if x.is_dir()), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    for f in dst.rglob("*"):
        try:
            os.chmod(f, 0o555 if f.is_dir() else 0o444)
        except OSError:
            pass
    return sorted(tampered), sorted(cleaned), now


def clean_env(home: Path) -> dict[str, str]:
    """minimal environment of the evaluator: nothing of the caller's shell, one thread per library"""
    env = {k: "1" for k in THREAD_VARS}
    env.update(MPLBACKEND="Agg", HOME=str(home), NUMBA_CACHE_DIR=str(Path(home) / "numba_cache"))
    if os.name == "nt":
        for k in ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        sysroot = os.environ.get("SYSTEMROOT", "")
        env["PATH"] = os.pathsep.join(x for x in (os.path.join(sysroot, "System32"), sysroot) if sysroot)
        for k in ("TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
            env[k] = str(home)
    else:
        env.update(PATH="/usr/bin:/bin", TMPDIR=str(home), LANG="C.UTF-8")
    return env


def run_argv(argv: list[str], cwd: Path, env: dict, timeout_s: float) -> tuple[int | None, str]:
    """argv list, no shell; on a timeout the whole process tree is killed and rc is None"""
    kw = {"creationflags": NOWIN | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, **kw)
    try:
        out, _ = p.communicate(timeout=timeout_s)
        return p.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=NOWIN)
        else:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
        p.kill()
        out, _ = p.communicate()
        return None, out.decode("utf-8", "replace")


def _copy_tree(src: Path, dst: Path) -> int:
    """recursive copy of regular files only (no links, no caches, no file of 50 MB or more); returns the count"""
    n = 0
    for root, dirs, fs in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git") and not os.path.islink(os.path.join(root, d))]
        for f in fs:
            p = Path(root) / f
            try:
                if p.is_symlink() or not p.is_file() or p.stat().st_size >= MAX_FILE:
                    continue
                out = dst / p.relative_to(src)
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, out)
                n += 1
            except OSError:   # a neighbouring route may be rewriting its files right now
                continue
    return n


def grab(routes_dir: Path, rid: str, dst: Path, others: bool) -> None:
    """what the evaluator may see of the routes: this route's best/ top-level files (bound scripts read files kept
    beside bound/), its best/solution and best/bound recursively (helpers live in sub-directories), and, for the
    bound check, every other route's best/solution"""
    best = Path(routes_dir) / rid / "best"
    if best.is_dir():
        for f in best.iterdir():
            try:
                if f.is_file() and not f.is_symlink() and f.stat().st_size < MAX_FILE:
                    (dst / rid).mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dst / rid / f.name)
            except OSError:
                continue
        for sub in ("solution", "bound"):
            if (best / sub).is_dir() and not (best / sub).is_symlink():
                _copy_tree(best / sub, dst / rid / sub)
    if others:
        for r in Path(routes_dir).iterdir():
            s = r / "best" / "solution"
            if r.name != rid and s.is_dir() and not s.is_symlink():
                _copy_tree(s, dst / r.name / "solution")


def valid_tier(contract: dict, tier) -> tuple[int | None, str | None]:
    tiers = {int(t["tier"]) for t in contract.get("tiers") or [] if str(t.get("tier", "")).lstrip("-").isdigit()}
    try:
        k = int(str(tier).strip())
    except ValueError:
        return None, f"bad tier {tier!r}"
    if tiers and k not in tiers:
        return None, f"tier {k} not in contract"
    return k, None


def rescore(py: str, files: dict[str, Path], tier: int, *, name: str, fill, timeout_s: float = 1800,
            bound_timeout_s: float = 3600, keep: Path | None = None) -> dict:
    """Binding re-score in a fresh temporary directory. `fill(dst)` puts the candidate under dst/<name>/solution
    (and optionally dst/<name>/bound, dst/<other>/solution). Returns {"value", "hash_ok", "isolation",
    "feasible_rate", "tier", "why"?, "score"?: the evaluator's whole output, "bound"?, "digest"}.
    A "why" that starts with "judge failed" is an infrastructure failure, not the candidate's fault.
    `keep`: directory that receives a copy of the scored solution (so a later overwrite cannot orphan the score)."""
    out: dict = {"value": None, "tier": tier}
    try:
        d = Path(tempfile.mkdtemp(prefix="arkit_judge_"))
    except OSError as e:
        return {**out, "why": f"judge failed: no temp dir: {e}"}
    try:
        try:
            for arc, src in files.items():
                t = d / "pkg" / arc
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, t)
            (d / "r").mkdir()
            (d / "home").mkdir()
            fill(d / "r")
        except OSError as e:
            return {**out, "why": f"judge failed: unpack: {e}"}
        env, sol, flags = clean_env(d / "home"), d / "r" / name / "solution", [py, "-I", "-B", "-X", "utf8"]
        if not (d / "pkg" / "eval" / "score.py").is_file():
            return {**out, "why": "judge failed: package has no eval/score.py"}
        if not sol.is_dir():
            out["why"] = "no best/solution"
        else:
            out["digest"] = tree_digest(sol)
            try:
                rc, txt = run_argv(flags + [str(d / "pkg" / "eval" / "score.py"), "--tier", str(tier), "--solution", str(sol),
                                            "--out", str(d / "score.json")], d, env, timeout_s)
            except OSError as e:
                return {**out, "why": f"judge failed: cannot start python: {e}"}
            if rc is None:
                return {**out, "why": f"judge failed: evaluator exceeded {int(timeout_s)} s"}
            s = jload(d / "score.json")
            if isinstance(s, dict) and isinstance(s.get("primary"), dict):
                v, why = accepted(s)
                out.update(value=v, hash_ok=s.get("hash_ok"), isolation=s.get("isolation"),
                           feasible_rate=(s.get("secondary") or {}).get("feasible_rate") if isinstance(s.get("secondary"), dict) else None,
                           score=s)
                if v is None:
                    out["why"] = why
                elif keep is not None:
                    if keep.exists():
                        rmtree(keep)
                    _copy_tree(sol, keep)
            else:
                out["why"] = f"evaluator wrote no score (rc={rc}): " + txt[-500:]
        bd = d / "r" / name / "bound"
        bc = d / "pkg" / "eval" / "bound_check.py"
        if bd.is_dir() and any(bd.iterdir()) and bc.is_file():
            des = [str(x / "solution") for x in sorted((d / "r").iterdir()) if (x / "solution").is_dir()]
            rc, txt = run_argv(flags + [str(bc), "--bound", str(bd), "--tier", str(tier), "--designs", *des,
                                        "--out", str(d / "bc.json")], d, env, bound_timeout_s)
            b = jload(d / "bc.json")
            if isinstance(b, dict):
                out["bound"] = {k: b.get(k) for k in BOUND_KEYS}
                out["bound_full"] = b
            else:
                out["bound"] = {"bound_gain": None, "why": ("time limit" if rc is None else f"rc={rc}") + ": " + txt[-500:]}
        return out
    finally:
        rmtree(d) if d.exists() else None
