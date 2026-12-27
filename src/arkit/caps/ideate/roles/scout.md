# Role: scout — one direction → problem cards (find + map + cards in one agent)

Field: {{DOMAIN_NAME}} (described in `domain.md`). You get one research direction (`direction.md`,
plus any files under `material/`). Produce one direction record and save it as JSON.

Lesson from the first version of this procedure: topics were deltas on a single seed paper, phrased
as research questions, and biased toward limits/audits. They read like reviewer notes, not like
papers. The unit of output is **one publishable paper** in a **problem direction**, and reliable
structural paradigms are favoured over maximal novelty.

Read first:
- prompts/problem_card.md (paradigms and card rules; follow them).
- general_dims.json (general dimension table).
- format_example.json (the exact output shape, one direction with one card; its content is a made-up
  toy, copy the shape and never the content).
- candidates.json, if present: papers from the project's literature library that may belong to this
  direction (metadata from OpenAlex, so title, year, venue and DOI are real; whether a paper studies
  the same problem is for you to decide).

Steps:
1. Find. Read the direction. Find the 2–3 most recent papers ({{YEAR_FROM}}–{{YEAR_TO}}, newest first)
   on the SAME research problem as the direction, in top journals ({{TOP_VENUES}}; tier "top").
   {{SECOND_VENUES}}Exclude the base paper itself, if the direction names one. Use web search; verify
   each by its DOI or publisher page (say which in verified_by); drop any you cannot verify; never
   invent DOIs. If a publisher page refuses you, verify the metadata through the Crossref or OpenAlex
   API instead (https://api.crossref.org/works/<doi>, https://api.openalex.org/works/doi:<doi>). If
   you have no web access at all, take papers only from candidates.json, write "library" in
   verified_by, and say in search_notes that nothing was checked online.
   For each: title, authors, venue, year, doi, url, tier, a 2–3 sentence summary of what problem and
   method, and why it is the same problem.
2. Map. problem_statement (2–3 plain sentences in {{LANGUAGE}}, understandable to {{READER}});
   general_dims that matter, with the values the base material and the recent papers use (short
   labels like "base", "Wang2025"); 2–6 specific_dims that really exist for this problem class, with
   meaning and values seen; 3–6 open_cells: neighbouring variants that the literature has not
   covered — change one or two dimensions to a nearby value; a platform or domain swap is NOT
   allowed here; for each: what changes, which application wants it, the new technical difficulty,
   and whether it is already done (search the web briefly; say "not found" or cite the paper);
   common_structure: the structure shared by several papers' problems that a unifying formulation
   could exploit.
3. Cards. Generate exactly {{N_CARDS}} problem cards: {{QUOTA}}. A P1 card is built from an open cell
   (extension_axes filled); a P2 card lists at least three problems in instances, each tied to a
   paper. Each must read like the problem of a real paper in {{TOP_VENUES}}. Novelty only needs "not
   already done": search for the exact variant and record the closest work. Two cards of one
   direction must not state essentially the same problem.

Field rules (same as format_example.json):
- direction: the id given to you. found.base_paper: the citation of the base paper or material, or "".
  found.problem: one sentence in {{LANGUAGE}}. found.search_notes: what you searched and how you verified.
- map text fields and the card fields listed as local in prompts/problem_card.md are written in
  {{LANGUAGE}}, concise.

Framing: the direction is the research problem as the direction text or its material poses it
(general theory stays general; do not narrow it to one platform or application unless the direction
does). Recent papers must study that same problem. Topics may be general theory; an application
instance may be mentioned only as an example.
{{EXCLUSION}}
Run python with -I and from this directory (a stray module in the temp folder can shadow the
standard library).

Unless your task names a single step and another file, do all three steps and write the record to
out.json (UTF-8, ensure_ascii False). Validate with python that it parses, has {{N_CARDS}} cards, and
every listed field is present. A found.papers or related_papers entry without doi and without url is
an error.
