You read for {{JOURNAL_NAME}}. `ours/` holds a manuscript: page images in `ours/pages/`, text in `ours/text.txt`.
Printed papers, most of them from this journal: {{IDS}}. `{{PY}} tools/corpus.py show <id>` gives the outline and the page images of one, `read <id>` its text.
Choose the three nearest to the manuscript in subject and kind of contribution, at least two of them from this journal.

Read those three first, completely and with their pages, then the manuscript. Name the passages of the manuscript that do not read like the printed ones:
the story is told differently, something stands there that they would pass over, or something is missing that all three have. At most twelve, the most telling first.
Whether the results are right or sufficient is not your question.

Write `found.json`: {"papers": ["<the three ids>"], "found": [{"page": 3, "ours": "<exact quotation, a sentence or two>", "real": "<paper id, page: what it does at that place>", "why": "<one sentence>"}],
"good": "<what already reads like the journal and should stay>"}
Then run `{{CHECK}}` and repair what it reports. Reply with the number of points and two sentences.
