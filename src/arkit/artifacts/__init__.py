"""Artifact kinds. Each kind is a module `arkit/artifacts/<kind>.py` with

    DESC_ZH = "..."                                   # one line for `arkit kinds`
    def check(path: Path, project=None) -> list[str]  # problems in Chinese; empty list = valid

Registry: kinds() -> {kind: DESC_ZH}, check(kind, path, project=None) -> list[str].
"""
from __future__ import annotations

import importlib
import os
import pkgutil
from pathlib import Path
from typing import Callable

_extra: dict[str, tuple[Callable, str]] = {}


def register(kind: str, check_fn: Callable, desc_zh: str = "") -> None:
    """Add a kind at run time (plugins, tests). A registered kind wins over a module of the same name."""
    _extra[kind] = (check_fn, desc_zh)


def unregister(kind: str) -> None:
    _extra.pop(kind, None)


def _names() -> list[str]:
    mods = [m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_")]
    return sorted(set(mods) | set(_extra))


def _module(kind: str):
    return importlib.import_module(f"{__name__}.{kind}")


def kinds() -> dict[str, str]:
    """{kind: one-line Chinese description}, sorted by kind."""
    out = {}
    for k in _names():
        if k in _extra:
            out[k] = _extra[k][1]
            continue
        try:
            out[k] = getattr(_module(k), "DESC_ZH", "")
        except Exception as e:  # one broken checker must not hide the others
            out[k] = f"（检查器加载失败: {type(e).__name__}: {e}）"
    return out


def known(kind: str) -> bool:
    return kind in _names()


def check(kind: str, path: str | os.PathLike, project=None) -> list[str]:
    """Problems of the artifact at `path` as a `kind`; empty list = valid. Never raises: an unknown kind, a missing
    path or a crashing checker is itself reported as a problem."""
    p = Path(path)
    if not known(kind):
        return [f"未知的产物类型 {kind!r}；已有: {', '.join(_names()) or '无'}"]
    if not p.exists():
        return [f"路径不存在: {p}"]
    try:
        fn = _extra[kind][0] if kind in _extra else _module(kind).check
        try:
            problems = fn(p, project)
        except TypeError as e:
            if "positional argument" not in str(e):
                raise
            problems = fn(p)  # a checker written without the project argument
        return [str(x) for x in (problems or [])]
    except Exception as e:
        return [f"检查 {kind} 时出错（{type(e).__name__}: {e}）"]
