# Problem card

A topic is a research PROBLEM, not a method. Ideation fixes only the core of the problem; how to
solve it belongs to the later solving stage. Leave room: a solution may simplify the suggested
settings if it states the resulting limitation.

The topic only needs to be **not already done** (check the related papers and search). It does not
need to be surprising. A clean, natural extension or a solid unifying formulation is a good topic.

Paradigms (all problem-level):
- P1 问题定义延拓 (problem-definition extension): move one or two problem dimensions to an uncovered
  neighbouring value. Do not use a fixed list of axes. First map the problem's own important
  dimensions (the direction's dimension map: general dimensions that apply to this problem plus
  dimensions specific to this problem class, each with the values the literature already covers).
  Then move one or two dimensions to a neighbouring value that the literature has not covered,
  e.g. one object → several objects, planar → 3D, full information → partial information, fixed →
  free end time, when those dimensions exist in this problem. State `from → to` for each dimension.
  Required: an application wants the new variant, and it creates a **new technical difficulty**
  (state it). Reject if the old results carry over with only notation changes. **Changing the
  platform or domain ({{SWAP_EXAMPLES}}) is not an extension.**
- P2 一类问题的统一表述 (unifying formulation for a problem class): a common formulation that covers at
  least three published problems as special cases, and the condition under which it applies.
- P5 保证要求升级 (guarantee upgrade): the problem demands a stronger guarantee than existing work gives
  (finite/fixed time, exact, global, robust, certified), with the reason it matters.
- P6 机理与极限 (mechanism or limit): explain a mechanism or establish a fundamental performance limit
  of the problem class.
- P7 评价与基准 (evaluation and benchmark): an evaluation protocol, benchmark set or metric the
  direction lacks.

Fields. `title` and `core` are English; every other free-text field is written in {{LANGUAGE}} and kept
short (a limit of N characters is meant for Chinese; in a language written with spaces use about N/2 words).
- title: English, problem-phrased, ~8–14 words, no colon, no question, no method name
  (not "via <a named method>", not "based on ...").
- title_local: the title in {{LANGUAGE}}, same rule.
- paradigm: one of P1 P2 P5 P6 P7; paradigm_name its name as written above.
- core (English, one paragraph of one to three sentences) and core_local (≤80 chars, {{LANGUAGE}}): the
  part that must not change — the object, the new element that makes this a new problem (new
  dimension value, requirement or phenomenon), and what counts as solved.
- adjustable: 2–5 items {aspect, suggested}: model fidelity, constraint set, information
  assumptions, scale, etc. These are suggested settings, open to simplification. Never put a
  method element here (no named technique, tool or algorithm choice);
  methods go only into baseline_route.
- extension_axes: P1 only, [{axis, from, to}] each side ≤20 chars; otherwise [].
- instances: P2 only, the covered problems with citations, ≤40 chars each; otherwise [].
- why (≤60 chars): why it is worth doing, who needs it.
- difficulty (≤60 chars): why existing problem settings or results do not carry over.
- closest_diff (≤60 chars): form "the closest is X (author/year), which studied A; this problem B",
  about the problem definition.
- baseline_route (≤80 chars): an existing technical route that can already attack the problem
  (the standard method of the closest work). It is one route to try later, not the required method.
- related_papers: [{title, year, venue, doi, url, relation, verified_by}] verifiable papers only.
  `doi` (bare, like 10.xxxx/yyy) or `url` must be one you opened or looked up through an API in this
  session; `verified_by` says how ("DOI page", "Crossref API", "OpenAlex API", "library" for an entry
  of candidates.json). A paper you only remember and could not find is left out. If a paper is
  essential and you could not verify it, keep it with `verified_by` set to "" — it will be shown to
  the user as unverified. Never invent a DOI.
- evidence (≤60 chars, may be empty): numbers or findings from the supplied material that support the
  need. Findings from reproducing a paper may be used only here, never as the topic itself.
- risk (≤60 chars): the most likely reason it fails or is already done.

Attack each draft before you keep it: "old results carry over directly"; "extension has no
application"; "unifying formulation is just a union of special cases"; "needs data or hardware we
cannot have".
