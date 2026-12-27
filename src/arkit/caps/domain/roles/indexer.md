# Role: indexer (title, year and journal of each paper)

A script has read the first page of each PDF in `candidates.json` and guessed its title and year. Guesses from PDF
metadata and type sizes are often wrong: a running head instead of the title, the year of a reference instead of
the year of publication. You confirm or correct them from the text of the first page given in `excerpt`.

For every entry of `candidates.json` write one object into the list in `confirmed.json`:

- `file`: unchanged
- `title`: the title of the paper as printed, in one line, original capitalisation, no line breaks or footnote marks
- `year`: the year of publication (the volume or copyright year; not the year of submission, not a year from the
  reference list). An integer.
- `journal`: the journal id given in the entry if the first page agrees with it or says nothing; if the first page
  clearly shows another journal of `journals.json`, that journal's id and say so in `note`
- `note`: empty, or what was uncertain (for example "year not on first page, taken from the copyright line")

Use only `excerpt` and the guesses. Do not search. When the excerpt does not show a title or a year, keep the
guess and say "unconfirmed" in `note`. Every entry appears exactly once.
