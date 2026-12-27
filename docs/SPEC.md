# arkit — interface specification (v0.1)

arkit ("AutoResearch Kit") is the domain-neutral, agent-neutral extraction of GNCharness. It turns a research
question in a computable field into a checked result and a journal-style paper, by orchestrating headless agent CLIs
(Claude Code, Codex, Antigravity). No model is trained; every LLM use is inference with an off-the-shelf model.

This file is binding for every module. Where a source report and this file disagree, this file wins.

## 1. Three layers

| Layer | What | Where |
|---|---|---|
| core | orchestration, file contracts, checkers, agent adapters | `kit/src/arkit/` (shipped) |
| domain pack | journals, exemplar papers, writing profiles, optional knowledge base and code library | `<project>/domain/` (user fills; `kit/domains/gnc/` is the example) |
| local config | which agent CLI, model tiers, compute, budgets | `<project>/arkit.toml` |

Hard rules for core code:
- Python >= 3.11, **standard library only** for `arkit.util`, `config`, `schema`, `agents`, `engine`, `plan`, `cli`,
  `artifacts`, `compute`. Optional third-party imports (PyMuPDF, numpy, matplotlib, ...) only inside capability tools,
  imported lazily, with a clear message naming the pip extra when missing.
- Cross-platform: Windows, Linux, macOS. No `msvcrt`/`fcntl` without a guarded fallback. All subprocess calls use
  argv lists, bytes in/out decoded as utf-8 with `errors="replace"`, `CREATE_NO_WINDOW` on Windows.
- Nothing machine-specific: no absolute paths, host names, bucket names, account names, `~/.claude/skills` imports.
- No secrets in files. Keys come from environment variables named in `arkit.toml`.
- Every file write that is state is atomic (`util.jsave`: tmp + fsync + replace, retry on PermissionError).
- User-facing text (README, capability cards, gate questions, status output) is Chinese first with English ids.
  Prompts and role files for worker agents are English (copied from the source where they exist), with
  `{{PLACEHOLDER}}` slots filled from the domain pack. Worker agents are told to write reader-facing notes in the
  project language (`arkit.toml [project] language`).

## 2. Repository layout (`kit/`)

```
kit/
  README.md  INSTALL.md  AGENTS.md  CLAUDE.md  GEMINI.md  pyproject.toml  LICENSE-NOTE.md
  src/arkit/
    __init__.py  __main__.py  cli.py  util.py  config.py  schema.py  plan.py
    agents/     base.py claude.py codex.py agy.py mock.py __init__.py
    engine/     __init__.py run.py stage.py bg.py
    artifacts/  __init__.py  <kind>.py ...
    caps/       __init__.py  <cap_id>/{card.json, cap.py, mock.py, roles/, prompts/, tools/, data/}
    compute/    __init__.py jobs.py cli.py rule.md
    latex/      build.py templates/<family>/ ...
    project/    guide.md arkit.toml.tmpl domain_skeleton/ ...
    examples/   toy domain, toy card, toy problem package
  domains/gnc/  example domain pack (no copyrighted text or PDFs)
  docs/         SPEC.md  FORMATS.md  caps/<cap_id>.md
  tests/
  tools/make_zip.py
```

## 3. Project layout (created by `arkit init <dir>`)

```
<project>/
  AGENTS.md CLAUDE.md GEMINI.md   identical driver guide (rendered from arkit/project/guide.md)
  arkit.toml
  notes/brief.md                  what the user said they want (the driver agent keeps it)
  domain/      domain.md  journals.json  exemplars/<JOURNAL>/*.pdf  corpus/  profiles/<JOURNAL>/  templates/  kb/  lib/
  library/     papers.jsonl  pdf/                       (kind: library)
  cards/<card_id>.json                                  (kind: card)
  problems/<pid>/   contract.json routes.json problem.md eval/ lit/   (kind: problem)
  runs/<pid>/       state.json routes/<rid>/ tokens.jsonl ...         (kind: race)
  runs/<pid>/final/ summary.json handoff.md scores/ ...               (kind: final)
  papers/<name>/    plan/ theory/ results/ paper/ build/ reviews/ final/paper.pdf   (kind: paper)
  repro/<paper_id>/ target.md result.json grade.json lessons.json code/ out/         (kind: repro)
  plans/<plan_id>.json
  .arkit/      plans/<plan_id>/{check.json, approval.json, state.json, steps/<step_id>/...}  gates/  usage.jsonl  logs/
```

