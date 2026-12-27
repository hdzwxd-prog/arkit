# arkit file formats — index

Every file arkit reads or writes, where it lives, who writes it, and where its full description is.
All paths are relative to the project root. All JSON is UTF-8; writers replace files atomically.
`arkit check <kind> <path>` validates any artifact; `arkit kinds` lists the kinds.

Who may write what:

| Area | Written by | The driver agent (the one talking to the user) may |
|---|---|---|
| `arkit.toml`, `notes/`, `plans/`, `cards/` (hand-written cards), `domain/domain.md`, `domain/journals.json`, `domain/exemplars/` | the user and the driver agent | read and write |
| `problems/`, `runs/`, `papers/`, `repro/`, `library/`, `domain/corpus/`, `domain/profiles/`, `domain/kb/` | capabilities | read only; change them by running a capability |
| `.arkit/` | arkit | read only; change it through `arkit` commands |

## 1. Project configuration — `arkit.toml`

Tables: `[project]` (name, language), `[agents.<profile>]` (cli = `claude` | `codex` | `agy` | `mock`,
bin, max_parallel, `[agents.<profile>.tiers]` mapping `strong` / `standard` / `cheap` to
`{model, effort}`), `[roles]` (`default` and `"<cap>.<role>"` → profile name), `[access]` (`max` =
`read` | `write` | `full`), `[compute]`, `[budget]` (`tokens_max`, 0 = none), `[env]` (names of environment
variables, never values). A profile named after a CLI works without being declared.
Full text with comments: SPEC.md section 4 and the file `arkit init` writes.

## 2. Capability card — `src/arkit/caps/<id>/card.json`

What a capability is, for the driver agent and for the plan check. Read with `arkit caps` /
`arkit caps <id> --json`; never edited in a project.

| Field | Meaning |
|---|---|
| `id`, `title_zh`, `title_en` | identity; `id` matches `^[a-z][a-z0-9_]*$` |
| `does_zh`, `cannot_zh`, `preconditions_zh` | what it does, what it cannot do, what must hold before use |
| `inputs` | `[{name, kind, required, desc_zh}]` |
| `outputs` | `[{name, kind, path, desc_zh}]`; `path` may hold placeholders (below) |
| `params` | `[{name, type, default?, required?, choices?, desc_zh}]`; type is `int`, `float`, `str`, `bool`, `list` or `dict` |
| `gates` | `[{id, what_zh, when_zh}]`: where the run stops for the user |
| `roles` | `[{role, tier, access, what_zh}]`: the worker agents it starts |
| `cost` | `{tokens: [lo, hi] or null, hours: [lo, hi] or null, basis_zh, scales_with_zh}`; `null` = never measured |
| `needs` | `{python_extras: [], tools: [], network, agent_access}` |
| `resumable` | whether an interrupted step continues from where it stopped |
| `approval` | optional; `"optional"` marks a capability cheap enough to run without the user's recorded yes |

Output path placeholders `{...}` are filled, in this order of precedence (later wins), from: ids derived
from the inputs (`card` → `{card_id}` = file stem; `problem`, `race` → `{pid}` = directory name; `final`
→ `{pid}` = parent directory name; `paper` → `{name}`; `repro` → `{paper_id}`), each input's own name,
`{step}`, `{plan}`, then the step's `params` (declared defaults included). A placeholder with no value is a
plan error. Values used in paths may contain only letters, digits, `_`, `.`, `-`.

Per-capability documents: [caps/domain.md](caps/domain.md), [caps/lit.md](caps/lit.md),
[caps/ideate.md](caps/ideate.md), [caps/build.md](caps/build.md), [caps/solve.md](caps/solve.md),
[caps/finalize.md](caps/finalize.md), [caps/write.md](caps/write.md), [caps/repro.md](caps/repro.md).
Each describes the files inside its own artifact. (A capability without a document there is described by
its card and by the docstring of `src/arkit/caps/<id>/cap.py`.)

