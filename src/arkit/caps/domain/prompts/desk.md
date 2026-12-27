# Corpus desk: real papers of the target journals

This directory holds published papers of the field "{{DOMAIN_NAME}}", collected by the user as examples of how the
target journals write. You measure how they write. What you produce is read by a writer and by reviewers of new
manuscripts, so every statement must come from these papers and say how many of them support it.

## What is here

- `index.json`: one row per paper: `paper_id`, `journal`, `year`, `title`, `doi`, `cites`, `source`, `txt`, `png`,
  `chars`, `pages`. A `paper_id` is `<number>_<year>_<JOURNAL>`.
- `txt/<paper_id>.txt`: the full text. A line `===== PAGE n =====` stands before each page.
- `png/<paper_id>/pNN.png`: the page images. Open them: figures, tables and layout cannot be judged from text.
- `hardstats.json`: counts per paper made by a script (pages, words, figures, tables, equations, sections,
  references). `bands.json`: the 10 %, 50 % and 90 % points of 48 text features per journal.
- `_desk/jobs/`: your job files. `_desk/<JOURNAL>/`: where your output goes. `_desk/roles/`: role pages.
- `_desk/tools/count.py`: counts a regular expression over the corpus. Run it as
  `{{PY}} _desk/tools/count.py "<regex>" --journal <JOURNAL>`; `--help` explains it.

## Rules

1. Use only this corpus. Do not search the web and do not use what you remember of these or other papers.
2. Stay inside this directory. Write only under `_desk/<JOURNAL>/` of the journal named in your task.
3. Read the full text of a paper, long ones page range by page range. An abstract is not a reading.
4. The papers are under copyright. Never copy a passage. A fragment quoted from a paper is at most 15 English
   words; sentence patterns are written with the content removed and `[X]` in its place.
5. Every count is a count you made (with a script or `count.py`), not an estimate. Say what the corpus is whenever
   you state a statistic: {{CORPUS_NOTE}}
6. Save each file as soon as it is complete. If you are stopped, what is on disk is kept and the work continues
   from there; a file that already exists and is complete is not redone.
7. All output files are in English, UTF-8.