## 4. `arkit.toml`

```toml
[project]
name = "demo"
language = "zh"            # language of notes written for the user

[agents.claude]            # a profile; the table name is the profile name
cli = "claude"             # claude | codex | agy | mock
bin = ""                   # empty = auto-detect
max_parallel = 3
[agents.claude.tiers]      # tier -> model and effort; a tier may be omitted (falls back to standard)
strong   = { model = "opus",   effort = "high" }
standard = { model = "sonnet", effort = "medium" }
cheap    = { model = "haiku",  effort = "low" }

[agents.codex]
cli = "codex"
max_parallel = 2
[agents.codex.tiers]
strong = { model = "", effort = "high" }     # empty model = the account default

[roles]                    # which profile does which role; keys are "<cap>.<role>" or "default"
default = "claude"
# "write.reviewer" = "codex"

[access]
max = "full"               # highest access any worker may get: read | write | full

[compute]
backend = "local"          # local | ssh (plugin)
workers = 0                # 0 = cores - 2

[budget]
tokens_max = 0             # 0 = no cap beyond the plan's own

[env]                      # names of environment variables the kit may read (never values)
openalex_mailto = "ARKIT_MAILTO"
```

`arkit.config.load(project_root) -> dict` returns this merged over defaults. `arkit.config.find_project(start) -> Path`
walks up to the directory holding `arkit.toml`.

## 5. Agent adapter (`arkit.agents`)

```python
def run_agent(profile: dict, workdir: Path, prompt: str, *, name: str, tier: str = "standard",
              access: str = "full",        # read | write | full  (full = edit + shell + network, no prompts)
              session: str | None = None,  # None = new session; "<id>" = resume
              images: Sequence[str] = (),  # paths relative to workdir
              timeout_s: int = 6 * 3600, env: dict | None = None,
              log_dir: Path | None = None) -> AgentResult
```
`AgentResult` is a dict:
```json
{"status": "ok", "text": "final message", "session": "id or null",
 "usage": {"input": 0, "cache_create": 0, "cache_read": 0, "output": 0, "cost_usd": null},
 "detail": "short reason or last error line", "returncode": 0, "seconds": 0.0,
 "log": "path of the raw event log", "cli": "codex", "model": "...", "reached_model": true}
```
Status values (terminal): `ok`, `refused`, `quota`, `transient`, `too_large`, `no_session`, `auth`, `denied`,
`timeout`, `killed`, `budget`, `error`. Detection rules and the exact command lines per CLI are in
`kit_notes/agents.md` sections 6 and 8; follow them.

- The prompt is always saved to `<log_dir>/<name>.prompt.md`; claude and codex get it on stdin, agy gets a one-line
  "Read the UTF-8 file ... and carry out the task in it." argv.
- The adapter never relies on an auto-loaded instruction file; orchestrators write the same text to `CLAUDE.md`,
  `AGENTS.md` and `GEMINI.md` in the workdir and the prompt names the file to read.
- `arkit.agents.detect() -> dict` reports for each CLI: found, path, version, logged-in (best effort, no model call).
- `arkit.agents.selftest(profile) -> AgentResult` makes one tiny real call ("Reply with the JSON object {\"ok\": true}").
- `mock` CLI: no process is started. It imports `arkit.caps.<cap>.mock` and calls
  `respond(call: dict) -> str | None` with `{"cap", "role", "key", "workdir", "task", "prompt", "schema", "reply_path"}`;
  the function writes the files a real agent would write (minimal but valid) and returns the final text.
  The engine passes cap/role/key to the adapter through `env` keys `ARKIT_CAP`, `ARKIT_ROLE`, `ARKIT_KEY`,
  `ARKIT_REPLY`.

