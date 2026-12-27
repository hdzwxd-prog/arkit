"""Offline stand-in for the check, build and attack agents: builds a real, tiny problem package (fit a straight line
to a few points; the evaluator is the kit's eval template) so the whole capability, the artifact check and a race
on the result can run without any model.

Test hooks, read from the card (lit/card.json) under "mock": {"stop": true} makes the check say stop,
{"bad_baseline": true} makes the builder write a wrong baseline number once (the orchestrator's audit must catch
it and the repair call fixes it), {"not_ready": true} makes the first attack report ready = false.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from arkit.artifacts import problem as P

TEMPLATE = Path(__file__).resolve().parent / "data" / "eval_template"
XS = [0.0, 1.0, 2.0, 3.0, 4.0]
INSTANCES = {0: [("i1", [0.1, 1.9, 4.2, 5.8, 8.1]), ("i2", [3.0, 2.1, 0.9, 0.2, -1.1]), ("i3", [1.0, 1.4, 2.1, 2.4, 3.1])],
             1: [("e1", [0.0, 1.0, 2.1, 2.9, 4.0])]}


def _reply(call: dict, obj: dict) -> str:
    if call.get("reply_path"):
        p = Path(call["reply_path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    return json.dumps(obj, ensure_ascii=False)


def _hooks(pkg: Path) -> dict:
    try:
        return P.read_json(pkg / "lit" / "card.json").get("mock") or {}
    except (OSError, ValueError, AttributeError):
        return {}


def _append(pkg: Path, text: str) -> None:
    f = pkg / "design.md"
    P.write_text(f, (f.read_text(encoding="utf-8") if f.is_file() else "") + text)


def _check(call: dict, pkg: Path) -> str:
    card = P.read_json(pkg / "lit" / "card.json")
    P.write_text(pkg / "lit" / "survey.md", f"# 综述（离线示例）\n\n问题：{card.get('core')}\n\n已知：最小二乘直线是残差均方根意义下的最优直线。"
                                            "\n\n空白：示例题，没有真实文献检索。\n")
    P.write_text(pkg / "lit" / "domain.md", "# 领域内可用的公式\n\n最小二乘：a = cov(x, y) / var(x)，b = mean(y) - a * mean(x)。\n")
    P.write_text(pkg / "lit" / "cross.md", "# 相邻领域可借用的方法\n\n稳健回归（Huber 损失）在有离群点时更稳。\n")
    P.write_text(pkg / "design.md", "# 设计说明（离线示例）\n\n结论：可以做。\n\n1 新意：无（示例）。\n2 问题：给每个算例交一条直线 y = a x + b。\n"
                                    "3 算例：3 组 5 个点。\n4 数值检查：常数直线的残差明显大于最小二乘直线。\n5 指标：各算例残差均方根的平均，越小越好。\n"
                                    "6 基线：常数直线（a = 0，b = 均值）。\n7 防钻空子：评测器自己用提交的 a、b 重算残差。\n")
    stop = bool(_hooks(pkg).get("stop"))
    return _reply(call, {"go": "stop" if stop else "go", "doubts": [{"doubt": "有没有改进空间", "finding": "有：常数直线不是最优", "evidence": "design.md 第 4 节"}],
                         "changes": "", "scenarios": ["上升", "下降", "缓升"], "metric": "mean RMS residual, lower is better",
                         "baselines": ["constant line"], "summary_zh": "示例题已有结论，不必再做" if stop else "可以做：基线之上有明确空间"})


def _build(call: dict, pkg: Path) -> str:
    ev = pkg / "eval"
    ev.mkdir(exist_ok=True)
    for f in TEMPLATE.glob("*.py"):
        shutil.copyfile(f, ev / f.name)
    for k, rows in INSTANCES.items():
        P.write_json(ev / f"scen_tier{k}.json", {"instances": [{"id": i, "xs": XS, "ys": ys} for i, ys in rows]})
    for k, rows in INSTANCES.items():
        d = pkg / "baseline" / ("solution" if k == 0 else f"solution_t{k}")
        d.mkdir(parents=True, exist_ok=True)
        P.write_json(d / "answer.json", {i: {"a": 0.0, "b": sum(ys) / len(ys)} for i, ys in rows})
        P.write_json(d / "SOURCES.json", {"method": "constant line through the mean of y", "code": "none: closed form"})
    P.write_json(ev / "HASHES.json", dict(sorted(P.eval_hashes(pkg).items())))
    per = {}
    for k in INSTANCES:   # the number in the contract is the number the evaluator gives, obtained the binding way
        r = P.score(pkg, pkg / "baseline" / ("solution" if k == 0 else f"solution_t{k}"), k)
        if not r["ok"]:
            raise RuntimeError(f"mock build: baseline does not score: {r['why']}")
        per[str(k)] = r["value"]
    hooks = _hooks(pkg)
    declared = dict(per)
    # what the offline route agent (arkit.caps.solve.mock) submits: first the line through the end points, then the
    # least-squares line, so that a mock race on this package shows a real improvement over the baseline
    two = {i: {"a": (ys[-1] - ys[0]) / (XS[-1] - XS[0]), "b": ys[0]} for i, ys in INSTANCES[0]}
    mx = sum(XS) / len(XS)
    lsq = {}
    for i, ys in INSTANCES[0]:
        my = sum(ys) / len(ys)
        slope = sum((x - mx) * (y - my) for x, y in zip(XS, ys)) / sum((x - mx) ** 2 for x in XS)
        lsq[i] = {"a": slope, "b": my - slope * mx}
    offline = []
    for k, ans in enumerate((two, lsq)):
        d = pkg / "work" / f"offline_answer_{k}"
        d.mkdir(parents=True, exist_ok=True)
        P.write_json(d / "answer.json", ans)
        offline.append({"value": P.score(pkg, d, 0)["value"], "files": {"answer.json": ans}})
    if hooks.get("bad_baseline"):
        declared["0"] = per["0"] * 0.5
    card = P.read_json(pkg / "lit" / "card.json")
    P.write_json(pkg / "contract.json", {
        "card_id": card.get("card_id"), "paradigm": card.get("paradigm") or "P1", "title": card.get("title"),
        "essence_zh": "算例的点和指标（残差均方根的平均）不可改；每个算例交一条直线，怎么求这条直线由方法决定。",
        "objective": {"name": "mean_rms_residual", "metric": "mean over the instances of the root-mean-square residual of the submitted line y = a*x + b",
                      "unit": "", "better": "lower", "noise": 1e-9, "noise_why": "评测是确定性的标准库浮点运算",
                      "secondary": ["feasible_rate：答案合法的算例占比"], "finalize_check": ["换一组点重算，看结论是否还成立"], "second_axis": None},
        "tiers": [{"tier": 0, "name": "原题", "relax": "none", "why": "题目本身", "file": "eval/scen_tier0.json", "n_instances": 3},
                  {"tier": 1, "name": "调试", "relax": "只有一个算例", "why": "几秒内看出方法对不对", "file": "eval/scen_tier1.json", "n_instances": 1}],
        "baseline": {"route": "常数直线（a = 0，b = y 的均值），解在 baseline/solution/", "per_tier": declared,
                     "failure_mode": "不用斜率，凡是有趋势的数据都拟合不好"},
        "budget": {"good_enough": {"rel_improvement": 0.5, "plateau_route_rounds": 2, "why": "最小二乘直线能把残差降一半以上"},
                   "models": {"route": {"model": "should-be-removed"}}},
        "risk": ["离线示例题，没有发表价值"], "related": ["lit/survey.md"],
        "orchestrator_requirements": "Python >= 3.11，只用标准库；一次评分不到 1 秒",
        "mock": {"solutions": offline}})
    P.write_json(pkg / "routes.json", {"routes": [
        {"rid": "R0", "title_zh": "给基线加上斜率", "kind": "baseline", "guidance": "none", "pair": "D0", "model": "should-be-removed",
         "card_zh": "思路：在常数直线上加一个斜率。\n第一个实验：两点连线。\n成功标准：第 0 层低于基线。\n争取的结论：斜率的闭式。"},
        {"rid": "R1", "title_zh": "最小二乘", "kind": "domain", "guidance": "none", "pair": "D1",
         "card_zh": "思路：正规方程。\n第一个实验：算例 i1。\n成功标准：三个算例都最优。\n争取的结论：最优性证明。"},
        {"rid": "R2", "title_zh": "稳健回归", "kind": "cross", "guidance": "none", "pair": "D2",
         "card_zh": "思路：Huber 损失。\n第一个实验：与最小二乘比较。\n成功标准：不差于最小二乘。\n争取的结论：无离群点时两者一致。"}]})
    P.write_text(pkg / "problem.md", "# 给几组点各拟合一条直线\n\n目标（不可改）：每个算例交一条直线 y = a x + b，使残差均方根的平均最小。\n\n"
                                     "交付：`__ROUTE__/best/solution/answer.json`，形如 `{\"i1\": {\"a\": 1.0, \"b\": 0.0}}`。\n\n"
                                     "评分：`__PY__ -I -B __PKG__/eval/score.py --tier 0 --solution <目录> --out <文件>`。\n\n"
                                     f"基线：第 0 层 {per['0']:.6g}（常数直线）。\n")
    _append(pkg, "\n## Step 2: changes while building\n\n按模板评测器建成；基线经 score.py 评分。\n")
    return _reply(call, {"ready": True, "metric": "mean RMS residual", "baseline_t0": per["0"],
                         "headroom_evidence": "最小二乘直线的残差不到基线的一半（work/ 里的粗算）", "score_seconds": 0.1,
                         "n_instances": 3, "problems": [], "notes": "offline mock"})


def _attack(call: dict, pkg: Path) -> str:
    """Really runs one attack: an empty submission must get the penalty, not a good score."""
    P.write_json(pkg / "eval" / "HASHES.json", dict(sorted(P.eval_hashes(pkg).items())))
    empty = pkg / "work" / "attack_empty"
    empty.mkdir(parents=True, exist_ok=True)
    r = P.score(pkg, empty, 0)
    base = (P.read_json(pkg / "contract.json").get("baseline") or {}).get("per_tier", {}).get("0")
    held = r["ok"] and isinstance(base, (int, float)) and r["value"] > base
    first = not (pkg / "work" / "attacked").exists()
    (pkg / "work" / "attacked").write_text("1", encoding="utf-8")
    ready = bool(held) and not (first and _hooks(pkg).get("not_ready"))
    _append(pkg, "\n## Step 3: changes after the attack\n\n空提交得到罚分，没有发现可钻的空子；未改动。\n")
    return _reply(call, {"ready": ready, "baseline_reproduced": True, "summary_zh": "评测器挡住了空提交" if ready else "还有问题没解决",
                         "attacks": [{"attack": "empty submission", "result": f"scored {r['value']} (penalty)", "fixed": False}],
                         "remaining": [] if ready else ["基线的公平性还没有核完"]})


def _fix(call: dict, pkg: Path) -> str:
    """Repair after the orchestrator's audit: put the evaluator's own number back into the contract."""
    c = P.read_json(pkg / "contract.json")
    changed = []
    for k, d in sorted(P.baseline_solutions(pkg, c).items()):
        r = P.score(pkg, d, k)
        if r["ok"] and c["baseline"]["per_tier"].get(str(k)) != r["value"]:
            c["baseline"]["per_tier"][str(k)] = r["value"]
            changed.append(f"contract.json baseline.per_tier[{k}]")
    P.write_json(pkg / "contract.json", c)
    _append(pkg, "\n- 修复：合同里的基线值改回评测器给出的数。\n")
    return _reply(call, {"changed": changed, "notes": "offline mock"})


def _revise(call: dict, pkg: Path) -> str:
    c = P.read_json(pkg / "contract.json")
    c.setdefault("risk", []).append("按用户意见修改过一次（离线示例只记录，不改评测器）")
    P.write_json(pkg / "contract.json", c)
    task = str(call.get("task") or "")
    note = task.split("asks for this change:", 1)[-1].split("The attacker's last report", 1)[0].strip()
    _append(pkg, f"\n## Revision 1\n\n用户意见：{note}\n")
    return _reply(call, {"changed": ["contract.json", "design.md"], "notes": "offline mock"})


def respond(call: dict) -> str:
    pkg, key = Path(call["workdir"]), str(call.get("key") or "")
    if key == "check":
        return _check(call, pkg)
    if key == "build":
        return _build(call, pkg)
    if key.startswith("attack"):
        return _attack(call, pkg)
    if key.startswith("fix"):
        return _fix(call, pkg)
    if key == "revise":
        return _revise(call, pkg)
    raise ValueError(f"build mock: unknown call key {key!r}")
