Review the manuscript in this directory for {{JOURNAL_NAME}} (round {{K}}), following CLAUDE.md.

{{PREV}}Write `issues.json`, one object:

{"references": [{"paper_id", "why"}],
 "previous": [{"id", "status": "fixed|partly|open", "evidence": "<what the manuscript says now>"}],
 "issues": [{
   "id": "R{{K}}-01", "size": "large|medium|small",
   "needs": "plan|compute|derivation|figure|text|layout|citation",
   "title": "<one line>",
   "where": ["<every place it occurs, not just the first>"],
   "ours": "<short exact quote, or what the figure shows>",
   "real": [{"paper_id", "page", "quote_or_figure"}],
   "change": "<what to do, concretely enough to act on>"}],
 "strengths": ["<what already reads like the journal and must survive the revision>"],
 "ready": true|false,
 "summary": "<5 sentences at most: the two or three things that matter most>"}

`needs` is the earliest thing that has to change: `plan` when the story, structure, case design or metric is wrong;
`compute` when a {{EVIDENCE_WORD}} or curve is missing; `derivation` when mathematics is missing or skips; otherwise the last four.
Report large and medium issues only: wording, format and single places are dealt with after you. `ready` is true if there is none. One issue per cause.
An earlier large or medium issue that is still open or only partly settled is listed again under `issues`, with a new id and the old one named in its title.
The authors can tell it differently, leave something out, or in a few cases compute something new; say which you think is enough.
Put verbatim text inside “ ” and name the figure, table or page when you describe one. Quotes must be exact: a script looks them up in the manuscript and in the cited real paper and rejects the file otherwise.
Then run `{{PY}} tools/evidence.py` and repair what it reports. Finish with the summary as your reply.