## 6. Engine (`arkit.engine`)

```python
class Paused(Exception): ...      # a gate is pending or a hold is on; the run exits cleanly and can be resumed
class StepFailed(Exception): ...  # a step failed after its tries

class Run:
    project: Project          # .root: Path, .config: dict, .domain: Path, .language: str
    cap: str                  # capability id
    dir: Path                 # this step's run directory (.arkit/plans/<plan>/steps/<step>/); state.json lives here
    inputs: dict[str, Path]   # resolved input artifacts by name
    params: dict              # card defaults overlaid with the plan's params
    outputs: dict[str, Path]  # where each declared output must be written

    def step(self, key: str, fn: Callable[[], Any]) -> Any
        # memoized by key in state.json (result must be JSON-serializable). On resume a finished key returns its
        # stored result without calling fn. Keys are unique within a run.
    def agent(self, key: str, role: str, task: str, *, workdir: Path, schema: dict | None = None,
              need: Sequence[str] = (), tier: str | None = None, access: str | None = None, tries: int = 2,
              timeout_s: int | None = None, images: Sequence[str] = (), session: str | None = None,
              profile: str | None = None) -> dict
        # memoized by key. Resolves the profile from [roles] ("<cap>.<role>" then default), tier/access from the
        # card's role entry unless overridden. Builds the prompt:
        #   task + reply protocol. (The capability composes the role preamble itself; see 6.1.)
        # Reply protocol (appended by the engine when schema is given): "When you are done, write your reply as one
        # JSON object to the file <reply_path> (UTF-8) with exactly these fields: ...". The engine reads that file,
        # falls back to the last JSON object in the final text, validates with arkit.schema.validate; on a mismatch
        # or missing `need` files it sends one follow-up turn (resume if the CLI gave a session, else fresh) naming
        # what is missing. Returns the reply dict (schema) or {"text": ...} plus "_usage", "_status", "_session".
        # Retry policy by status (arkit.engine.stage): transient -> back-off and retry without counting;
        # quota -> hold this CLI, write a hold notice, raise Paused; refused/auth/denied -> StepFailed at once;
        # others count as a try.
    def parallel(self, thunks: Sequence[Callable[[], Any]], *, max_workers: int | None = None) -> list
        # threads; waits for all; if any raised, re-raises the first after the others finished (Paused wins).
    def gate(self, key: str, *, title: str, question: str, options: Sequence[str], files: Sequence[str] = (),
             detail: str = "") -> str
        # first call: writes .arkit/gates/<plan>.<step>.<key>.json {status: "pending", ...} and raises Paused.
        # after `arkit decide`, the same call returns the chosen option. Gates listed in plan `auto_gates` return
        # their first option without pausing (used by selftest); such a plan is approved only with
        # `arkit plan approve --allow-auto-gates`, and `*` does not cover the budget gate (only the name `budget`).
    def sh(self, key: str, argv: Sequence[str], *, cwd: Path, timeout_s: int = 3600, check: bool = True) -> dict
        # memoized deterministic tool call: {"rc", "out"}.
    def log(self, msg: str) -> None        # run log + one line in status
    def note(self, **kv) -> None           # free fields shown by `arkit status` (phase, round, best score ...)
    def usage(self) -> dict                # totals so far for this run
```
Token budget: effective tokens = input + cache_create + 0.1 * cache_read + output. When the plan's `budget.tokens_max`
is exceeded the engine opens a gate "budget" (continue / stop).

### 6.1 Capability module contract (`arkit/caps/<id>/`)

