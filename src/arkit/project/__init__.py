"""`arkit init <dir>`: lay out a project (SPEC section 3) without ever overwriting what the user wrote."""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from .. import __version__

HERE = Path(__file__).resolve().parent
GUIDE_FILES = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")
GUIDE_MARK = "<!-- arkit-guide "
AGENT_ORDER = ("claude", "codex", "agy")
DIRS = ("notes", "plans", "cards", "library/pdf", "problems", "runs", "papers", "repro",
        "domain/exemplars", "domain/corpus", "domain/profiles", "domain/templates", "domain/kb", "domain/lib",
        ".arkit/plans", ".arkit/gates", ".arkit/logs")
GITIGNORE = """# arkit project
.arkit/
__pycache__/
*.pyc
*.env
# papers you may read but not redistribute
library/pdf/
domain/exemplars/**/*.pdf
domain/corpus/
"""
_SLOT = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")


def _fill(text: str, mapping: dict[str, str]) -> str:
    missing = sorted({m for m in _SLOT.findall(text) if m not in mapping})
    if missing:
        raise ValueError("unfilled placeholder(s): " + ", ".join(missing))
    return _SLOT.sub(lambda m: mapping[m.group(1)], text)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def arkit_command() -> str:
    """The command line that reaches this very installation, whatever PATH is. Forward slashes: agent CLIs on
    Windows often run commands through bash, where a backslash is an escape and the path would not survive;
    the forward-slash form runs in bash, cmd and PowerShell alike."""
    exe = sys.executable or "python"
    if "\\" in exe:
        exe = Path(exe).as_posix()
    return (f'"{exe}"' if " " in exe else exe) + " -m arkit"


def arkit_command_note() -> str:
    """What the guide must know about typing the prefix in the shells it may be given."""
    note = "The prefix is written with forward slashes on purpose: it runs unchanged in bash, cmd and PowerShell."
    if " " in (sys.executable or ""):
        note += (" The path contains a space, so it is quoted; in PowerShell put the call operator in front of it"
                 " (`& \"...\" -m arkit ...`), in bash and cmd use it as it is.")
    return note


def render_guide(name: str, language: str) -> str:
    text = (HERE / "guide.md").read_text(encoding="utf-8")
    return _fill(text, {"VERSION": __version__, "PROJECT_NAME": name, "LANGUAGE": language,
                        "ARKIT": arkit_command(), "ARKIT_NOTE": arkit_command_note()})


def pick_agent(detect: dict | None, wanted: str | None = None) -> tuple[str, str]:
    """(profile name for [roles] default, a Chinese remark). Logged-in CLIs first, then merely installed ones."""
    if wanted:
        return wanted, f"按 --agent 指定，默认智能体是 {wanted}"
    d = detect or {}
    for want_login in (True, None, False):
        for cli in AGENT_ORDER:
            info = d.get(cli) or {}
            if info.get("found") and info.get("logged_in") is want_login:
                word = {True: "已登录", None: "登录状态未知", False: "未登录"}[want_login]
                return cli, f"探测到 {cli}（{word}），设为默认智能体"
    return "claude", "没有探测到任何智能体 CLI；默认先写成 claude，装好并登录后可在 arkit.toml 的 [roles] 里改"


def _existing_default(toml: Path) -> str:
    """[roles] default of a config that is already there ("" when there is none or it cannot be read)."""
    try:
        import tomllib
        return str((tomllib.loads(toml.read_text(encoding="utf-8")).get("roles") or {}).get("default") or "")
    except (OSError, ValueError):
        return ""


def init(target: Path, *, domain: Path | None = None, agent: str | None = None, language: str = "zh",
         name: str | None = None, detect: dict | None = None, force: bool = False) -> dict:
    """Create or refresh a project. Returns {"root", "agent", "remark_zh", "created": [...], "kept": [...]}.

    Re-running is safe: the three guide files are refreshed (they are generated), everything else that exists
    is kept. A guide file that is not ours (no arkit marker) is kept unless `force`.
    """
    root = Path(target).resolve()
    if root.exists() and not root.is_dir():
        raise ValueError(f"{root} 已存在且不是目录")
    if domain is not None and not Path(domain).is_dir():
        raise ValueError(f"领域包目录不存在：{domain}")
    if agent and agent not in (*AGENT_ORDER, "mock"):
        raise ValueError(f"--agent 只能是 {' / '.join(AGENT_ORDER)} / mock，现在是 {agent!r}")
    existing = _existing_default(root / "arkit.toml")
    if existing:
        detect = detect or {}  # the config is kept as it is, so there is nothing to choose: skip the slow probe
    if detect is None and not agent:
        try:
            from .. import agents
            detect = agents.detect()
        except Exception:
            detect = {}
    root.mkdir(parents=True, exist_ok=True)
    name = name or root.name
    created: list[str] = []
    kept: list[str] = []

    def put(rel: str, text: str, *, generated: bool = False) -> None:
        f = root / rel
        if f.exists():
            ours = generated and f.read_text(encoding="utf-8", errors="replace").lstrip().startswith(GUIDE_MARK)
            if not (ours or (generated and force)):
                kept.append(rel)
                return
        _write(f, text)
        created.append(rel)

    for d in DIRS:
        (root / d).mkdir(parents=True, exist_ok=True)

    guide = render_guide(name, language)
    for g in GUIDE_FILES:
        put(g, guide, generated=True)

    default, remark = pick_agent(detect, agent)
    if existing:
        default, remark = existing, "arkit.toml 已存在，保持原样；默认智能体仍是其中 [roles] default 的设置"
    toml = _fill((HERE / "arkit.toml.tmpl").read_text(encoding="utf-8"),
                 {"NAME": name.replace("\\", "/").replace('"', "'"), "LANGUAGE": language, "DEFAULT_AGENT": default})
    put("arkit.toml", toml)
    put("notes/brief.md", _fill((HERE / "brief.md.tmpl").read_text(encoding="utf-8"), {"NAME": name}))
    put(".gitignore", GITIGNORE)

    if domain is not None:
        # a ready pack: copy what is not there yet, never replace the user's files
        for src in sorted(Path(domain).rglob("*")):
            rel = "domain/" + src.relative_to(domain).as_posix()
            if src.is_dir() or "__pycache__" in src.parts:
                continue
            dst = root / rel
            if dst.exists():
                kept.append(rel)
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            created.append(rel)
    skel = HERE / "domain_skeleton"
    for src in sorted(skel.rglob("*")):
        if src.is_file():
            rel = "domain/" + src.relative_to(skel).as_posix()
            put(rel, src.read_text(encoding="utf-8"))

    return {"root": str(root), "name": name, "agent": default, "remark_zh": remark, "created": created,
            "kept": kept, "arkit": arkit_command()}
