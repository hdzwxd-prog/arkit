{{COMMON}}

You wrote {{FIN}}/summary.json and the orchestrator rejected it:
{{PROBLEMS}}

The fields pid, paradigm, primary, baseline, routes, best and verdict are filled by the orchestrator from its own score files ({{RUN}}/scores/) and state.json; you may not change them, add or remove routes, or add top-level keys. Put exactly the values named above back, leave your title, claims and open_issues as they are, and keep the file valid JSON. If you changed a number because you believe the orchestrator's value is wrong, restore it anyway and describe the disagreement in open_issues. If handoff.md quotes one of the changed numbers, correct it there too.