- `card.json` — the capability card (section 7).
- `cap.py` — `def run(run: Run) -> dict` (a short JSON-serializable summary; the engine stores it), and optionally
  `def check(project, inputs: dict[str, Path], params: dict) -> list[str]` (precondition problems in Chinese, empty = ok).
  `run` must be re-entrant: calling it again after `Paused` or a crash continues where it stopped, using only
  `run.step` / `run.agent` / `run.sh` memoization and files on disk.
- `mock.py` — `def respond(call: dict) -> str | None` so the whole capability runs offline with the mock CLI.
- `roles/<role>.md`, `prompts/*.md`, `tools/*.py`, `data/` as needed. A helper `arkit.caps.render(text, mapping)`
  fills `{{NAME}}` slots; an unfilled slot is an error.
- Role preamble convention (from the writing studio): a working directory gets one instruction file (written three
  times as `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` by `arkit.caps.write_instructions(dir, text)`), role files under
  `roles/`, and the task is one or two sentences: "You are the <role> ... Read CLAUDE.md there, then roles/<role>.md,
  then do this: ...".
- Capabilities never import each other. Shared helpers live in `arkit.util`, `arkit.caps` (the package `__init__`),
  `arkit.compute`, `arkit.latex`.
- Output artifacts are checked by the engine with `arkit.artifacts.check(kind, path)` after `run` returns; a failing
  check makes the step fail loudly.

## 7. Capability card (`card.json`)

```json
{"id": "solve", "title_zh": "多路线求解", "title_en": "Route race",
 "does_zh": ["..."], "cannot_zh": ["..."],
 "inputs":  [{"name": "problem", "kind": "problem", "required": true, "desc_zh": "..."}],
 "outputs": [{"name": "race", "kind": "race", "path": "runs/{pid}", "desc_zh": "..."}],
 "params":  [{"name": "rounds_max", "type": "int", "default": 6, "desc_zh": "..."}],
 "preconditions_zh": ["结果必须能用程序打分", "..."],
 "gates": [{"id": "contract", "what_zh": "用户要确认什么", "when_zh": "什么时候出现"}],
 "roles": [{"role": "route", "tier": "strong", "access": "full", "what_zh": "..."}],
 "cost": {"tokens": [2000000, 8000000], "hours": [2, 12], "basis_zh": "GNC 上 N 个课题的实测", "scales_with_zh": "路线数 × 轮数"},
 "needs": {"python_extras": [], "tools": ["latex"], "network": true, "agent_access": "full"},
 "resumable": true}
```
`path` placeholders are filled from the step's `params` / input ids (`{pid}`, `{name}`, `{card_id}`, `{paper_id}`).
`arkit caps` prints the cards; `arkit caps <id> --json` prints one. Cost figures must come from measured GNC runs
quoted in the reports (say so in `basis_zh`); where nothing was measured write `"tokens": null` and say so.

## 8. Artifact kinds (`arkit.artifacts`)

`arkit/artifacts/<kind>.py` exposes `def check(path: Path, project=None) -> list[str]` (problems, empty = valid) and
`DESC_ZH`. Registry: `arkit.artifacts.check(kind, path, project=None)`, `arkit.artifacts.kinds()`.
`arkit check <kind> <path>` runs it. Kinds:

