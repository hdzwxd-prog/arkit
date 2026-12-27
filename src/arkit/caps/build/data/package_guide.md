# Problem package: layout, contract and evaluator rules

A problem package is everything a race of agent routes needs and trusts: the unchangeable essence of the problem,
one metric a program computes, a baseline, route cards, and a frozen evaluator. The orchestrator re-scores every
route's submission itself with the evaluator; self-reported numbers are never used. So the evaluator is the most
important file of the package.

## 1. Layout

```
contract.json          the contract (the orchestrator's trusted copy; it adds ids, budget and package_sha256)
problem.md             problem statement, at most 6 KB; every route reads it every round
routes.json            route cards
design.md              step 1 design note + what steps 2 and 3 changed (hand-over file; not shipped to routes)
lit/card.json          the idea card (input)
lit/survey.md          at most 5 KB, shared by all routes
lit/domain.md          at most 11 KB, usable formulas and methods of the field
lit/cross.md           at most 11 KB, usable methods of neighbouring fields
eval/score.py          entry point of the frozen evaluator
eval/_common.py        standard library only: hashing (copy it unchanged from work/kit/eval_template/)
eval/make_hashes.py    regenerates eval/HASHES.json (copy it unchanged)
eval/<model code>.py   the evaluator's own model
eval/scen_tier<K>.json instances of tier K
eval/make_*.py         scripts that generate the instances and the baseline
eval/HASHES.json       sha256 of every file under eval/
baseline/solution/     the baseline's solution for the first tier, in exactly the format a route submits,
                       with SOURCES.json beside the solution files (method, code, per-instance notes)
baseline/solution_t<K>/  the same for another tier K, when there is one
work/                  scratch; not shipped, not hashed
```

Everything the score depends on (code, instances, constants) lives under eval/. `work/kit/eval_template/` holds a
complete small evaluator (`score.py`, `_common.py`, `make_hashes.py`) to start from.

## 2. contract.json

```json
{"card_id": "...", "paradigm": "P1", "title": "...",
 "essence_zh": "what may not be changed, and what the method may decide (project language)",
 "objective": {"metric": "complete definition of the primary metric in words", "name": "short name", "unit": "",
               "better": "lower", "noise": 0.002, "noise_why": "how the threshold was measured",
               "score_cmd": "__PY__ -I -B __PKG__/eval/score.py --tier {tier} --solution {sol} --out {out}",
               "evaluator": "what the evaluator computes and from which files",
               "secondary": ["feasible_rate: ...", "..."],
               "finalize_check": ["what must be re-done at the end, e.g. re-draw the instances with a new seed"],
               "second_axis": null},
 "tiers": [{"tier": 0, "name": "original problem", "relax": "none", "why": "...", "file": "eval/scen_tier0.json", "n_instances": 12},
           {"tier": 1, "name": "...", "relax": "what is relaxed", "why": "why this relaxation is allowed", "file": "...", "n_instances": 4}],
 "baseline": {"route": "the old method and where its code is", "per_tier": {"0": 0.778},
              "solution": {"0": "baseline/solution"},
              "failure_mode": "how and why it fails on the new variant",
              "alternatives": {"<other method>": {"per_tier": {"0": 0.31}, "why": "..."}},
              "reference_bar": {"binding": false, "what": "rough witness that a better score is reachable", "per_tier": {"0": 0.2}}},
 "budget": {"good_enough": {"rel_improvement": 0.3, "plateau_route_rounds": 6, "why": "..."}},
 "risk": ["..."], "related": ["..."],
 "orchestrator_requirements": "libraries and time the evaluator needs on the judge machine"}
```

- `objective.better` is `lower` or `higher`. `objective.noise` is the threshold below which a difference means
  nothing; measure it (other seeds, other machines) and say how in `noise_why`.
- `baseline.per_tier` holds numbers obtained through `score.py` on the files in `baseline/`; the orchestrator
  re-scores them and refuses the package when they differ by more than the noise.
- Do not write budget numbers other than `budget.good_enough`, and no model names anywhere: the orchestrator fills
  `pid`, the budget and `package_sha256`.

## 3. Tiers

- Tier 0 is the original problem. A higher tier is a relaxation listed in the contract in advance, each with
  `relax` and `why`. One easier tier for debugging is often useful.
- A route may move between the listed tiers without approval, but records every move. A relaxation that is not in
  the contract is not scored.
- A result on tier k is compared only with the baseline on tier k.

## 4. Evaluator rules (`eval/score.py`)

Command: `python -I -B eval/score.py --tier K --solution DIR --out FILE`

Output JSON (the fields the orchestrator reads):

```json
{"primary": {"name": "...", "value": 0.789, "better": "lower"}, "tier": 0,
 "isolation": "I", "hash_ok": true,
 "secondary": {"feasible_rate": 1.0},
 "per_instance": [], "input_errors": {}, "wall_seconds": 1.2}
```

- Hash gate first: `eval/HASHES.json` against the files, before any third-party import. On a mismatch write
  `hash_ok=false`, `primary.value=null` and exit with code 2. A score counts only with `hash_ok == true` and
  `isolation == "I"`.
- File mode only: the evaluator reads data files from DIR, never imports or executes anything a route wrote, and
  recomputes everything itself from the submitted data with its own model.
- A missing, malformed or infeasible case gets a fixed penalty worse than any feasible one. NaN, infinities,
  huge files, symbolic links and wrong shapes are malformed. The run still ends with a number.
- Modules under eval/ are imported from `.py` source only (see `_guard_imports` in the template); byte code and
  extension modules under eval/ make the package invalid.
- Deterministic (fixed seeds), one thread per process, within the time limit given in your task.
- No answer may be readable from the package: reference solutions and witnesses stay in work/, outside the package.

## 5. routes.json

```json
{"routes": [{"rid": "R0", "title_zh": "...", "kind": "baseline", "guidance": "none", "pair": "D0", "tier": "strong",
             "card_zh": "idea ...\nfirst experiment: ...\nsuccess criterion: ...\nconclusion to aim for: ..."}]}
```

- `kind` is `baseline` (improve the old method), `domain` (a method of the field) or `cross` (a method carried
  over from a neighbouring field). The directions must be genuinely different.
- `card_zh` has four parts: the idea, the first experiment, the success criterion, and the theorem or closed form
  the route should try to obtain. `title_zh` and `card_zh` are written in the project language.
- `tier` is a model tier (`strong`, `standard` or `cheap`), never a model name. Routes that share a `pair` label
  carry the same card and differ only in tier or engine.

## 6. problem.md

Fixed order: goal (the essence, not changeable) → model → deliverable (exact format of the solution files and the
rules they are checked by) → tiers → scoring (command and metric) → baseline (value per tier) → re-scoring
environment (libraries available, time limit). Use the placeholders `__PKG__` (package directory), `__PY__`
(python), `__ROUTE__` (the route's directory); the orchestrator replaces them. Conclusions first, no internal code
names beyond the ids.

## 7. design.md

Conclusion / 1 what is new / 2 the exact problem / 3 scenarios and data sources / 4 numerical checks (with paths) /
5 metric / 6 baselines / 7 why the metric cannot be gamed / 8 validation plan / 9 remaining risks; then
"Step 2: changes while building" and "Step 3: changes after the attack" are appended.
