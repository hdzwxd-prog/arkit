"""Plan files: load, check (SPEC section 9), approve, and the refusal to run what was not approved.

A plan is a JSON file `plans/<plan_id>.json` that chains capabilities. Nothing here starts an agent; the check
only reads cards, files and the result of `arkit.agents.detect()`.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
ACCESS = {"read": 0, "write": 1, "full": 2}
CLI_NAMES = ("claude", "codex", "agy", "mock")
NOTICE_ZH = ("工作智能体会在项目目录内无人值守地执行 shell 命令、读写文件并联网，"
             "使用的是你本机已登录的智能体 CLI 账号和额度；请只在你愿意交给它的目录里运行。")

# An input of the kind on the left also accepts an artifact of a kind on the right (a superset of it).
KIND_ACCEPTS = {"domain": {"domain_built"}}

# How an output-path placeholder is derived from an input artifact when the step's params do not give it.
# kind -> (placeholder, function of the artifact's relative path)
_FROM_INPUT: dict[str, tuple[str, Callable[[Path], str]]] = {
    "card": ("card_id", lambda p: p.stem),
    "problem": ("pid", lambda p: p.name),
    "race": ("pid", lambda p: p.name),
    "final": ("pid", lambda p: p.parent.name),
    "paper": ("name", lambda p: p.name),
    "repro": ("paper_id", lambda p: p.name),
}

# pip extra -> import names it provides (kept in step with pyproject.toml), and odd package -> import names.
EXTRAS = {"write": ["pymupdf", "matplotlib", "numpy"], "lit": ["pymupdf"], "pdf": ["pymupdf"],
          "sci": ["numpy", "matplotlib"]}
IMPORT_NAME = {"pymupdf": "pymupdf", "pillow": "PIL", "pyyaml": "yaml", "scikit-learn": "sklearn"}
LATEX_BINS = ("latexmk", "pdflatex", "xelatex", "lualatex", "tectonic")


class PlanError(Exception):
    """A plan that cannot be loaded, approved or run. The message is Chinese, ready to show."""


# ----------------------------------------------------------------------------------------------- small helpers

def _jsave(path: Path, obj: Any) -> None:
    try:
        from arkit.util import jsave  # the shared atomic writer
    except Exception:  # sibling module missing in a partial checkout: same contract, local copy
        jsave = None
    if jsave is not None:
        jsave(path, obj)
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for i in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # antivirus / indexer holds the target for a moment on Windows
            if i == 19:
                raise
            time.sleep(0.05 * (i + 1))


def _jload(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def plan_dir(root: Path, plan_id: str) -> Path:
    return Path(root) / ".arkit" / "plans" / plan_id


def locate(root: Path, ref: str) -> Path:
    """`ref` is a plan id, or a path to the plan file (absolute, or relative to cwd or to the project)."""
    root = Path(root)
    for c in (Path(ref), root / ref, root / "plans" / ref, root / "plans" / f"{ref}.json"):
        if c.is_file():
            return c.resolve()
    raise PlanError(f"找不到计划文件：{ref}（应放在 plans/<plan_id>.json）")


def load(path: Path) -> dict:
    path = Path(path)
    try:
        plan = _jload(path)
    except FileNotFoundError:
        raise PlanError(f"找不到计划文件：{path}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise PlanError(f"计划文件不是合法的 JSON（{path.name}）：{e}") from None
    if not isinstance(plan, dict):
        raise PlanError("计划文件的最外层必须是一个 JSON 对象")
    pid = plan.get("plan_id")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        raise PlanError("plan_id 缺失或含有不允许的字符（只用字母、数字、_ . -）")
    return plan


# ----------------------------------------------------------------------------------------------- cards

def caps_dirs() -> list[Path]:
    """Directories that hold `<cap_id>/card.json`: the package's search path, which `arkit.caps` extends with
    ARKIT_CAPS_PATH (os.pathsep list) and `add_path()`."""
    try:
        from arkit import caps
        return [Path(p) for p in caps.__path__]
    except Exception:
        return [Path(p.strip()) for p in os.environ.get("ARKIT_CAPS_PATH", "").split(os.pathsep) if p.strip()]


def load_cards(dirs: list[Path] | None = None) -> dict[str, dict]:
    """All capability cards by id. A card that does not parse is returned as {"id", "_error"} so it is visible."""
    cards: dict[str, dict] = {}
    for d in (caps_dirs() if dirs is None else dirs):
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*/card.json")):
            if not re.match(r"^[a-z][a-z0-9_]*$", f.parent.name):
                continue
            try:
                card = _jload(f)
                if not isinstance(card, dict):
                    raise ValueError("card.json must hold one object")
            except Exception as e:
                card = {"id": f.parent.name, "_error": f"{type(e).__name__}: {e}"}
            card.setdefault("id", f.parent.name)
            card["_dir"] = str(f.parent)
            cards.setdefault(card["id"], card)
    return cards


def public_card(card: dict) -> dict:
    return {k: v for k, v in card.items() if not k.startswith("_") or k == "_error"}


# ----------------------------------------------------------------------------------------------- plan structure

def step_deps(step: dict) -> list[str]:
    deps = []
    for src in (step.get("inputs") or {}).values():
        if isinstance(src, dict) and isinstance(src.get("from"), str):
            sid = src["from"].split(".", 1)[0]
            if sid not in deps:
                deps.append(sid)
    return deps


def levels(plan: dict) -> list[list[str]]:
    """Step ids grouped so that every step only depends on earlier groups; one group may run in parallel."""
    left = {s["id"]: set(step_deps(s)) for s in plan.get("steps", [])}
    done: set[str] = set()
    out: list[list[str]] = []
    while left:
        ready = [sid for sid, deps in left.items() if deps <= done]
        if not ready:
            raise PlanError("步骤之间的 from 引用成环或指向不存在的步骤：" + ", ".join(left))
        out.append(ready)
        done.update(ready)
        for sid in ready:
            del left[sid]
    return out


def source_path(src: dict) -> str | None:
    """The project-relative path a `path` or `user` source names (`{"user": "<path>"}` is the short form)."""
    if "path" in src:
        return src["path"] if isinstance(src["path"], str) else None
    if isinstance(src.get("user"), str) and "from" not in src:
        return src["user"]
    return None


def _safe_rel(rel: str) -> bool:
    p = Path(rel)
    return bool(rel.strip()) and not p.is_absolute() and ".." not in p.parts and not re.match(r"^[A-Za-z]:", rel)


def fill_path(template: str, values: dict[str, Any]) -> tuple[str, list[str]]:
    """Fill `{name}` placeholders; returns (path, names that had no value)."""
    missing: list[str] = []

    def sub(m: re.Match) -> str:
        v = values.get(m.group(1))
        if v is None or v == "":
            missing.append(m.group(1))
            return m.group(0)
        return str(v)

    return re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", sub, template), missing


def placeholders(card: dict) -> set[str]:
    names: set[str] = set()
    for o in card.get("outputs") or []:
        names.update(re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", str(o.get("path", ""))))
    return names


def effective_params(card: dict, step: dict) -> dict:
    params = {p["name"]: p["default"] for p in card.get("params") or [] if "default" in p and "name" in p}
    params.update(step.get("params") or {})
    return params


def resolve_step(card: dict, step: dict, input_rel: dict[str, str], plan_id: str = "") -> tuple[dict[str, dict], list[str]]:
    """Output artifacts of one step: {name: {"kind", "path"}} (path relative to the project), and unfilled
    placeholder names. Same rule as the engine's executor: ids carried by the inputs (by kind, and each input's
    own name), then the step's params, which win."""
    kinds = {i.get("name"): i.get("kind") for i in card.get("inputs") or []}
    values: dict[str, Any] = {"step": step.get("id", ""), "plan": plan_id}
    for name, rel in input_rel.items():
        if not rel:
            continue
        p = Path(rel)
        values.setdefault(name, p.stem if p.suffix else p.name)
        rule = _FROM_INPUT.get(kinds.get(name, ""))
        if rule:
            values.setdefault(rule[0], rule[1](p))
    values.update({k: v for k, v in effective_params(card, step).items()
                   if v not in (None, "") and not isinstance(v, (dict, list))})
    outs: dict[str, dict] = {}
    missing: list[str] = []
    for o in card.get("outputs") or []:
        path, miss = fill_path(str(o.get("path", "")), values)
        missing += [m for m in miss if m not in missing]
        outs[o.get("name")] = {"kind": o.get("kind"), "path": path.replace("\\", "/")}
    return outs, missing