| kind | path | owner capability | minimal content |
|---|---|---|---|
| `domain` | `domain/` | (user) / `domain` | `domain.md`, `journals.json` (list of `{id, name, family, issn?, openalex_source?}`) |
| `domain_built` | `domain/` | `domain` | + `corpus/index.json` with >= 1 paper per target journal, `profiles/<J>/profile.md` |
| `library` | `library/` | `lit` | `papers.jsonl` (one paper per line: id, title, year, journal, doi, cites, abstract?, oa_url?, pdf?) |
| `card` | `cards/<id>.json` | `ideate` or user | idea card (fields in docs/FORMATS.md) |
| `problem` | `problems/<pid>/` | `build` | `contract.json`, `routes.json`, `problem.md`, `eval/score.py`, `eval/HASHES.json` (hashes verify) |
| `race` | `runs/<pid>/` | `solve` | `state.json` with every route `done`, `routes/<rid>/{STATE.md, journal.jsonl, claims.json, patches.json, best/}`, `scores/` written by the orchestrator |
| `final` | `runs/<pid>/final/` | `finalize` | `summary.json` (fixed schema), `handoff.md`, `scores/score_t<k>_<rid>.json`, `scores/score_t<k>_baseline.json` |
| `paper` | `papers/<name>/` | `write` | `final/paper.pdf` (or `final/paper.tex` + `final/BUILD_SKIPPED` when no LaTeX), `final/trace.md`, `state.json` at `done` |
| `repro` | `repro/<paper_id>/` | `repro` | `target.md`, `result.json`, `grade.json`, `README.md` |
| `kb` | `domain/kb/` | `repro` (harvest) | `INDEX.md`, `cards/*.md` |
| `results` | a directory of the user's own results | (user) | `README.md` (>= 200 characters) and at least one other file; files over 5 MB are not read |

Decisions that settle the inconsistencies found in the source:
- **Scores are written by the orchestrator, not by agents.** `solve` writes `runs/<pid>/scores/score_t<tier>_<rid>.json`
  and `score_t<tier>_baseline.json` from its own re-scoring; `finalize` copies them into `final/scores/`. The packer
  in `write` reads exactly these names and fails loudly when they are missing.
- **`final/summary.json` has one schema** (docs/FORMATS.md): `{pid, title, paradigm, primary: {name, better, unit},
  baseline: {per_tier: {"0": value}}, routes: [{rid, engine, tier, value, rounds, stop}], best: {rid, tier, value,
  improvement_rel}, claims: [{id, statement, level, status, verdict}], verdict, open_issues: []}`.
- File names: `problem.md` (not `problem_zh.md`), route job spool `spool/`, state dir `.arkit/`.
- The writing capability is the studio (v0.6). The older pipeline (bundle/facts.json, Agents 1-3) is not shipped.
- Structured replies always go through the reply file (section 6); native schema flags of the CLIs are not used.
- Model names never appear in capability code: only tiers `strong | standard | cheap`.
- The log marker of the compute rule stays `far: end` (prompts and tools quote it).

## 9. Plan file and its check (`arkit.plan`)

```json
{"plan_id": "p1", "goal_zh": "用户想要什么（一两句）",
 "steps": [
   {"id": "s1", "cap": "build",    "inputs": {"card": {"path": "cards/c1.json"}}, "params": {"pid": "p001"}},
   {"id": "s2", "cap": "solve",    "inputs": {"problem": {"from": "s1.problem"}}, "params": {}},
   {"id": "s3", "cap": "finalize", "inputs": {"race": {"from": "s2.race"}}},
   {"id": "s4", "cap": "write",    "inputs": {"final": {"from": "s3.final"}, "domain": {"path": "domain"}},
    "params": {"journal": "JGCD", "name": "p001"}}],
 "budget": {"tokens_max": 20000000},
 "auto_gates": []}
```
An input source is one of `{"path": "<relative to project>"}`, `{"from": "<step_id>.<output name>"}`,
`{"user": "what the user will put there, and where"}` (must exist as a path by run time; the check reports it as a
to-do). `arkit plan check <plan>` verifies, and writes `.arkit/plans/<plan_id>/check.json`:
1. every `cap` exists; every required input has a source; `from` points to an earlier step's output of the same kind;
2. `path` sources exist and pass `artifacts.check` (or are listed as to-do when missing);
3. each capability's `check()` passes; params are known and typed;
4. agent profiles for all roles exist and their CLI is detected; the needed access level <= `[access] max`;
   needed tools (LaTeX, python extras) are present, else a warning with the consequence;
5. totals: token and hour ranges summed over steps, the list of gates in order, the list of to-dos for the user,
   and the sentence that workers run shell commands unattended inside the project directory.