## 3. Artifact kinds

| kind | path | minimal content | details |
|---|---|---|---|
| `domain` | `domain/` | `domain.md`, `journals.json` | section 5 |
| `domain_built` | `domain/` | + `corpus/index.json`, `profiles/<J>/profile.md` | caps/domain.md |
| `library` | `library/` | `papers.jsonl` | caps/lit.md |
| `card` | `cards/<card_id>.json` | idea card | section 4 |
| `problem` | `problems/<pid>/` | `contract.json`, `routes.json`, `problem.md`, `eval/score.py`, `eval/HASHES.json` | caps/build.md |
| `race` | `runs/<pid>/` | `state.json`, `routes/<rid>/…`, `scores/` | caps/solve.md |
| `final` | `runs/<pid>/final/` | `summary.json`, `handoff.md`, `scores/` | section 6, caps/finalize.md |
| `paper` | `papers/<name>/` | `final/paper.pdf` (or `paper.tex` + `BUILD_SKIPPED`), `final/trace.md`, `state.json` | caps/write.md |
| `repro` | `repro/<paper_id>/` | `target.md`, `result.json`, `grade.json`, `README.md` | caps/repro.md |
| `kb` | `domain/kb/` | `INDEX.md`, `cards/*.md` | caps/repro.md |
| `results` | any directory of the user's own results | `README.md` (at least 200 characters: what was done, what each file is) and at least one other file; files over 5 MB are not read | caps/write.md |

An input of kind `domain` also accepts a `domain_built` output.

## 4. Idea card — `cards/<card_id>.json` (kind `card`)

Written by `ideate`, or by hand (the driver agent may write one from what the user says).

```json
{"card_id": "c1", "title": "一句话标题", "core": "要回答的核心问题：给定什么、求什么、怎样算更好"}
```

Required: `card_id` (letters, digits, `_`, `.`, `-`; equals the file stem), `title`, `core`. Optional:

| Field | Meaning |
|---|---|
| `why` | why the question is worth answering |
| `adjustable` | list of settings that may be relaxed or changed without changing the question |
| `baseline_route` | one existing way to solve it, to start from |
| `related_papers` | `[{title, year, venue, doi?}]`; only papers that were checked to exist |
| `paradigm` | the kind of paper aimed at (for example improvement over a baseline, new problem) |
| `direction` | the research direction the card came from |

A card states the question, never the method.

## 5. Domain pack — `domain/`

| File | Written by | Content |
|---|---|---|
| `domain.md` | user / driver agent | the field in the user's words: questions the skeleton asks, answered |
| `journals.json` | user / driver agent | `[{id, name, family, issn?, openalex_source?}]`; `family` is a LaTeX template family (`article`, `aiaa`, `elsevier`, `ieee`) |
| `exemplars/<journal id>/*.pdf` | user | published papers of that journal, for style measurement; never leave the machine |
| `corpus/`, `profiles/<journal id>/` | `domain` capability | caps/domain.md |
| `kb/` | `repro` | knowledge cards harvested from reproductions |
| `templates/`, `lib/` | user, optional | journal templates and domain code that override the built-in ones |

## 6. Final summary — `runs/<pid>/final/summary.json`

One schema, filled by program (never by an agent):

```json
{"pid": "", "title": "", "paradigm": "",
 "primary": {"name": "", "better": "lower|higher", "unit": ""},
 "baseline": {"per_tier": {"0": 0.0}},
 "routes": [{"rid": "", "engine": "", "tier": 0, "value": 0.0, "rounds": 0, "stop": ""}],
 "best": {"rid": "", "tier": 0, "value": 0.0, "improvement_rel": 0.0},
 "claims": [{"id": "", "statement": "", "level": "", "status": "", "verdict": ""}],
 "verdict": "", "open_issues": []}
```