def resolve(plan: dict, cards: dict[str, dict]) -> dict[str, dict]:
    """For every step whose capability is known: {"inputs": {name: rel path}, "outputs": {name: {kind, path}}}.
    Unresolvable references are left out; `check` reports them. The engine may use this to place artifacts."""
    out: dict[str, dict] = {}
    for step in plan.get("steps") or []:
        card = cards.get(step.get("cap")) if isinstance(step, dict) else None
        if not card or "_error" in card:
            continue
        rels: dict[str, str] = {}
        for name, src in (step.get("inputs") or {}).items():
            if not isinstance(src, dict):
                continue
            if isinstance(src.get("from"), str) and "." in src["from"]:
                sid, oname = src["from"].split(".", 1)
                up = out.get(sid, {}).get("outputs", {}).get(oname)
                if up:
                    rels[name] = up["path"]
            else:
                rel = source_path(src)
                if rel and _safe_rel(rel):
                    rels[name] = rel.replace("\\", "/")
        outs, _ = resolve_step(card, step, rels, plan.get("plan_id", ""))
        out[step.get("id")] = {"inputs": rels, "outputs": outs}
    return out


# ----------------------------------------------------------------------------------------------- environment probes

def have_module(pkg: str) -> bool:
    name = IMPORT_NAME.get(pkg.lower(), pkg.lower().replace("-", "_"))
    try:
        if importlib.util.find_spec(name) is not None:
            return True
        return name == "pymupdf" and importlib.util.find_spec("fitz") is not None
    except (ImportError, ValueError):
        return False


def package_names(extras: list[str]) -> list[str]:
    """`needs.python_extras` holds pip extras of arkit ("write") or package names, possibly followed by a remark
    ("pymupdf（仅 pdf=oa 时）"); returns the plain package names."""
    pkgs: list[str] = []
    for e in extras or []:
        m = re.match(r"[A-Za-z0-9][A-Za-z0-9_.-]*", str(e).strip())
        if not m:
            continue
        for p in EXTRAS.get(m.group(0), [m.group(0)]):
            if p not in pkgs:
                pkgs.append(p)
    return pkgs


def missing_packages(extras: list[str]) -> list[str]:
    return [p for p in package_names(extras) if not have_module(p)]


def have_tool(tool: str) -> bool:
    if tool == "latex":
        return any(shutil.which(b) for b in LATEX_BINS)
    return shutil.which(tool) is not None


def role_profile(config: dict, cap: str, role: str) -> str | None:
    roles = config.get("roles") or {}
    return roles.get(f"{cap}.{role}") or roles.get("default")


def _type_ok(value: Any, typ: str) -> bool:
    t = (typ or "").lower()
    if t in ("int", "integer"):
        return isinstance(value, int) and not isinstance(value, bool)
    if t in ("float", "number"):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t in ("str", "string", "path"):
        return isinstance(value, str)
    if t in ("bool", "boolean"):
        return isinstance(value, bool)
    if t in ("list", "array"):
        return isinstance(value, list)
    if t in ("dict", "object"):
        return isinstance(value, dict)
    return True  # a type this version does not know is not a reason to block a plan


def _default_artifact_check(kind: str, path: Path, project: Any = None) -> list[str]:
    from arkit import artifacts
    return list(artifacts.check(kind, path, project) or [])


def _cap_hook(cap: str, name: str, project: Any, inputs: dict[str, Path], params: dict) -> list[str]:
    try:
        spec = importlib.util.find_spec(f"arkit.caps.{cap}.cap")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return []
    fn = getattr(importlib.import_module(f"arkit.caps.{cap}.cap"), name, None)
    return list(fn(project, inputs, params) or []) if fn else []


def _default_cap_check(cap: str, project: Any, inputs: dict[str, Path], params: dict) -> list[str]:
    return _cap_hook(cap, "check", project, inputs, params)


