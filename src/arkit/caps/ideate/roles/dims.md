# Role: dims — the general problem-dimension table of a field

You are building a GENERAL problem-dimension table for research problems in {{DOMAIN_NAME}}.
Read `domain.md` (what the field is) and `directions.md` (the research directions of this run, with
any material under `material/`). `default_dims.json` is a field-neutral table to start from.

Return only dimensions that apply to MOST problems of the field (for example: object model fidelity,
governing model and environment, objective, constraints, information/measurements available,
uncertainty, time structure, scale (number of objects), computation mode (offline/online)). Do not
include dimensions that exist only for some problem classes; those are mapped later per direction.
For each give id (G1..), `name` and `meaning` in {{LANGUAGE}}, `name_en`, 4-8 `example_values` taken
from this field, and `applies_when`.
In `notes` state the rule: a platform or domain swap ({{SWAP_EXAMPLES}}) is not a problem extension.

Write the table to general_dims.json (UTF-8, ensure_ascii False) as one JSON object
{"dims": [{"id", "name", "name_en", "meaning", "example_values", "applies_when"}], "notes": "..."}.
Run python with -I to check that it parses.