Scores are `scores/score_t<tier>_<rid>.json` and `scores/score_t<tier>_baseline.json`, written by the
orchestrator's own re-scoring; in `final/scores/` a file is either a verbatim copy of the race's file or the
finalizer's own re-score (`_orch.rescored_by = "finalize"`); files not used are kept in `scores/rejected/`.

## 7. Plan — `plans/<plan_id>.json`

Written by the driver agent. The file name must equal the `plan_id`.

```json
{"plan_id": "p1", "goal_zh": "用户想要什么（一两句）",
 "steps": [
   {"id": "s1", "cap": "build", "inputs": {"card": {"path": "cards/c1.json"}}, "params": {"pid": "p001"}},
   {"id": "s2", "cap": "solve", "inputs": {"problem": {"from": "s1.problem"}}}],
 "budget": {"tokens_max": 20000000},
 "auto_gates": []}
```

| Field | Meaning |
|---|---|
| `plan_id`, step `id` | letters, digits, `_`, `.`, `-`; step ids unique |
| `cap` | a capability id from `arkit caps` |
| `inputs.<name>` | one source: `{"path": "<relative path>"}` (exists now), `{"from": "<earlier step id>.<output name>"}`, or `{"user": "<what the user will put there>", "path": "<relative path>"}` (may be missing at check time: reported as a to-do; must exist at run time). `{"user": "<relative path>"}` alone is accepted as a short form |
| `params` | values for the card's params and for output path placeholders |
| `budget.tokens_max` | optional cap; reaching it opens the `budget` gate |
| `auto_gates` | gate ids (`<gate>`, `<step>.<gate>` or `<cap>.<gate>`; `*` = every gate a capability opens) answered with their first option without asking; the token limit's own gate only by its name `budget`. Only on the user's explicit wish: the check warns, and approval needs `--allow-auto-gates` |

Steps run in dependency order; a step depends on the steps its `from` inputs name.

## 8. Engine state — `.arkit/`

| File | Content |
|---|---|
| `plans/<plan_id>/check.json` | result of `arkit plan check` (section 8.1) |
| `plans/<plan_id>/approval.json` | the user's yes (section 8.2) |
| `plans/<plan_id>/state.json` | `{plan_id, status, t0, t1, pid, steps: {<step>: {cap, state, t0, t1, error?, paused_on?, blocked_by?, summary?, outputs?}}}`; `status` is `running`, `paused`, `failed`, `done` or `stopped`; step `state` is `pending`, `running`, `paused`, `failed` or `done` (a pending step that cannot start names the failed step in `blocked_by`) |
| `plans/<plan_id>/steps/<step>/state.json` | the step's memo: `{cap, plan, step, keys: {<key>: {st, kind, result}}, notes, usage, agent_calls, last_log}`. A key that is `done` is not redone on resume |
| `plans/<plan_id>/steps/<step>/run.log`, `agents/` | the step's log and, per agent call, `<name>.prompt.md`, `<name>.events.jsonl`, `<name>.call.json` |
| `plans/<plan_id>/worker.json` | the background process: `{plan, state, pid, start, t, t1, foreground}` |
| `gates/<plan>.<step>.<key>.json` | a decision for the user (section 8.3) |
| `holds/<cli>.json` | a CLI that hit its usage limit: `{cli, profile, t, until, until_text, why, plan, step, key, notice_zh}`; work for that CLI waits until `until` |
| `usage.jsonl` | one line per agent call: `{t, plan, step, cap, role, key, cli, model, status, seconds, input, cache_create, cache_read, output, cost_usd}` (`cost_usd` is null when the CLI does not report it) |
| `logs/<plan_id>.log`, `logs/<plan_id>.worker.log` | plan log and the background worker's console output |
| `cache/detect.json` | the last probe of the agent CLIs, reused for five minutes by `plan check`; one entry per CLI, plus one `<cli>\|<bin>` entry per profile that sets `bin` |

Read these through `arkit status --json`, `arkit next --json`, `arkit usage --json` rather than directly;
the commands are the stable interface.

### 8.1 `check.json`