def _default_cap_warnings(cap: str, project: Any, inputs: dict[str, Path], params: dict) -> list[str]:
    """A capability's optional `warnings(project, inputs, params)`: what a run would do without (a degraded
    run), told before the user approves and not only in the run log."""
    return _cap_hook(cap, "warnings", project, inputs, params)


DETECT_TTL_S = 300


def detect_key(cli: str, bin_: str = "") -> str:
    """Key of one (CLI, configured binary) pair in a detect table. A profile without `bin` (auto-detect) is
    keyed by the CLI name alone, which is also the shape `arkit.agents.detect()` returns."""
    return f"{cli}|{bin_}" if bin_ else cli


def profile_pair(profile: dict, name: str = "") -> tuple[str, str]:
    return str(profile.get("cli") or name), str(profile.get("bin") or "")


def detect_lookup(detect: Any, cli: str, bin_: str = "") -> dict:
    """The probe result of a profile. A table handed in by a caller that knows only CLIs (no `cli|bin` entry)
    answers for every profile of that CLI."""
    if not isinstance(detect, dict):
        return {}
    d = detect.get(detect_key(cli, bin_))
    if d is None and bin_:
        d = detect.get(cli)
    return d if isinstance(d, dict) else {}


def config_pairs(config: dict, *, all_profiles: bool = False) -> set[tuple[str, str]]:
    """(cli, bin) of every profile a role of this project points at (or of every declared profile too)."""
    profiles = config.get("agents") or {}
    names = set((config.get("roles") or {}).values()) | (set(profiles) if all_profiles else set())
    pairs = set()
    for name in names:
        prof = profiles.get(name) or ({"cli": name} if name in CLI_NAMES else None)
        if isinstance(prof, dict) and profile_pair(prof, name)[0] in CLI_NAMES:
            pairs.add(profile_pair(prof, name))
    return pairs


def probe_profiles(pairs: Any) -> dict:
    """Probe every (cli, bin) pair with `arkit.agents.detect(bins)`: the same lookup the engine makes when it
    starts the CLI, so a binary that exists only as the configured `bin` is found and a wrong `bin` is not.
    One detect() call takes one binary per CLI, so there are as many calls as the most binaries any CLI has
    (one, unless two profiles of a CLI point to different binaries)."""
    from arkit import agents
    by_cli: dict[str, list[str]] = {}
    for cli, b in sorted(set(pairs)):
        if cli != "mock":
            by_cli.setdefault(cli, []).append(b)
    out: dict = {}
    for i in range(max((len(v) for v in by_cli.values()), default=0)):
        asked = {cli: v[i] for cli, v in by_cli.items() if i < len(v)}
        bins = {cli: b for cli, b in asked.items() if b}
        # only the CLIs this plan uses: an install the plan does not need must not cost its probe time
        found = agents.detect(bins or None, only=sorted(asked))
        for cli, info in (found or {}).items():
            if cli in asked:
                out[detect_key(cli, asked[cli])] = info
            elif cli not in by_cli:
                out.setdefault(cli, info)   # probed on the way, with no configured binary
    return out


