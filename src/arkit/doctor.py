"""`arkit doctor`: what this machine has, in one table. Reads only; `--live` makes one tiny call per profile."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import plan as _plan

CLIS = ("claude", "codex", "agy")
LATEX = ("latexmk", "pdflatex", "xelatex", "lualatex", "bibtex", "biber", "tectonic", "perl")
MIN_PY = (3, 11)
DISK_WARN_GB = 2.0   # workers are stopped below this, so say it before a run starts
LOGIN_HINT = {
    "claude": "请用户自己在终端运行一次 claude 并按提示登录（不要向用户要密钥）",
    "codex": "请用户自己在终端运行一次 codex 并按提示登录（不要向用户要密钥）",
    "agy": "请用户自己在终端不带参数运行一次 agy 并按提示登录（不要向用户要密钥）",
}
INSTALL_HINT = {
    "claude": "安装 Claude Code 命令行后重新运行 arkit doctor",
    "codex": "安装 Codex 命令行后重新运行 arkit doctor",
    "agy": "安装 Antigravity 命令行后重新运行 arkit doctor",
}


def _item(id_: str, label: str, status: str, detail: str = "", fix: str = "", **extra: Any) -> dict:
    return {"id": id_, "label_zh": label, "status": status, "detail": detail, "fix_zh": fix, **extra}


def _version(argv: list[str]) -> str:
    """First line a tool prints for its version flag; empty when it cannot be run."""
    try:
        r = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (r.stdout or r.stderr or b"").decode("utf-8", errors="replace").strip()
    return text.splitlines()[0][:120] if text else ""


def _find_project(start: Path | None) -> Path | None:
    start = Path(start or Path.cwd()).resolve()
    try:
        from . import config
        return Path(config.find_project(start))
    except Exception:
        for d in (start, *start.parents):
            if (d / "arkit.toml").is_file():
                return d
    return None


def _writable(d: Path) -> str:
    """Empty when a file can be created and removed in `d`, else the reason."""
    try:
        fd, name = tempfile.mkstemp(prefix=".arkit_probe_", dir=d)
        os.close(fd)
        os.unlink(name)
        return ""
    except OSError as e:
        return f"{type(e).__name__}: {e}"


def check_python() -> dict:
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PY
    return _item("python", "Python", "ok" if ok else "fail",
                 f"{v.major}.{v.minor}.{v.micro}  {platform.system()} {platform.machine()}",
                 "" if ok else f"需要 Python {MIN_PY[0]}.{MIN_PY[1]} 或更新：换一个解释器重建虚拟环境")


def check_agents(detect: dict | None = None, pairs: set | None = None) -> tuple[list[dict], dict]:
    """The three CLIs as auto-detection finds them. `pairs` adds the (cli, bin) of the project's profiles to the
    probe, so the returned table also answers for binaries that only arkit.toml names (see check_config)."""
    err = ""
    if detect is None:
        try:
            detect = _plan.probe_profiles({(c, "") for c in CLIS} | set(pairs or ()))
        except Exception as e:  # the adapter itself is broken: say so instead of "no CLI"
            detect, err = {}, f"{type(e).__name__}: {e}"
    items = []
    for cli in CLIS:
        d = detect.get(cli) or {}
        if not d.get("found"):
            items.append(_item(f"agent.{cli}", f"智能体 CLI {cli}", "warn", err or "没有找到", d.get("note") or INSTALL_HINT[cli],
                               found=False, logged_in=None))
            continue
        login = d.get("logged_in")
        word = {True: "已登录", False: "未登录", None: "登录状态未知"}[login if login in (True, False) else None]
        detail = f"{d.get('version') or '版本未知'}  {word}  {d.get('path') or ''}".strip()
        fix = LOGIN_HINT[cli] if login is False else ("" if login else "登录状态探测不到；用 arkit doctor --live 实测一次")
        items.append(_item(f"agent.{cli}", f"智能体 CLI {cli}", "warn" if login is False else "ok", detail,
                           fix or d.get("note") or "", found=True, logged_in=login, path=d.get("path"),
                           version=d.get("version")))
    return items, detect


def check_latex() -> dict:
    found = {b: shutil.which(b) for b in LATEX}
    have = [b for b, p in found.items() if p]
    engine = next((b for b in _plan.LATEX_BINS if found.get(b)), None)
    if not engine:
        return _item("latex", "LaTeX", "warn", "没有找到 latexmk / pdflatex / xelatex / tectonic",
                     "不影响安装和求解；写论文时只产出 .tex 源文件。要 PDF 请装 TeX Live、MiKTeX 或 tectonic，并让它在 PATH 里",
                     engines=[])
    ver = _version([found[engine], "--version"])
    notes = []
    if found.get("latexmk") and not found.get("perl"):
        notes.append("latexmk 需要 perl，但没找到 perl")
    if not (found.get("bibtex") or found.get("biber") or found.get("tectonic")):
        notes.append("没有 bibtex / biber，参考文献可能编不出来")
    return _item("latex", "LaTeX", "warn" if notes else "ok", f"{', '.join(have)}  ({ver})",
                 "；".join(notes), engines=have)


def check_packages(cards: dict[str, dict] | None = None) -> list[dict]:
    """Optional third-party packages, grouped by the capability (or pip extra) that wants them."""
    groups: dict[str, list[str]] = {}
    for cid, card in sorted((cards or {}).items()):
        want = ((card.get("needs") or {}).get("python_extras")) or []
        if want:
            groups[f"能力 {cid}"] = want
    seen = {p for want in groups.values() for p in _plan.package_names(want)}
    for extra in _plan.EXTRAS:                 # an extra gets its own line only for a package no capability line shows
        if set(_plan.package_names([extra])) - seen:
            groups.setdefault(f"extra [{extra}]", [extra])
            seen |= set(_plan.package_names([extra]))
    items = []
    for label, want in groups.items():
        pkgs = _plan.package_names(want)
        miss = _plan.missing_packages(want)
        how = "pip install " + " ".join(miss)
        key = ("cap." if label.startswith("能力") else "extra.") + label.split()[-1].strip("[]")
        items.append(_item(f"packages.{key}", f"可选 Python 包（{label}）",
                           "warn" if miss else "ok",
                           ", ".join(f"{p}{'' if p not in miss else ' 缺'}" for p in dict.fromkeys(pkgs)),
                           f"用到时相关工具会报错；需要的话运行 {how}" if miss else "", missing=miss))
    return items


def check_disk(where: Path) -> dict:
    try:
        free = shutil.disk_usage(where).free / 2**30
    except OSError as e:
        return _item("disk", "磁盘空余", "warn", f"读不到（{e}）")
    low = free < DISK_WARN_GB
    return _item("disk", "磁盘空余", "warn" if low else "ok", f"{free:.1f} GB（{where}）",
                 f"低于 {DISK_WARN_GB:g} GB 时长任务会被停下，请先清理" if low else "", free_gb=round(free, 1))


def check_project(project: Path | None, cwd: Path) -> dict:
    if project is None:
        why = _writable(cwd)
        return _item("project", "项目目录", "info", f"当前目录不在 arkit 项目里（{cwd}）" + (f"；且不可写：{why}" if why else ""),
                     "要开始一个课题：arkit init <目录>", root=None)
    why = _writable(project)
    return _item("project", "项目目录", "fail" if why else "ok", f"{project}" + (f"  不可写：{why}" if why else "  可写"),
                 "换一个有写权限的目录，或修正权限" if why else "", root=str(project))


def _load_config(project: Path | None) -> tuple[dict, str]:
    if project is None:
        return {}, ""
    try:
        from . import config
        return config.load(project), ""
    except Exception as e:
        return {}, f"{type(e).__name__}: {e}"


def check_config(project: Path | None, detect: dict, loaded: tuple[dict, str] | None = None) -> tuple[list[dict], dict]:
    """Does arkit.toml load, does every role point at a profile whose CLI is here, and does every configured
    `bin` exist. The lookup is per profile, the way the engine starts it: `bin` when set, auto-detection else."""
    if project is None:
        return [], {}
    cfg, problem = loaded if loaded is not None else _load_config(project)
    if problem:
        return [_item("config", "arkit.toml", "fail", f"读不出来：{problem}", "修正 arkit.toml 的语法")], {}
    profiles = cfg.get("agents") or {}
    notes, status = [], "ok"
    worse = lambda new: "fail" if "fail" in (new, status) else "warn"  # noqa: E731
    used: set[str] = set()
    for key, pname in (cfg.get("roles") or {}).items():
        prof = profiles.get(pname) or ({"cli": pname} if pname in _plan.CLI_NAMES else None)
        if not isinstance(prof, dict):
            notes.append(f"[roles] {key} = {pname!r}，但没有 [agents.{pname}]")
            status = "fail"
            continue
        used.add(pname)
        cli, bin_ = _plan.profile_pair(prof, pname)
        if cli == "mock":
            notes.append(f"[roles] {key} 用的是 mock（只产出占位内容）")
            status = worse("warn")
        elif cli not in _plan.CLI_NAMES:
            notes.append(f"[agents.{pname}] 的 cli = {cli!r} 不是 {' / '.join(_plan.CLI_NAMES)} 之一（[roles] {key} 在用）")
            status = "fail"
        elif not bin_ and not _plan.detect_lookup(detect, cli).get("found"):
            notes.append(f"[roles] {key} 用的 {cli} 这台机器上没有")
            status = worse("warn")
    for pname, prof in profiles.items():
        if not isinstance(prof, dict):
            continue
        cli, bin_ = _plan.profile_pair(prof, pname)
        if bin_ and cli in CLIS and not _plan.detect_lookup(detect, cli, bin_).get("found"):
            # a role on this profile cannot start (the plan check refuses it); an unused profile is only a remark
            notes.append(f"[agents.{pname}] 的 bin = {bin_!r} 不存在或不能运行"
                         + ("（有角色在用）" if pname in used else "（目前没有角色用它）"))
            status = worse("fail" if pname in used else "warn")
    return [_item("config", "arkit.toml", status, "；".join(notes) or f"{len(profiles)} 个智能体配置，默认 {((cfg.get('roles') or {}).get('default'))!r}",
                  "改 arkit.toml 的 [roles] / [agents.*]（bin 留空 = 自动探测），或安装并登录对应的 CLI" if notes else "")], cfg


def check_live(cfg: dict, detect: dict) -> list[dict]:
    """One tiny real call per configured profile (or per detected CLI when there is no project)."""
    from . import agents
    profiles = {n: p for n, p in (cfg.get("agents") or {}).items() if isinstance(p, dict)}
    if not profiles:
        profiles = {c: {"cli": c} for c in CLIS if (detect.get(c) or {}).get("found")}
    items = []
    for name, prof in profiles.items():
        cli, bin_ = _plan.profile_pair(prof, name)
        if cli != "mock" and not _plan.detect_lookup(detect, cli, bin_).get("found"):
            items.append(_item(f"live.{name}", f"实测调用 {name}", "info", f"跳过：没有找到 {cli}"))
            continue
        try:
            r = agents.selftest(prof)
        except Exception as e:
            r = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
        ok = r.get("status") == "ok"
        detail = f"{r.get('status')}  {r.get('seconds', 0):.0f}s  model={r.get('model') or '?'}" if ok else \
            f"{r.get('status')}：{str(r.get('detail') or '')[:200]}"
        fix = "" if ok else (LOGIN_HINT.get(cli, "") if r.get("status") in ("auth", "no_session") else
                             "额度用完或被限流：等额度恢复，或换一个 CLI" if r.get("status") == "quota" else
                             "看日志：" + str(r.get("log") or "（无）"))
        items.append(_item(f"live.{name}", f"实测调用 {name}", "ok" if ok else "fail", detail, fix,
                           result_status=r.get("status")))
    return items


def run(start: Path | None = None, *, live: bool = False, detect: dict | None = None,
        cards: dict[str, dict] | None = None) -> dict:
    cwd = Path(start or Path.cwd()).resolve()
    project = _find_project(cwd)
    items = [check_python()]
    loaded = _load_config(project)
    agent_items, detect = check_agents(detect, _plan.config_pairs(loaded[0], all_profiles=True))
    items += agent_items
    cfg_items, cfg = check_config(project, detect, loaded)
    items += cfg_items
    items.append(check_latex())
    try:
        cards = _plan.load_cards() if cards is None else cards
    except Exception:
        cards = {}
    items += check_packages(cards)
    items.append(check_disk(project or cwd))
    items.append(check_project(project, cwd))
    if live:
        items += check_live(cfg, detect)
    usable = [c for c in CLIS if (detect.get(c) or {}).get("found") and (detect.get(c) or {}).get("logged_in") is not False]
    fails = [i for i in items if i["status"] == "fail"]
    return {"ok": not fails, "ready_for_real_runs": bool(usable) and not fails, "usable_agents": usable,
            "project": str(project) if project else None, "python": sys.executable,
            "arkit_cmd": [sys.executable, "-m", "arkit"], "items": items}


MARK = {"ok": "[ ok ]", "warn": "[warn]", "fail": "[FAIL]", "info": "[info]"}


def render(report: dict) -> str:
    L = ["arkit doctor", ""]
    for i in report["items"]:
        L.append(f"{MARK[i['status']]} {i['label_zh']}: {i['detail']}")
        if i.get("fix_zh"):
            L.append(f"         -> {i['fix_zh']}")
    L.append("")
    if not report["ok"]:
        L.append("结论：有必须先解决的问题（见 [FAIL]）。")
    elif report["ready_for_real_runs"]:
        L.append(f"结论：可以做真实任务。可用的智能体 CLI：{', '.join(report['usable_agents'])}。")
    else:
        L.append("结论：安装本身没有问题，但没有已登录的智能体 CLI，目前只能跑离线自检（arkit selftest），不能做真实任务。")
    exe, *rest = report["arkit_cmd"]
    exe = Path(exe).as_posix() if "\\" in exe else exe   # forward slashes also work in bash, where "\" is an escape
    L.append("调用方式（不依赖 PATH）：" + " ".join(f'"{a}"' if " " in a else a for a in [exe, *rest]))
    return "\n".join(L)


def main(args: Any) -> int:
    report = run(live=bool(getattr(args, "live", False)))
    print(json.dumps(report, ensure_ascii=True, indent=1) if getattr(args, "json", False) else render(report))
    return 0 if report["ok"] else 1
