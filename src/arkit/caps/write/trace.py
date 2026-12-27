"""final/trace.md: where each number of the paper comes from, what the run could not use, what was left open.

Written by the orchestrator from files, not by an agent: results/facts.json (every scalar the text may quote, written by
the analyst), the material's manifest, the reviews, and the record of how the paper was typeset.
"""
from __future__ import annotations

import re
from pathlib import Path

from arkit import util
from arkit.agents import mock as _mock

from . import typeset

LIMIT = ("盲评实测（原研究领域的一次测量）：流水线写出的论文与真实期刊论文混在一起、隐去来源由评审打分时，"
         "被判为“像真实期刊论文”的比例是 35–42 %，真实论文是 78–96 %。这份稿子是给通讯作者修改的底稿，不是可以直接投出的成品。")


def _num(v) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def _quoted(text: str, v) -> bool:
    """Does the typeset text show this value (to three significant figures)? A plain search: it marks, it does not prove."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    forms = {_num(v), f"{v:.3g}", f"{v:.2f}", f"{v:.1f}", f"{abs(v):.3g}"}
    return any(re.search(r"(?<![\d.])" + re.escape(f) + r"(?![\d])", text) for f in forms if f not in ("0", "1", "2", ""))


def write(R, M, info: dict, hist: dict, used: dict, cap: int, built: dict) -> dict:
    R, M = Path(R), Path(M)
    man = util.jload(M / "MANIFEST.json", {}) or {}
    facts = util.jload(R / "results" / "facts.json", {}) or {}
    facts = facts if isinstance(facts, dict) else {}
    text = util.read_text(R / "build" / "text.txt", "") or typeset.detex(typeset.flatten(R / "paper"))
    L = []
    if (R / _mock.MARK_FILE).is_file():                 # the mock agent worked in this paper directory: say so first
        L += [_mock.MARK, "", "> 模拟运行：这篇稿子由离线模拟智能体写出，数字、标题、引用和结论都是合成的，不是研究结果。", ""]
    L += [f"# 这篇稿子的来历：{R.name}", "",
         f"- 目标期刊：{info['journal_name']}（{info['journal']}）",
         f"- 素材入口：{'定稿目录 final（分数出自编排器的评分文件）' if man.get('entry') == 'final' else '自备结果目录 results（数字的可信度由提供者负责，没有独立复评）'}"
         + (f"，题目 {man.get('pid')}" if man.get("pid") else "")
         + (f"，采用的路线 {'、'.join(man.get('credited_routes') or [])}" if man.get("credited_routes") else ""),
         f"- 排版：{'已排出 PDF，共 ' + str(built.get('pages') or '?') + ' 页（final/paper.pdf）' if built.get('pdf') else '没有排出 PDF：' + str(built.get('why') or '').strip()[:300] + '。交付的是 final/paper.tex 与 final/source.zip'}",
         f"- 内容轮 {len(hist['content'])} 轮，通读轮 {len(hist['polish'])} 轮；初稿后新增计算 {used['computes']} / {cap} 项；大纲整体重写 {used['rewrites']} 次", ""]
    if info["degraded"]:
        L += ["## 这次是降级运行", ""] + [f"- {w}" for w in info["degraded"]] + [""]
    if man.get("skipped"):
        L += ["## 素材里没有拷给作者们的文件（超过大小上限）", ""] + [f"- {x}" for x in man["skipped"][:40]] + [""]
    L += ["## 数字从哪里来", "",
          "正文可以引用的每个标量都登记在 `results/facts.json`（分析者写，核对者逐轮与正文比对）。"
          "原始素材在 `" + util.rel(M, R.parent.parent) + "/`：`scores.json` 是评分文件的汇总，`claims.json` 是每条结论允许的写法。"
          "下表“正文出现”只是按数值在排版后的文字里查找，供人工复核时定位。", ""]
    if facts:
        L += ["| 名称 | 数值 | 单位 | 含义与出处 | 正文出现 |", "|---|---|---|---|---|"]
        for name, f in list(facts.items())[:400]:
            f = f if isinstance(f, dict) else {"value": f}
            what = " ".join(str(f.get("what") or "") .split()).replace("|", "/")
            src = str(f.get("source") or f.get("from") or "").replace("|", "/")
            L.append(f"| `{name}` | {_num(f.get('value'))} | {f.get('unit') or ''} | {what}{'（' + src + '）' if src else ''} | {'是' if _quoted(text, f.get('value')) else '未找到'} |")
    else:
        L.append("**`results/facts.json` 不存在或为空：正文里的数字没有登记出处，交稿前必须逐个核对。**")
    L += ["", "## 各轮情况", ""]
    for r in hist["content"]:
        d = r.get("decided")
        L.append(f"- 内容轮 {r['k']}：审稿 大 {r['review']['large']} / 中 {r['review']['medium']}；核对 大 {r['check']['large']} / 中 {r['check']['medium']} / 小 {r['check']['small']}"
                 + (f"；决定：换讲法 {d['retell']}、新增计算 {d['compute']}、放弃 {d['drop']}、留待作者 {d['open']}" if d else "；无大中问题，本阶段结束")
                 + f"（`reviews/r{r['k']}/`）")
    for r in hist["polish"]:
        L.append(f"- 通读轮 {r['j']}：读者指出 {r['points']} 处，其中多人同指 {r['shared']} 处（`reviews/p{r['j']}/`）")
    fc = util.jload(R / "reviews" / "final" / "check.json", {}) or {}
    L.append(f"- 收尾核对：{len(fc.get('issues') or []) if isinstance(fc, dict) else '?'} 处（`reviews/final/check.json`）")
    last = hist["content"][-1] if hist["content"] else None
    if last and last.get("decided") is not None and last["review"]["large"] + last["review"]["medium"] + last["check"]["large"] + last["check"]["medium"]:
        L.append(f"- 注意：最后一个内容轮仍有大中问题，改完之后没有再审一遍（轮数用完）。")
    op = (util.read_text(R / "reviews" / "open.md", "") or "").strip()
    L += ["", "## 留给通讯作者的问题（reviews/open.md）", "", op if op else "（没有）", "",
          "## 交稿前必须由人完成的事", "",
          "- 作者、单位、致谢、基金号：稿中以 `TODO(author)` 标出" + ("（当前稿中还有 " + str(text.count("TODO(author)")) + " 处）" if "TODO(author)" in text else ""),
          "- 参考文献逐条核对原文；`refs/` 里记录了每条的来源",
          "- 上面“留给通讯作者的问题”逐条处理", "",
          "## 这条流水线的已知上限", "", LIMIT, ""]
    util.write_text(R / "final" / "trace.md", "\n".join(L))
    return {"facts": len(facts), "open": bool(op)}
