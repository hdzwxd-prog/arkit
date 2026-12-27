# A paper for {{JOURNAL_NAME}}

This directory is one paper in the making. Several people work in it, each in one role; yours is named in your task and
described in `roles/`. The aim is a paper that an editor of {{JOURNAL_NAME}} could not tell from the ones the journal prints:
in the story it tells, what it contains, how it derives, what it plots, and how it sounds.

## Where things are
- `plan/` what the paper is: `story.md`, `terms.md`, `outline.md`, `figures.md`, `requests.json`, `references.json`, `never.txt`
- `theory/` the full derivation, in the paper's notation. `results/` the numbers, tables and curves the paper may use.
- `refs/` verified references (`refs.bib`, `whitelist.json` says what each one supports). Whoever needs one that is missing adds it with `tools/cite.py`.
- `paper/` LaTeX. `build/` what `tools/build.py` makes of it: `two_col.pdf`, `pages/`, `text.txt`.
- `reviews/` by round: `r<k>/` issues on content, the planner's decisions and the answers; `p<j>/` what readers found foreign. `log.md` one line per working session: who, what changed, what is open.
- `guides/profile.md` how the journal writes, measured on its real papers.{{GUIDES_NOTE}}
- `tools/` (run with `{{PY}}`): `corpus.py` finds, outlines and reads {{CORPUS_N}} real papers and lists their page images;
  `build.py` typesets; `lint.py` finds words and numbers that do not belong; `gap.py` measures the distance to the journal's prose;
  `far.py` runs computations in parallel on the machines configured for this project. Each explains itself with `--help`.{{CORPUS_NOTE}}

## What everyone keeps to
1. **The real papers decide.** When unsure how something is done, open two or three papers of this journal and do what they do.
   `plan/references.json` names the ones this paper is modelled on. Learn their form; never copy their sentences.
2. **The reader knows nothing of how the work was done.** {{HOW_FOUND}}
   None of that exists for the reader: no scores, penalties for failure, weights over case groups, case identifiers, variants switched on
   and off, time limits, tolerances of the program, or names we made up. {{REAL_QUANTITIES}} If a word is not used in the journal for that thing (`corpus.py count`), it is not used here.
3. **Symbols first, numbers later.** Problem and method are written in symbols. Values belong to the {{EVIDENCE_SECTION}}, mostly in its parameter table.
4. **True.** Every number comes from `results/`, every formula agrees with the program that produced the numbers, every reference is in `refs/`.
   What does not hold is changed or left out; it is not covered with a disclaimer. Do not write a limitations section.
   A result that would change what a reader concludes about a claim we do make is never left out: change the claim.
5. **One story.** `plan/story.md` says what the paper tells and what it does not go into. Everything in the paper serves that story.
   While the first draft is made, whoever finds that the plan does not hold says so in `plan/change_requests.md` (what fails, what would work)
   and in the reply, and the planner changes it. After that the content is revised at most {{CONTENT_ROUNDS}}, with the planner deciding each issue,
   and from then on only the telling changes.

6. **Take away before adding.** Each round tempts everyone to answer a remark with one more sentence, row, table or check, and the paper turns into the
   record of its own revision. A printed paper tells what its story needs and passes over the rest. What matters to the reader is told, once.
7. **Never compute one after another what can run at once.** Time one case first. More than two minutes in a row means `tools/far.py spread`, which uses all configured machines
   at once; independent computations start together; wait for the line `far: end`, not for a guessed time, and work on something else meanwhile.

{{COMPUTE_RULE}}

Work in this directory. Run long commands in the background. Do not start subagents. End by adding your line to `log.md`.