def _default_detect(root: Path | None = None, needed: tuple[tuple[str, str], ...] = ()) -> dict:
    """Probe the agent CLIs the given (cli, bin) pairs name. Each probe starts the CLI (seconds apiece), and
    check runs again at approve and run time, so the answer is reused for a few minutes; `arkit doctor`
    always probes afresh. The cache is keyed like the table (`cli` or `cli|bin`), so changing a `bin` in
    arkit.toml never reuses the answer of another binary."""
    cache = Path(root) / ".arkit" / "cache" / "detect.json" if root else None
    keys = [detect_key(*p) for p in needed]
    if cache and cache.is_file():
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            fresh = 0 <= time.time() - float(d["t"]) < DETECT_TTL_S
            # a cached "missing / not logged in" is exactly what the user is about to fix: probe again
            good = all(d["detect"][k]["found"] and d["detect"][k].get("logged_in") is not False
                       and not d["detect"][k].get("timed_out") for k in keys)
            if fresh and good:
                return d["detect"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    found = probe_profiles(needed or [(c, "") for c in CLI_NAMES])
    if cache:
        try:
            _jsave(cache, {"t": time.time(), "detect": found})
        except OSError:
            pass
    return found


def make_project(root: Path, config: dict) -> Any:
    """The `project` object capabilities' check() receives (SPEC 6: .root .config .domain .language)."""
    try:
        from arkit.config import Project
        return Project(Path(root), config)
    except Exception:
        return SimpleNamespace(root=Path(root), config=config, domain=Path(root) / "domain",
                               language=(config.get("project") or {}).get("language", "zh"))


# ----------------------------------------------------------------------------------------------- the check

def check(root: Path, plan_file: Path, *, config: dict | None = None, cards: dict[str, dict] | None = None,
          detect: dict | None = None, artifact_check: Callable[..., list[str]] | None = None,
          cap_check: Callable[..., list[str]] | None = None,
          cap_warnings: Callable[..., list[str]] | None = None, for_run: bool = False, write: bool = True) -> dict:
    """Verify a plan (SPEC 9, groups 1-5) and write `.arkit/plans/<plan_id>/check.json`.

    `for_run=True` is the check `arkit run` makes: what was a to-do for the user is an error by then.
    The keyword arguments replace the live probes (tests, and callers that already hold the data).
    """
    root = Path(root).resolve()
    plan_file = Path(plan_file).resolve()
    plan = load(plan_file)
    if config is None:
        from arkit import config as _config
        config = _config.load(root)
    if cards is None:
        cards = load_cards()
    artifact_check = artifact_check or _default_artifact_check
    if cap_warnings is None:   # a caller that replaced the capability checks gets no live capability code at all
        cap_warnings = _default_cap_warnings if cap_check is None else (lambda *a: [])
    cap_check = cap_check or _default_cap_check
    project = make_project(root, config)

    errors: list[dict] = []
    warnings: list[dict] = []
    todos: list[dict] = []

    def err(group: int, step: str | None, code: str, msg: str) -> None:
        errors.append({"group": group, "step": step, "code": code, "msg_zh": msg})

    def warn(group: int, step: str | None, code: str, msg: str) -> None:
        warnings.append({"group": group, "step": step, "code": code, "msg_zh": msg})

    home = root / "plans" / f"{plan['plan_id']}.json"
    if plan_file != home.resolve():
        # the background worker finds a plan by its id, so the file has exactly one place
        err(1, None, "plan_file_place", f"计划文件必须是 plans/{plan['plan_id']}.json（现在是 {_rel(plan_file, root)}）")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        err(1, None, "no_steps", "计划里没有步骤（steps 应是非空列表）")
        steps = []

    max_access = (config.get("access") or {}).get("max", "full")
    if max_access not in ACCESS:
        err(4, None, "access_max", f"arkit.toml 的 [access] max 只能是 read / write / full，现在是 {max_access!r}")
        max_access = "full"
    profiles = config.get("agents") or {}
    auto = plan.get("auto_gates") or []
    if not isinstance(auto, list):
        err(1, None, "auto_gates", "auto_gates 必须是列表")
        auto = []

    seen: dict[str, dict] = {}       # step id -> {"outputs": {name: {kind, path}}}
    rows: list[dict] = []
    gates: list[dict] = []
    tok_lo = tok_hi = 0.0
    hr_lo = hr_hi = 0.0
    tok_unknown: list[str] = []
    hr_unknown: list[str] = []
    costs: dict[str, dict] = {}      # step id -> {"tokens": [lo, hi] | None, "hours": [lo, hi] | None}
    spends: set[str] = set()         # steps with at least one role on a real CLI (a mock role uses no tokens)
    all_optional = bool(steps)
    clis_needed: dict[tuple[str, str], list[str]] = {}   # (cli, configured bin) -> roles that use it

    for n, step in enumerate(steps):
        if not isinstance(step, dict):
            err(1, None, "step_shape", f"第 {n + 1} 个步骤不是 JSON 对象")
            all_optional = False
            continue
        sid = step.get("id")
        if not isinstance(sid, str) or not ID_RE.match(sid):
            err(1, None, "step_id", f"第 {n + 1} 个步骤的 id 缺失或含有不允许的字符")
            sid = f"#{n + 1}"
        elif sid in seen:
            err(1, sid, "step_id_dup", f"步骤 id “{sid}” 重复")
        cap = step.get("cap")
        card = cards.get(cap) if isinstance(cap, str) else None
        row: dict = {"id": sid, "cap": cap, "depends_on": step_deps(step), "inputs": {}, "outputs": {},
                     "params": {}, "roles": [], "cost": None}
        rows.append(row)
        seen.setdefault(sid, {"outputs": {}})
        if card is None:
            err(1, sid, "cap_unknown", f"没有叫 “{cap}” 的能力；可用的有：{', '.join(sorted(cards)) or '（无）'}")
            all_optional = False
            continue
        if "_error" in card:
            err(1, sid, "card_broken", f"能力 “{cap}” 的 card.json 读不出来：{card['_error']}")
            all_optional = False
            continue
        row["title_zh"] = card.get("title_zh", cap)
        all_optional = all_optional and card.get("approval") == "optional"

        # ---- group 1 and 2: inputs
        decl = {i.get("name"): i for i in card.get("inputs") or []}
        given = step.get("inputs") or {}
        if not isinstance(given, dict):
            err(1, sid, "inputs_shape", "inputs 必须是 {输入名: 来源} 的对象")
            given = {}
        for name in given:
            if name not in decl:
                err(1, sid, "input_unknown", f"能力 “{cap}” 没有叫 “{name}” 的输入；它的输入是：{', '.join(decl) or '（无）'}")
        rels: dict[str, str] = {}
        pending_upstream = False
        for name, d in decl.items():
            kind = d.get("kind")
            src = given.get(name)
            if src is None:
                if d.get("required", False):
                    err(1, sid, "input_missing", f"必需的输入 “{name}”（{kind}）没有来源")
                continue
            keys = [k for k in ("from", "path", "user") if isinstance(src, dict) and k in src]
            if not keys or "from" in keys and len(keys) > 1:
                err(1, sid, "input_source", f"输入 “{name}” 的来源写法不对：应是 {{\"path\": ...}}、"
                                            f"{{\"from\": \"步骤.输出名\"}} 或 {{\"user\": ..., \"path\": ...}} 之一")
                continue
            info: dict = {"kind": kind}
            row["inputs"][name] = info
            if "from" in src:
                ref = src["from"]
                info["source"] = "from"
                info["from"] = ref
                up_id, _, up_out = ref.partition(".") if isinstance(ref, str) else ("", "", "")
                if up_id == sid or up_id not in seen or not up_out:
                    err(1, sid, "from_unknown", f"输入 “{name}” 的 from “{ref}” 必须指向前面某一步的输出（写成 步骤id.输出名）")
                    continue
                up = seen[up_id]["outputs"].get(up_out)
                if up is None:
                    have = ", ".join(seen[up_id]["outputs"]) or "（无）"
                    err(1, sid, "from_output", f"步骤 “{up_id}” 没有叫 “{up_out}” 的输出；它的输出是：{have}")
                    continue
                if up["kind"] != kind and up["kind"] not in KIND_ACCEPTS.get(kind, ()):
                    err(1, sid, "from_kind", f"输入 “{name}” 需要 {kind}，但 {ref} 产出的是 {up['kind']}")
                    continue
                info["path"] = rels[name] = up["path"]
                pending_upstream = True
                continue
            rel = source_path(src)
            info["source"] = "user" if "user" in src else "path"
            if "user" in src:
                info["what_zh"] = str(src["user"])
            if not rel or not _safe_rel(rel):
                err(2, sid, "path_bad", f"输入 “{name}” 的路径必须是项目内的相对路径，现在是 {rel!r}")
                continue
            info["path"] = rels[name] = rel.replace("\\", "/")
            target = root / rel
            if not target.exists():
                what = info.get("what_zh") or f"能力 “{cap}” 的输入 “{name}”（{kind}）"
                if for_run:
                    err(2, sid, "path_missing", f"输入 “{name}” 还不存在：{rel}（{what}）")
                else:
                    todos.append({"step": sid, "input": name, "kind": kind, "path": info["path"],
                                  "what_zh": f"请准备好 {rel}：{what}"})
                pending_upstream = True  # nothing to inspect yet; the capability's own check is deferred too
                continue
            try:
                problems = artifact_check(kind, target, project)
            except Exception as e:
                problems = [f"检查器出错（{type(e).__name__}: {e}）"]
            for p in problems:
                err(2, sid, "artifact_invalid", f"{rel} 不是合格的 {kind}：{p}")

        # ---- group 3: params, the capability's own check
        pdecl = {p.get("name"): p for p in card.get("params") or []}
        params = step.get("params") or {}
        if not isinstance(params, dict):
            err(3, sid, "params_shape", "params 必须是对象")
            params = {}
        free = placeholders(card)
        for k, v in params.items():
            if k in pdecl:
                if not _type_ok(v, str(pdecl[k].get("type", ""))):
                    err(3, sid, "param_type", f"参数 “{k}” 应是 {pdecl[k].get('type')}，现在是 {json.dumps(v, ensure_ascii=False)}")
                choices = pdecl[k].get("choices")
                if isinstance(choices, list) and v not in choices:
                    err(3, sid, "param_choice", f"参数 “{k}” 只能取 {choices}，现在是 {json.dumps(v, ensure_ascii=False)}")
            elif k in free:
                if not isinstance(v, str) or not ID_RE.match(v):
                    err(3, sid, "param_id", f"参数 “{k}” 用在输出路径里，只能用字母、数字、_ . -")
            else:
                err(3, sid, "param_unknown", f"能力 “{cap}” 没有叫 “{k}” 的参数；它的参数是：{', '.join(list(pdecl) + sorted(free - set(pdecl))) or '（无）'}")
        for k, d in pdecl.items():
            if d.get("required") and k not in params and "default" not in d:
                err(3, sid, "param_missing", f"必需的参数 “{k}” 没有给：{d.get('desc_zh', '')}")
        eff = effective_params(card, {"params": params})
        row["params"] = eff
        outs, unfilled = resolve_step(card, {"id": sid, "params": params}, rels, plan["plan_id"])
        for name in unfilled:
            err(3, sid, "output_path", f"输出路径里的 {{{name}}} 没有值：请在这一步的 params 里写 \"{name}\"")
        for name, o in outs.items():
            if not unfilled and not _safe_rel(o["path"]):
                err(3, sid, "output_path", f"输出 “{name}” 的路径不在项目内：{o['path']}")
            for other in rows[:-1]:
                for on, oo in other["outputs"].items():
                    if oo["path"] == o["path"] and not unfilled:
                        warn(3, sid, "output_shared", f"输出 “{name}” 与步骤 “{other['id']}” 的输出 “{on}” 写到同一处：{o['path']}")
        row["outputs"] = outs
        seen[sid] = {"outputs": {} if unfilled else outs}
        try:
            problems = cap_check(cap, project, {k: root / v for k, v in rels.items()}, eff)
        except Exception as e:
            problems = [f"能力自带的检查出错（{type(e).__name__}: {e}）"]
        for p in problems:
            if pending_upstream:
                warn(3, sid, "cap_check_deferred", f"{p}（上游产物还没生成，运行到这一步时会再检查）")
            else:
                err(3, sid, "cap_check", str(p))
        # asked even while an upstream artifact is still to be made: what a run will lack (no journal profile,
        # no LaTeX ...) is known now, and now is when the user decides
        try:
            for line in cap_warnings(cap, project, {k: root / v for k, v in rels.items()}, eff):
                warn(3, sid, "cap_degraded", str(line))
        except Exception as e:   # a warning hook is advice: its own failure is said, it blocks nothing
            warn(3, sid, "cap_warnings_failed", f"能力 “{cap}” 的降级提示没能算出来（{type(e).__name__}: {e}）")

        # ---- group 4: agents, access, tools
        needs = card.get("needs") or {}
        for r in card.get("roles") or []:
            role = r.get("role")
            pname = role_profile(config, cap, role)
            access = r.get("access") or needs.get("agent_access") or "full"
            item = {"role": role, "profile": pname, "tier": r.get("tier", "standard"), "access": access}
            row["roles"].append(item)
            if not pname:
                err(4, sid, "role_profile", f"角色 {cap}.{role} 没有指定智能体：arkit.toml 的 [roles] 里要有 default 或 \"{cap}.{role}\"")
                continue
            prof = profiles.get(pname)
            if prof is None and pname in CLI_NAMES:
                prof = {"cli": pname}  # a profile named after a CLI works without being declared
            if not isinstance(prof, dict):
                err(4, sid, "profile_unknown", f"角色 {cap}.{role} 指向的智能体配置 [agents.{pname}] 不存在")
                continue
            item["cli"] = prof.get("cli") or pname
            if item["cli"] not in CLI_NAMES:
                err(4, sid, "profile_cli", f"[agents.{pname}] 的 cli 必须是 {' / '.join(CLI_NAMES)} 之一，现在是 {item['cli']!r}")
                continue
            clis_needed.setdefault(profile_pair(prof, pname), []).append(f"{cap}.{role}")
            if item["cli"] != "mock":
                spends.add(sid)
            if ACCESS.get(access, 2) > ACCESS[max_access]:
                err(4, sid, "access", f"角色 {cap}.{role} 需要 {access} 权限，但 arkit.toml 的 [access] max 只给到 {max_access}")
        if ACCESS.get(needs.get("agent_access", "read"), 0) > ACCESS[max_access]:
            err(4, sid, "access", f"能力 “{cap}” 需要 {needs.get('agent_access')} 权限，但 [access] max 只给到 {max_access}")
        for tool in needs.get("tools") or []:
            if not have_tool(tool):
                tail = ("论文只会产出 .tex 源文件，不会编译成 PDF" if tool == "latex"
                        else "用到它的环节会失败或被跳过")
                warn(4, sid, "tool_missing", f"这台机器上没有 {tool}：{tail}")
        miss = missing_packages(needs.get("python_extras") or [])
        if miss:
            how = "pip install " + " ".join(miss)
            warn(4, sid, "package_missing", f"缺少 Python 包 {', '.join(miss)}（能力 “{cap}” 用）：相关工具会报错并提示安装；"
                                            f"在 arkit 的安装环境里运行 {how}")

        # ---- group 5: cost and gates
        cost = card.get("cost") or {}
        row["cost"] = {"tokens": cost.get("tokens"), "hours": cost.get("hours"),
                       "basis_zh": cost.get("basis_zh"), "scales_with_zh": cost.get("scales_with_zh")}
        tok, hrs = cost.get("tokens"), cost.get("hours")
        tok = tok if isinstance(tok, list) and len(tok) == 2 else None
        hrs = hrs if isinstance(hrs, list) and len(hrs) == 2 else None
        costs[sid] = {"tokens": tok, "hours": hrs}
        if tok:
            tok_lo, tok_hi = tok_lo + tok[0], tok_hi + tok[1]
        else:
            tok_unknown.append(sid)
        if hrs:
            hr_lo, hr_hi = hr_lo + hrs[0], hr_hi + hrs[1]
        else:
            hr_unknown.append(sid)
        for g in card.get("gates") or []:
            gid = g.get("id")
            gates.append({"step": sid, "cap": cap, "id": gid, "what_zh": g.get("what_zh"),
                          "when_zh": g.get("when_zh"), "auto": _auto_match(auto, plan["plan_id"], sid, cap, gid)})

    # ---- group 4 (plan level): are the CLIs there, looked up the way the engine will start them
    if clis_needed:
        real = tuple(sorted(p for p in clis_needed if p[0] != "mock"))   # mock starts no process: nothing to probe
        if detect is None and real:
            try:
                detect = _default_detect(root, real)
            except Exception as e:
                detect = {}
                warn(4, None, "detect_failed", f"没能探测本机的智能体 CLI（{type(e).__name__}: {e}）")
        for (cli, bin_), users in clis_needed.items():
            if cli == "mock":
                warn(4, None, "mock_cli", f"角色 {', '.join(users[:4])}{' 等' if len(users) > 4 else ''} 用的是 mock：只产出占位内容，不是真实结果")
                continue
            d = detect_lookup(detect, cli, bin_)
            if d.get("timed_out"):
                err(4, None, "cli_timeout", f"智能体 CLI “{cli}”（{d.get('path') or bin_ or '路径未知'}）在探测时限内没有应答"
                                            f"（{len(users)} 个角色要用）；请用户手动启动一次看原因，或在 arkit.toml 里把 bin 指到另一个安装")
            elif not d.get("found"):
                where = f"（arkit.toml 里配置的 bin = {bin_!r} 不存在或不能运行）" if bin_ else ""
                err(4, None, "cli_missing", f"没有找到智能体 CLI “{cli}”{where}（{len(users)} 个角色要用）；运行 arkit doctor 看详情")
            elif d.get("logged_in") is False:
                warn(4, None, "cli_login", f"智能体 CLI “{cli}” 看起来还没有登录；请用户自己启动一次 {cli} 完成登录")

    budget = plan.get("budget") or {}
    cap_tokens = budget.get("tokens_max") or (config.get("budget") or {}).get("tokens_max") or 0
    if cap_tokens and tok_hi > cap_tokens:
        warn(5, None, "budget_low", f"token 预算上限 {cap_tokens:,} 低于估计上限 {int(tok_hi):,}：中途可能在“预算”关口停下来问你")
    blind = [sid for sid in tok_unknown if sid in spends]
    if tok_unknown:
        warn(5, None, "cost_unknown", f"步骤 {', '.join(tok_unknown)} 没有实测的 token 数据"
                                      + ("，总量只统计了其余步骤" if len(tok_unknown) < len(costs) else "，总量未知"))
    if blind and not cap_tokens:
        # an unmeasured step with no cap is an open-ended spend of the user's quota: the plan has to say a limit
        err(5, None, "cost_unknown_no_cap",
            f"步骤 {', '.join(blind)} 没有实测的 token 数据，而计划和 arkit.toml 都没有设 token 上限："
            "请问用户愿意花多少，写进计划的 budget.tokens_max（达到上限时会停下来问用户）")

    autos = [f"{g['step']}.{g['id']}" for g in gates if g["auto"]]
    loose = [str(a) for a in auto if not any(_auto_match([a], plan["plan_id"], g["step"], g["cap"], g["id"]) for g in gates)]
    if auto:
        what = []
        if autos:
            what.append("这些关口不会问用户，会自动选第一个选项：" + "、".join(autos))
        if "*" in auto:
            what.append("写了 \"*\"：各能力在运行中提出的每一个关口都会自动选第一个选项")
        if "budget" in auto:
            what.append("写了 \"budget\"：token 用到上限时不会停下来问，会自动继续（上限等于没有设）")
        rest = [a for a in loose if a not in ("*", "budget")]
        if rest:
            what.append("这些名字对不上能力卡上的关口（运行中若出现同名关口，也会被自动答复）：" + "、".join(rest))
        warn(5, None, "auto_gates", "；".join(what) + "。只有用户明确说过这些地方不用问他，才可以这样写；"
                                    "批准时要加 --allow-auto-gates，并把用户的原话写进 --quote")

    done_steps, used_tokens = _progress(root, plan, project)
    left = [sid for sid in costs if sid not in done_steps]
    remaining = None
    if done_steps and left:
        lt = [costs[sid]["tokens"] for sid in left]
        lh = [costs[sid]["hours"] for sid in left]
        remaining = {"steps": left, "done_steps": [sid for sid in costs if sid in done_steps],
                     "tokens": ([int(sum(t[0] for t in lt if t)), int(sum(t[1] for t in lt if t))]
                                if any(lt) else None),
                     "tokens_unknown_steps": [sid for sid, t in zip(left, lt) if not t],
                     "hours": ([round(sum(h[0] for h in lh if h), 2), round(sum(h[1] for h in lh if h), 2)]
                               if any(lh) else None)}

    result = {
        "plan_id": plan["plan_id"], "plan_file": _rel(plan_file, root), "plan_sha256": sha256_file(plan_file),
        "checked_at": now(), "for_run": for_run, "ok": not errors,
        "goal_zh": plan.get("goal_zh", ""),
        "errors": errors, "warnings": warnings, "todos": todos, "steps": rows,
        "order": _levels_or_empty(plan, errors),
        # None = no step of the plan has a measured figure (never "0-0": that would read as "free")
        "totals": {"tokens": [int(tok_lo), int(tok_hi)] if len(tok_unknown) < len(costs) else None,
                   "tokens_unknown_steps": tok_unknown,
                   "hours": [round(hr_lo, 2), round(hr_hi, 2)] if len(hr_unknown) < len(costs) else None,
                   "hours_unknown_steps": hr_unknown,
                   "tokens_max": cap_tokens, "remaining": remaining, "tokens_used": used_tokens},
        "gates": gates,
        "auto_gates": [str(a) for a in auto],
        # a plan that answers its own gates is never run on the card's "cheap, no approval needed" alone
        "needs_approval": not all_optional or bool(auto),
        "notice_zh": NOTICE_ZH,
    }
    if write:
        _jsave(plan_dir(root, plan["plan_id"]) / "check.json", result)
    return result


def _auto_match(auto: list, plan_id: str, sid: str, cap: str, gid: Any) -> bool:
    """Would the engine answer gate `gid` of this step by itself? Same spellings as engine.Run._auto. A card
    writes a gate that opens once per round as `decisions.r<k>`; the engine then sees `decisions.r1`, ...,
    so for such a gate every entry that starts with its stem counts."""
    gid = str(gid or "")
    templ = "<" in gid
    key = re.sub(r"\.?[^.]*<.*$", "", gid) if templ else gid
    names = (key, f"{sid}.{key}", f"{cap}.{key}", f"{plan_id}.{sid}.{key}")
    for a in map(str, auto):
        if a == "*" or (not templ and a in names) or (templ and any(a.startswith(n + ".") for n in names)):
            return True
    return False


def _progress(root: Path, plan: dict, project: Any) -> tuple[set[str], int | None]:
    """(steps that are finished as the plan now describes them, effective tokens the plan has used so far).
    After an edit only the steps that will actually run again belong in the estimate the user is asked to
    approve. Reads the engine's run state; (empty, None) when the plan never ran."""
    try:
        state = _jload(plan_dir(root, plan["plan_id"]) / "state.json")
        recs = state.get("steps") or {}
        from arkit import engine
    except Exception:
        return set(), None
    by_id = {s.get("id"): s for s in plan.get("steps") or [] if isinstance(s, dict)}
    stale = {sid for sid, s in by_id.items()
             if (recs.get(sid) or {}).get("state") != "done" or recs[sid].get("cap") != s.get("cap")
             or recs[sid].get("sig", engine.step_sig(s)) != engine.step_sig(s)}
    grew = True
    while grew:   # a step that reads from one that runs again runs again too
        grew = False
        for sid, s in by_id.items():
            if sid not in stale and stale & set(step_deps(s)):
                stale.add(sid)
                grew = True
    try:
        used = int(engine.usage_total(project, plan["plan_id"]).get("effective") or 0)
    except Exception:
        used = None
    return set(by_id) - stale, used


def _levels_or_empty(plan: dict, errors: list[dict]) -> list[list[str]]:
    try:
        return levels(plan) if not errors else []
    except Exception:
        return []


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return str(path)


# ----------------------------------------------------------------------------------------------- approval

def approval_path(root: Path, plan_id: str) -> Path:
    return plan_dir(root, plan_id) / "approval.json"


def approve(root: Path, plan_file: Path, quote: str, *, allow_auto_gates: bool = False, **check_kw: Any) -> dict:
    """Record the user's yes: sha256 of the plan file as it is now, and the user's own words.
    A plan that answers gates by itself (`auto_gates`) is recorded only with `allow_auto_gates`: the user must
    have said that those decisions may be taken without asking."""
    if not quote or not quote.strip():
        raise PlanError("--quote 不能为空：这里要原样写下用户同意时说的话")
    res = check(root, plan_file, **check_kw)
    if not res["ok"]:
        raise PlanError(f"计划检查有 {len(res['errors'])} 个错误，不能批准；先运行 arkit plan check 并修好")
    if res.get("auto_gates") and not allow_auto_gates:
        raise PlanError("这个计划的 auto_gates 写了 " + "、".join(res["auto_gates"]) + "：这些关口不会问用户，会自动选第一个选项。"
                        "没有记录批准。要么把 auto_gates 清空（重新 arkit plan check），要么在用户明确说过“这些地方不用问我”之后，"
                        "把他的原话写进 --quote 并加上 --allow-auto-gates")
    rec = {"plan_id": res["plan_id"], "plan_file": res["plan_file"], "sha256": res["plan_sha256"],
           "quote": quote.strip(), "approved_at": now(),
           "totals": res["totals"], "todos_open": len(res["todos"]), "auto_gates": res.get("auto_gates") or []}
    # an approval is a record of what the user said: a later one is added, the earlier ones stay readable
    try:
        old = _jload(approval_path(root, res["plan_id"]))
    except Exception:
        old = None
    history = []
    if isinstance(old, dict) and old.get("sha256"):
        history = [h for h in old.get("history") or [] if isinstance(h, dict)]
        history.append({k: old.get(k) for k in ("sha256", "quote", "approved_at", "auto_gates") if k in old})
    rec["history"] = history
    _jsave(approval_path(root, res["plan_id"]), rec)
    return rec


def approval_state(root: Path, plan_file: Path) -> dict:
    """{"state": "approved" | "none" | "changed", "approval": record or None}."""
    plan = load(plan_file)
    f = approval_path(root, plan["plan_id"])
    if not f.is_file():
        return {"state": "none", "approval": None}
    try:
        rec = _jload(f)
    except Exception:
        return {"state": "none", "approval": None}
    same = rec.get("sha256") == sha256_file(plan_file)
    return {"state": "approved" if same else "changed", "approval": rec}


def require_runnable(root: Path, plan_file: Path, **check_kw: Any) -> dict:
    """The gate in front of `arkit run`: re-check now, then insist on an approval of exactly this file.
    Returns the check result; raises PlanError (Chinese, with what to do) otherwise."""
    res = check(root, plan_file, for_run=True, **check_kw)
    if not res["ok"]:
        lines = "\n".join(f"  - [{e['step'] or '计划'}] {e['msg_zh']}" for e in res["errors"][:12])
        raise PlanError(f"计划没有通过检查（{len(res['errors'])} 个错误），没有启动：\n{lines}")
    if not res["needs_approval"]:
        return res
    st = approval_state(root, plan_file)
    if st["state"] == "none":
        raise PlanError("这个计划还没有得到用户批准，没有启动。先把步骤、花费和关口讲给用户，"
                        "用户同意后运行：arkit plan approve " + res["plan_id"] + " --quote \"<用户的原话>\"")
    if st["state"] == "changed":
        raise PlanError("计划文件在批准之后被改过（sha256 不一致），没有启动。"
                        "请把改动讲给用户，重新运行 arkit plan check 和 arkit plan approve")
    return res


def worker_refusal(root: Path, plan_file: Path) -> str | None:
    """Why the background worker must not execute this plan file, or None. Cheap (no probing): it relies on the
    check `arkit run` stored a moment ago and on the approval record, both bound to the file's sha256."""
    plan = load(plan_file)
    sha = sha256_file(plan_file)
    try:
        res = _jload(plan_dir(root, plan["plan_id"]) / "check.json")
    except Exception:
        res = None
    if not isinstance(res, dict) or res.get("plan_sha256") != sha or not res.get("ok"):
        return "这个计划文件没有通过检查（或检查之后被改过）；请用 arkit run 启动，它会先检查"
    if res.get("needs_approval", True) and approval_state(root, plan_file)["state"] != "approved":
        return "这个计划没有用户批准，或批准之后被改过；先 arkit plan check，再 arkit plan approve"
    return None


# ----------------------------------------------------------------------------------------------- text

def _num(n: float) -> str:
    return f"{n / 1e6:.1f}M" if n >= 1e6 else f"{n / 1e3:.0f}k" if n >= 1e3 else f"{int(n)}"


def render(res: dict, approval: dict | None = None) -> str:
    """The check result in plain Chinese, for the driver agent to relay."""
    L = [f"计划 {res['plan_id']}：{res.get('goal_zh') or '（没有写目标）'}", ""]
    L.append("步骤：")
    for i, s in enumerate(res["steps"], 1):
        c = s.get("cost") or {}
        tok = f"{_num(c['tokens'][0])}–{_num(c['tokens'][1])} token" if isinstance(c.get("tokens"), list) else "token 未实测"
        hrs = f"{c['hours'][0]}–{c['hours'][1]} 小时" if isinstance(c.get("hours"), list) else "时长未实测"
        L.append(f"  {i}. {s['id']}  {s.get('title_zh', s.get('cap'))}（{s.get('cap')}）  约 {tok}，{hrs}")
        for name, info in s["inputs"].items():
            src = f"来自 {info['from']}" if info.get("source") == "from" else info.get("path", "?")
            L.append(f"       输入 {name}: {src}")
        for name, o in s["outputs"].items():
            L.append(f"       产出 {name}: {o['path']}")
    t = res["totals"]

    def span(tok, hrs, tok_unknown=(), hrs_unknown=()) -> str:
        # the notes belong to their own figure: a step may have measured hours and no measured tokens
        a = (f"约 {_num(tok[0])}–{_num(tok[1])} token"
             + (f"（不含没有实测数字的步骤 {', '.join(tok_unknown)}）" if tok_unknown else "")) if tok else "token 未知（没有实测数字）"
        b = (f"{hrs[0]}–{hrs[1]} 小时"
             + (f"（不含没有实测时长的步骤 {', '.join(hrs_unknown)}）" if hrs_unknown else "")) if hrs else "时长未知（没有实测数字）"
        return f"{a}，{b}"

    L += ["", "合计：" + span(t.get("tokens"), t.get("hours"), t.get("tokens_unknown_steps") or (),
                             t.get("hours_unknown_steps") or ())]
    rem = t.get("remaining")
    if rem:
        L.append(f"其中已完成、不会重跑的步骤：{', '.join(rem['done_steps'])}"
                 + (f"（这个计划到现在已用 {t['tokens_used']:,} token）" if t.get("tokens_used") else ""))
        L.append(f"还要跑的步骤：{', '.join(rem['steps'])}，" + span(rem.get("tokens"), rem.get("hours"),
                                                              rem.get("tokens_unknown_steps") or ()))
    if t.get("tokens_max"):
        L.append(f"token 预算上限：{t['tokens_max']:,}（整个计划所有步骤合计，含已经用掉的）")
    if res["gates"]:
        L += ["", "需要你决定的关口（按出现顺序）："]
        for g in res["gates"]:
            L.append(f"  - {g['step']}.{g['id']}：{g.get('what_zh') or ''}"
                     + (f"（{g['when_zh']}）" if g.get("when_zh") else "")
                     + ("  [不问用户，自动选第一个选项]" if g.get("auto") else ""))
    if res["todos"]:
        L += ["", "开始前要你准备的东西："]
        L += [f"  - {x['what_zh']}" for x in res["todos"]]
    if res["warnings"]:
        L += ["", "提醒："]
        L += [f"  - [{w['step'] or '计划'}] {w['msg_zh']}" for w in res["warnings"]]
    if res["errors"]:
        L += ["", f"错误（{len(res['errors'])} 个，必须先修好）："]
        L += [f"  - [{e['step'] or '计划'}] {e['msg_zh']}" for e in res["errors"]]
    L += ["", "注意：" + res["notice_zh"], ""]
    if res["errors"]:
        L.append("结论：未通过检查。")
    elif not res["needs_approval"]:
        L.append("结论：通过检查。这个计划花费很小，可以不经批准直接运行。")
    elif approval and approval.get("state") == "approved":
        a = approval["approval"]
        L.append(f"结论：通过检查，已批准（{a.get('approved_at')}，用户原话：“{a.get('quote')}”）。")
    elif approval and approval.get("state") == "changed":
        L.append("结论：通过检查，但计划在批准之后改过，需要重新批准。")
    else:
        L.append("结论：通过检查，等待用户批准（arkit plan approve <plan> --quote \"...\"）。")
    return "\n".join(L)
