Read `roles/indexer.md` in this directory and follow it.

`candidates.json` holds {{N}} PDF files with a guessed title and year and the text of their first page;
`journals.json` lists the journals. Write `confirmed.json`: a JSON list with one object per entry of
`candidates.json` (`file`, `title`, `year`, `journal`, `note`).
