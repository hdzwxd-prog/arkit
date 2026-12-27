"""Build dist/arkit-<version>.zip from the kit's own files.

    python tools/make_zip.py [--out DIR] [--list]

What goes in: everything under the kit directory that belongs to the kit. When the kit sits in a git work tree
and git is available, that is the tracked files plus untracked files git does not ignore; otherwise every file
that is not excluded below. Never in: virtual environments, caches, build output, test output, PDFs, local env
files. Standard library only.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
             ".arkit", ".arkit-jobs", "node_modules", ".idea", ".vscode", "htmlcov", ".tox"}
# packaging leftovers, skipped only at the top: deeper down these are real names (the capability `build`)
SKIP_TOP = {"dist", "build", "venv", "env"}
SKIP_GLOBS = ("*.pyc", "*.pyo", "*.egg-info", "*.pdf", "*.env", ".env", "*.log", "*.tmp", "*.bak", ".DS_Store",
              "Thumbs.db", ".coverage")
# files that must be in a usable kit; a zip without them is a broken hand-over
REQUIRED = ("README.md", "LICENSE.md", "INSTALL.md", "AGENTS.md", "pyproject.toml", "src/arkit/__init__.py", "src/arkit/cli.py",
            "src/arkit/project/guide.md", "docs/SPEC.md")
# every capability must be in the hand-over: an ignore rule once dropped `caps/build` without any error
REQUIRED += tuple(f"src/arkit/caps/{d.name}/cap.py" for d in sorted((KIT / "src/arkit/caps").iterdir())
                  if (d / "card.json").is_file())
# a hand-over must not carry the builder's machine: absolute home paths in text files are reported
LEAK = re.compile(rb"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"']+|/home/[a-z_][a-z0-9_-]*/|/Users/[A-Za-z][^/\s\"']*/")
TEXT_EXT = {".py", ".md", ".json", ".toml", ".txt", ".tex", ".tmpl", ".cfg", ".ini", ".yml", ".yaml", ".sty", ".cls",
            ".bst", ".bib", ".csv", ".jsonl", ".sh", ".ps1"}


def version() -> str:
    text = (KIT / "src" / "arkit" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not m:
        raise SystemExit("cannot read __version__ from src/arkit/__init__.py")
    return m.group(1)


def skipped(rel: Path) -> bool:
    if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts[:-1]):
        return True
    if len(rel.parts) > 1 and rel.parts[0] in SKIP_TOP:
        return True
    return any(fnmatch.fnmatch(rel.name, g) for g in SKIP_GLOBS)


def git_files() -> list[Path] | None:
    """Tracked + untracked-but-not-ignored files of the kit directory, or None when git cannot tell."""
    try:
        r = subprocess.run(["git", "-C", str(KIT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    names = [n for n in r.stdout.decode("utf-8", errors="replace").split("\0") if n]
    return [Path(n) for n in names if (KIT / n).is_file()]


def kit_files(use_git: bool = True) -> list[Path]:
    files = git_files() if use_git else None
    if files is None:
        files = [p.relative_to(KIT) for p in KIT.rglob("*") if p.is_file()]
    return sorted({f for f in files if not skipped(f)}, key=lambda p: p.as_posix())


def leaks(files: list[Path]) -> list[str]:
    out = []
    for rel in files:
        if rel.suffix.lower() not in TEXT_EXT or rel.as_posix() == "tools/make_zip.py":
            continue
        m = LEAK.search((KIT / rel).read_bytes())
        if m:
            out.append(f"{rel.as_posix()}: {m.group(0).decode('utf-8', errors='replace')}")
    return out


def build(out_dir: Path, use_git: bool = True) -> Path:
    files = kit_files(use_git)
    have = {f.as_posix() for f in files}
    missing = [r for r in REQUIRED if r not in have]
    if missing:
        raise SystemExit("not building: required files are missing: " + ", ".join(missing))
    ver = version()
    top = f"arkit-{ver}"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{top}.zip"
    tmp = target.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            # fixed timestamp and mode: the same files give the same zip
            info = zipfile.ZipInfo(f"{top}/{rel.as_posix()}", date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, (KIT / rel).read_bytes())
    tmp.replace(target)
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(KIT / "dist"), help="output directory (default: dist/)")
    ap.add_argument("--list", action="store_true", help="only list the files that would go in")
    ap.add_argument("--no-git", action="store_true", help="do not ask git; take every file that is not excluded")
    ap.add_argument("--allow-leaks", action="store_true", help="build even when a file holds a home-directory path")
    a = ap.parse_args(argv)
    files = kit_files(not a.no_git)
    if a.list:
        print("\n".join(f.as_posix() for f in files))
        return 0
    found = leaks(files)
    for line in found:
        print(f"machine-specific path: {line}", file=sys.stderr)
    if found and not a.allow_leaks:
        print(f"not building: {len(found)} file(s) carry a home-directory path (use --allow-leaks to override)",
              file=sys.stderr)
        return 1
    target = build(Path(a.out), not a.no_git)
    print(f"{target}  ({len(files)} files, {target.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
