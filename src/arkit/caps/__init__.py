"""Capability registry and the helpers every capability shares.

A capability is a directory `<id>/` holding card.json, cap.py (`run(run) -> dict`, optional `check(...)`),
mock.py (`respond(call) -> str | None`) and its roles/ prompts/ tools/ data/. Shipped ones live in this package;
more directories can be added with `add_path()` or the environment variable ARKIT_CAPS_PATH (os.pathsep separated),
which a detached worker inherits.
"""
from __future__ import annotations

import importlib
import json
import os
import re
from pathlib import Path
from types import ModuleType
from typing import Mapping

INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md")
_SLOT = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
_ID = re.compile(r"^[a-z][a-z0-9_]*$")


def add_path(directory: str | os.PathLike) -> None:
    """Make capabilities under `directory` (one sub-directory per capability id) discoverable and importable."""
    d = str(Path(directory).resolve())
    if d not in list(__path__):
        __path__.append(d)
        importlib.invalidate_caches()


for _d in os.environ.get("ARKIT_CAPS_PATH", "").split(os.pathsep):
    if _d.strip():
        add_path(_d.strip())


def path(cap_id: str) -> Path:
    """Directory of a capability."""
    for base in __path__:
        d = Path(base) / cap_id
        if (d / "card.json").is_file():
            return d
    raise KeyError(f"没有名为 {cap_id!r} 的能力（arkit caps 可列出全部）")


def discover() -> dict[str, dict]:
    """{capability id: card} for every capability directory that has a readable card.json."""
    out: dict[str, dict] = {}
    for base in __path__:
        b = Path(base)
        if not b.is_dir():
            continue
        for d in sorted(b.iterdir()):
            f = d / "card.json"
            if not _ID.match(d.name) or d.name in out or not f.is_file():
                continue
            try:
                card = json.loads(f.read_bytes().decode("utf-8-sig"))
            except (OSError, ValueError) as e:
                raise ValueError(f"能力卡片 {f} 读不出来: {e}") from None
            if not isinstance(card, dict):
                raise ValueError(f"能力卡片 {f} 必须是一个 JSON 对象")
            card.setdefault("id", d.name)
            out[d.name] = card
    return dict(sorted(out.items()))


def card(cap_id: str) -> dict:
    cards = discover()
    if cap_id not in cards:
        raise KeyError(f"没有名为 {cap_id!r} 的能力；已有: {', '.join(cards) or '无'}")
    return cards[cap_id]


def load(cap_id: str, module: str = "cap") -> ModuleType:
    """The capability's module (cap.py by default; `module="mock"` gives mock.py)."""
    path(cap_id)  # a clear error for an unknown id instead of ModuleNotFoundError
    return importlib.import_module(f"{__name__}.{cap_id}.{module}")


def text(cap_id: str, relative: str) -> str:
    """A text resource of a capability, e.g. text("write", "roles/planner.md")."""
    return (path(cap_id) / relative).read_bytes().decode("utf-8-sig")


def render(text: str, mapping: Mapping[str, object]) -> str:
    """Fill {{NAME}} slots (upper-case names) from mapping. A slot without a value is an error, never left in."""
    missing = sorted({m for m in _SLOT.findall(text) if m not in mapping})
    if missing:
        raise ValueError("unfilled placeholder(s): " + ", ".join("{{%s}}" % m for m in missing))
    return _SLOT.sub(lambda m: str(mapping[m.group(1)]), text)


def slots(text: str) -> list[str]:
    """Names of the {{NAME}} slots in a text, in order of first use."""
    return list(dict.fromkeys(_SLOT.findall(text)))


def write_instructions(directory: str | os.PathLike, text: str) -> list[Path]:
    """Write the same instruction text as CLAUDE.md, AGENTS.md and GEMINI.md, so whichever CLI works in the
    directory finds it. Prompts still name the file to read; nothing relies on auto-loading."""
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    out = []
    for name in INSTRUCTION_FILES:
        with open(d / name, "w", encoding="utf-8", newline="\n") as h:
            h.write(text if text.endswith("\n") else text + "\n")
        out.append(d / name)
    return out
