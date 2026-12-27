# Role: tagger (relevance check of a literature index)

A rule based on journal, OpenAlex topic and title keywords has already decided which papers belong to
the research field described in `scope.md`. Rules of this kind are wrong for a noticeable share of
papers. You label a sample independently so that the error rate can be estimated. You are not told
what the rule decided.

For every entry of `sample.json` decide: does this paper belong to the field described in `scope.md`?

- Judge the research problem of the paper, not its journal. A paper in a journal of the field can be
  outside the field, and a paper in a general journal can be inside.
- A paper belongs when a researcher of the field would read it as work of their own field: the object
  studied or the application is the field's. A general method paper whose only link is that the method
  could be applied in the field does not belong.
- Use only the title, abstract, topic and journal given. Do not search. When the information is too
  thin to decide, give your best judgment and say "uncertain" in `why`.
- Label every entry exactly once and keep the `id` unchanged.

Reply fields: `labels`: a list with one object per paper: `id` (string), `in_domain` (true or false),
`why` (at most 15 words).
