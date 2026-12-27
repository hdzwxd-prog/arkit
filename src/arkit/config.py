"""Project configuration: arkit.toml merged over defaults, and the Project object every module receives."""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

CONFIG_NAME = "arkit.toml"
STATE_DIR = ".arkit"
CLIS = ("claude", "codex", "agy", "mock")
ACCESS = ("read", "write", "full")
TIERS = ("strong", "standard", "cheap")

DEFAULTS: dict = {
    "project": {"name": "", "language": "zh"},
    "agents": {},
    "roles": {"default": "claude"},
    "access": {"max": "full"},
    "compute": {"backend": "local", "workers": 0},
    "budget": {"tokens_max": 0},
    "env": {},
}
# a profile named after a CLI works without being declared, so `[roles] default = "mock"` is enough for offline runs
_PROFILE_DEFAULTS = {"bin": "", "max_parallel": 2, "tiers": {}}
_BUILTIN_PARALLEL = {"claude": 3, "codex": 2, "agy": 2, "mock": 8}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


def load(project_root: str | os.PathLike) -> dict:
    """arkit.toml of the project merged over DEFAULTS. A missing file gives the defaults."""
    root = Path(project_root)
    f = root / CONFIG_NAME
    user: dict = {}
    if f.is_file():
        try:
            user = tomllib.loads(f.read_bytes().decode("utf-8-sig"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            raise ValueError(f"配置文件 {f} 不是合法的 TOML: {e}") from None
    cfg = _merge(DEFAULTS, user)
    if not cfg["project"].get("name"):
        cfg["project"]["name"] = root.resolve().name
    if cfg["access"].get("max") not in ACCESS:
        raise ValueError(f"{f}: [access] max 必须是 read / write / full 之一，现在是 {cfg['access'].get('max')!r}")
    for name, prof in cfg["agents"].items():
        if not isinstance(prof, dict):
            raise ValueError(f"{f}: [agents.{name}] 必须是一个表")
    return cfg


def find_project(start: str | os.PathLike | None = None) -> Path:
    """Walk up from start (default: the current directory) to the directory holding arkit.toml."""
    p = Path(start or os.getcwd()).resolve()
    if p.is_file():
        p = p.parent
    for d in (p, *p.parents):
        if (d / CONFIG_NAME).is_file():
            return d
    raise FileNotFoundError(f"从 {p} 往上找不到 {CONFIG_NAME}；请先运行 arkit init <目录>，或进入项目目录再运行")


def min_access(*levels: str | None) -> str:
    """The lowest of the given access levels (unknown or empty ones are ignored; none given = full)."""
    idx = [ACCESS.index(a) for a in levels if a in ACCESS]
    return ACCESS[min(idx)] if idx else "full"


class Project:
    """A project directory with its configuration.

    root: Path   config: dict   domain: Path (<root>/domain)   language: str   state: Path (<root>/.arkit)
    """

    def __init__(self, root: str | os.PathLike, config: dict | None = None):
        self.root = Path(root).resolve()
        self.config = _merge(DEFAULTS, config) if config is not None else load(self.root)
        if not self.config["project"].get("name"):
            self.config["project"]["name"] = self.root.name
        self.domain = self.root / "domain"
        self.state = self.root / STATE_DIR

    @classmethod
    def find(cls, start: str | os.PathLike | None = None) -> "Project":
        return cls(find_project(start))

    @property
    def name(self) -> str:
        return self.config["project"]["name"]

    @property
    def language(self) -> str:
        return self.config["project"].get("language") or "zh"

    def path(self, relative: str | os.PathLike) -> Path:
        """A path given relative to the project root (absolute paths pass through)."""
        p = Path(relative)
        return p if p.is_absolute() else self.root / p

    def profile(self, name: str) -> dict:
        """The agent profile `name` with defaults filled and "name" added. KeyError (Chinese text) when unknown."""
        agents = self.config.get("agents") or {}
        if name in agents:
            prof = {**_PROFILE_DEFAULTS, **copy.deepcopy(agents[name])}
            prof.setdefault("cli", name if name in CLIS else "")
        elif name in CLIS:
            prof = {**_PROFILE_DEFAULTS, "cli": name, "max_parallel": _BUILTIN_PARALLEL[name]}
        else:
            raise KeyError(f"arkit.toml 里没有名为 {name!r} 的智能体配置（[agents.{name}]）；"
                           f"已有: {', '.join(sorted(agents)) or '无'}")
        if prof.get("cli") not in CLIS:
            raise KeyError(f"[agents.{name}] 的 cli 必须是 {' / '.join(CLIS)} 之一，现在是 {prof.get('cli')!r}")
        prof["name"] = name
        prof["tiers"] = dict(prof.get("tiers") or {})
        return prof

    def role_profile_name(self, cap: str, role: str) -> str:
        roles = self.config.get("roles") or {}
        return roles.get(f"{cap}.{role}") or roles.get("default") or "claude"

    def role_profile(self, cap: str, role: str, override: str | None = None) -> dict:
        """Which profile does this role: explicit override, then [roles] "<cap>.<role>", then [roles] default."""
        return self.profile(override or self.role_profile_name(cap, role))

    def env(self, key: str, default: str | None = None) -> str | None:
        """Value of the environment variable whose NAME is listed under [env] (values never live in files)."""
        var = (self.config.get("env") or {}).get(key)
        return os.environ.get(var, default) if var else default

    def __repr__(self) -> str:
        return f"Project({str(self.root)!r})"


def as_project(p) -> Project:
    return p if isinstance(p, Project) else Project(p)