```json
{"plan_id": "p1", "plan_file": "plans/p1.json", "plan_sha256": "…", "checked_at": "…", "for_run": false,
 "ok": true, "goal_zh": "…",
 "errors":   [{"group": 1, "step": "s1", "code": "cap_unknown", "msg_zh": "…"}],
 "warnings": [{"group": 4, "step": null, "code": "tool_missing", "msg_zh": "…"}],
 "todos":    [{"step": "s1", "input": "card", "kind": "card", "path": "cards/c1.json", "what_zh": "…"}],
 "steps":    [{"id": "s1", "cap": "build", "title_zh": "…", "depends_on": [], "inputs": {}, "outputs": {},
               "params": {}, "roles": [{"role": "", "profile": "", "cli": "", "tier": "", "access": ""}],
               "cost": {"tokens": [0, 0], "hours": [0, 0], "basis_zh": "", "scales_with_zh": ""}}],
 "order": [["s1"], ["s2"]],
 "totals": {"tokens": [0, 0], "tokens_unknown_steps": [], "hours": [0, 0], "hours_unknown_steps": [],
            "tokens_max": 0, "tokens_used": null,
            "remaining": {"steps": ["s2"], "done_steps": ["s1"], "tokens": [0, 0], "tokens_unknown_steps": [],
                          "hours": [0, 0]}},
 "gates": [{"step": "s1", "cap": "build", "id": "contract", "what_zh": "…", "when_zh": "…", "auto": false}],
 "auto_gates": [],
 "needs_approval": true, "notice_zh": "…"}
```

`group` is the check group: 1 structure, 2 input files, 3 parameters and the capability's own check,
4 agents, access and tools, 5 cost. `ok` is false when there is any error. `needs_approval` is false only
when every step's card says `"approval": "optional"` and `auto_gates` is empty. Totals leave out steps whose
cost was never measured and name them in `*_unknown_steps`; `totals.tokens` (or `hours`) is `null` when no
step has a measured figure. A plan in which a step on a real agent CLI has no measured token cost must set a
token limit (`budget.tokens_max` in the plan or in `arkit.toml`), else the check fails with
`cost_unknown_no_cap`. `totals.remaining` is `null` unless the plan has run before: then it names the steps
that are finished as the plan now describes them (`done_steps`) and sums the estimate over the others only;
`tokens_used` is what the plan has spent so far. `auto_gates` repeats the plan's list: when it is not empty
the check warns (`auto_gates`) and `arkit plan approve` needs `--allow-auto-gates`.

### 8.2 `approval.json`

```json
{"plan_id": "p1", "plan_file": "plans/p1.json", "sha256": "<of the plan file when approved>",
 "quote": "<the user's own words>", "approved_at": "…", "totals": {}, "todos_open": 0, "auto_gates": [],
 "history": [{"sha256": "…", "quote": "<an earlier yes>", "approved_at": "…"}]}
```

`todos_open` is the number of user-supplied files still missing at that moment. `history` holds every earlier
approval of this plan id, oldest first: approving again adds to it and never erases what the user said before.

`arkit run` refuses a plan whose file no longer has this hash. Changing a plan means checking and asking
the user again.

### 8.3 Gate

```json
{"id": "p1.s1.contract", "plan": "p1", "step": "s1", "key": "contract", "status": "pending",
 "title": "…", "question": "…", "options": ["approve", "revise", "stop"],
 "files": ["problems/p001/contract.json"], "detail": "…", "t_open": "…",
 "choice": null, "note": null, "t_decided": null, "auto": false}
```

`status` is `pending` or `decided`. Answer with `arkit decide <id> <option> [--note "…"]`; the option is
one of `options` (or its 1-based number). The first option is the one `auto_gates` takes.

## 9. Worker replies

Worker agents answer through a reply file named in their prompt (JSON, validated against a schema by the
engine), not through their console output. The contract is SPEC.md sections 5 and 6; prompts and schemas
live beside each capability in `src/arkit/caps/<id>/`.
