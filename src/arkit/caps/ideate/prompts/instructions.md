# Ideation workspace ({{DOMAIN_NAME}})

This directory is the workspace of one step of topic selection. Everything you need is here; write
only inside this directory.

- `domain.md` describes the research field. `roles/<role>.md` is your role; `prompts/` holds the card
  rules. Read your role file before you start.
- Files you write are JSON in UTF-8 (ensure_ascii False). Reader-facing text is written in
  {{LANGUAGE}}; JSON keys, enum values and the English fields named in the rules stay English.
- Never invent a paper, a DOI or a number. A paper counts only when you opened its DOI or publisher
  page, or found it through the Crossref or OpenAlex API, in this session; say how in `verified_by`.
  What you could not verify is either left out or kept with an empty `verified_by`.
- Not finding related work does not prove that a problem is new; say what you searched.
- Run python with -I and from this directory.
