"""Is a paper inside the field? One rule, kept in one place (the source had drifting copies of it).

Rule (as in the source index):
  primary topic in `core_topics`                                   -> in  ("core_topic")
  journal kind "domain" and primary topic in `broad_topics`         -> in  ("broad_topic")
  keyword in the title, for a journal of kind "general"
      (or for any journal when the pack lists no topics at all)     -> in  ("keyword")
  journal kind "domain" and the pack lists neither topics nor keywords -> in ("journal")
  otherwise                                                        -> out
The source measured that this kind of tagging is wrong for roughly one or two papers in ten; the
capability can estimate the rate on a sample (see cap.py, "audit").
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

DEFAULT = {"core_topics": [], "broad_topics": [], "keywords": [], "exclude_keywords": [], "keywords_in": "title"}
_SPLIT = re.compile(r"[,，;；、|]")


def keywords_from_md(text: str) -> list[str]:
    """`Keywords: a, b` / `关键词：a、b` on one line, or a heading with that name followed by a list."""
    m = re.search(r"(?im)^[ \t>*-]*\**(?:keywords?|关键词)\**[ \t]*[:：][ \t]*\**[ \t]*(\S.*)$", text)
    if m:
        items = _SPLIT.split(m.group(1))
    else:
        m = re.search(r"(?ims)^#+[ \t]*(?:keywords?|关键词)[^\n]*\n(.*?)(?=^#|\Z)", text)
        if not m:
            return []
        items = [x for line in m.group(1).splitlines() for x in _SPLIT.split(re.sub(r"^[ \t]*[-*+][ \t]*", "", line))]
    return [k for k in (re.sub(r"[`*]", "", x).strip(" \t.。") for x in items) if k]


def load_rule(domain: Path, params: dict | None = None) -> dict:
    rule = dict(DEFAULT)
    p = Path(domain) / "lit.json"
    if p.is_file():
        rule.update({k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items() if v is not None})
    md = Path(domain) / "domain.md"
    if not rule["keywords"] and md.is_file():
        rule["keywords"] = keywords_from_md(md.read_text(encoding="utf-8", errors="replace"))
    if (params or {}).get("keywords"):
        rule["keywords"] = list(params["keywords"])
    for k in ("core_topics", "broad_topics"):
        rule[k] = [str(t).rstrip("/").rsplit("/", 1)[-1] for t in rule[k]]
    return rule


def _regex(words: list[str]):
    if not words:
        return None
    alts = []
    for w in sorted({w.strip().lower() for w in words if w.strip()}, key=len, reverse=True):
        e = re.escape(w)
        # a plural of an ASCII keyword still counts ("satellite" matches "satellites")
        alts.append(e + ("(?:s|es)?" if re.search(r"[a-z]$", w) else ""))
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(alts) + r")(?![a-z0-9])")


def tagger(rule: dict) -> Callable[[dict, str], tuple[bool, str]]:
    core, broad = set(rule["core_topics"]), set(rule["broad_topics"])
    kw, ex = _regex(rule["keywords"]), _regex(rule["exclude_keywords"])
    with_abstract = rule.get("keywords_in") == "title+abstract"

    def tag(rec: dict, kind: str) -> tuple[bool, str]:
        text = (rec.get("title") or "").lower()
        if with_abstract:
            text += " " + (rec.get("abstract") or "").lower()
        if ex and ex.search(text):
            return False, "excluded"
        t = rec.get("topic_id") or ""
        if t in core:
            return True, "core_topic"
        if kind != "general" and t in broad:
            return True, "broad_topic"
        if kw and (kind == "general" or not (core or broad)):
            return (True, "keyword") if kw.search(text) else (False, "none")
        if kind != "general" and not (core or broad or kw):
            return True, "journal"
        return False, "none"

    return tag