Exit code 0 only when there is no error. `arkit plan approve <plan> --quote "<the user's words>"` stores the sha256 of
the plan file and the quote; `arkit run` refuses a plan that has no approval or changed after it.

## 10. Commands (`arkit ...`, also `python -m arkit ...`)

| Command | Does |
|---|---|
| `doctor [--json] [--live]` | Python, agent CLIs (found / version / login), LaTeX, optional packages, disk; `--live` makes one tiny call per configured profile |
| `selftest` | offline end-to-end on the toy example with the mock CLI in a temp project: build → solve → finalize → write; needs no login, network or LaTeX; exit 0 = install is sound |
| `init <dir> [--domain <pack dir>] [--agent claude\|codex\|agy]` | create a project; copies a domain pack if given |
| `caps [id] [--json]` | capability cards |
| `kinds`, `check <kind> <path>` | artifact kinds and their checkers |
| `plan check\|approve\|show <plan>` | section 9 |
| `run <plan> [--foreground] [--only <step>]` | start (or resume) the plan in a detached background process; prints where to look |
| `status [<plan>] [--json]` | per step: state (pending / running / paused / failed / done), phase notes, usage, last log lines |
| `next [--json]` | what waits for the user: pending gates with their question, options and files; holds; failures with the resume command; finished deliverables |
| `decide <gate_id> <option> [--note "..."]` | answer a gate, then resume the run |
| `stop <plan>` | stop the background process tree |
| `usage [<plan>]` | token table per step and role |
| `demo [--agent <profile>]` | a real, tiny run on the toy problem with a cheap tier, to prove the agent CLI works end to end |
| `jobs ...` | compute spreading (section 11) |

Sub-command modules register themselves: any module `arkit.<pkg>.cli` or `arkit.caps.<id>.cli` exposing
`register(subparsers)` is discovered by `cli.py`.

Background runs: `arkit run` starts `python -m arkit _worker <plan>` detached (Windows: DETACHED_PROCESS |
CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW; POSIX: `start_new_session=True`), writes pid + start time to
`.arkit/plans/<plan>/worker.json`; a second `run` attaches instead of starting another. Steps whose inputs do not
depend on each other run in parallel. A step that raises `Paused` leaves the plan `paused`; `decide` restarts it.

## 11. Compute (`arkit.compute`)

`arkit jobs spread "<command with {shard} and {nshards}>" <result glob> [-n N] [-C dir]` runs N shards at once and
prints one line per finished shard and `far: end` at the end; default backend = N local worker processes with
retries; `jobs load` shows free cores; an `ssh` backend (hosts in `arkit.toml [compute.hosts]`) is a plugin with the
same command. `arkit/compute/rule.md` is the parallel-compute paragraph inserted into every prompt that starts
computation (time one case first; over two minutes in series means spread; wait for `far: end`).

## 12. The driver guide (`arkit/project/guide.md` → `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` in the project)

The agent the user talks to is the guide. Its rules:
1. At the start of every conversation run `arkit next` and `arkit status`, and read `notes/brief.md`.
2. Learn what the system can do from `arkit caps` (never from memory) and what the user wants by asking — one
   question at a time, with options, never asking what `arkit doctor` can detect. Write answers to `notes/brief.md`.
3. Say plainly when the system does not fit (results that no program can score; experimental sciences).
4. Compose a plan from capabilities, write `plans/<id>.json`, run `arkit plan check`, and explain the result to the
   user in plain words: steps, time and token range, what they must provide, where they will be asked to decide.
5. Start nothing expensive before the user says yes; record it with `arkit plan approve --quote`.
6. Hand execution to `arkit run`; never do the science yourself (no solving, no paper writing, no editing of
   artifacts that capabilities own). Explain, ask, and call commands.
7. At a gate, show the user the files and the choice; pass the decision with `arkit decide`.
8. When done, show the deliverables and what is not verified.
