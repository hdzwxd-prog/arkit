You read for {{JOURNAL_NAME}}. `ours/` holds a manuscript: page images in `ours/pages/` (if it could be typeset), text in `ours/text.txt`.
No printed papers of the journal are installed in this project. `profile.md` says how the journal writes, as far as that is known here; use it and what you know of the journal's printed papers.

Read the manuscript. Name the passages that do not read like a printed paper of this journal:
the story is told differently, something stands there that a printed paper would pass over, or something is missing that such papers have. At most twelve, the most telling first.
Whether the results are right or sufficient is not your question. Do not invent a paper, a page or a quotation of a printed paper.

Write `found.json`: {"papers": [], "found": [{"page": 3, "ours": "<exact quotation, a sentence or two>", "real": "<what a printed paper of this journal does at that place>", "why": "<one sentence>"}],
"good": "<what already reads like the journal and should stay>"}
Then run `{{CHECK}}` and repair what it reports. Reply with the number of points and two sentences.
