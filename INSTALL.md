# Installing arkit — instructions for the agent doing the install

You are an agent CLI (Codex, Claude Code, Antigravity or similar) and a researcher has asked you to install
this kit. Follow the steps in order. Everything here runs inside the unpacked kit directory and one project
directory; nothing is installed system-wide.

Rules for the whole install:

- **Never ask the user for an API key, a password or a token, and never type one anywhere.** arkit has no key
  of its own. It drives the agent CLIs the user has already logged in to. If a CLI is not logged in, the user
  logs in by starting that CLI themselves.
- Do not use `sudo`, do not install packages globally, do not change the user's PATH or shell profile.
- Do not start any real research run during the install. The acceptance test is offline and free.
- Talk to the user in their language. The system's own messages are in Chinese by default.

`<kit>` below is the directory that contains this file.

## 1. Python

arkit needs Python 3.11 or newer. Find one:

| System | Try, in this order |
|---|---|
| Windows | `py -3 --version`, then `python --version` |
| macOS / Linux | `python3 --version`, then `python --version` |

If the newest one is older than 3.11, stop and tell the user: "arkit needs Python 3.11 or newer; this machine
has X. Please install a current Python from python.org (or your package manager) and ask me again." Do not
install Python yourself unless the user asks you to.

## 2. Virtual environment and install

Run from `<kit>`.

Windows (PowerShell or cmd):

```
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install ".[all]"
```

macOS / Linux:

```
python3 -m venv .venv
.venv/bin/python -m pip install ".[all]"
```

From here on, **always call arkit through the environment's Python**, which works whatever the PATH is:

- Windows: `<kit>/.venv/Scripts/python.exe -m arkit ...` (forward slashes on purpose: this form runs in
  bash, cmd and PowerShell; with backslashes it fails in bash, which many agent CLIs use on Windows)
- macOS / Linux: `<kit>/.venv/bin/python -m arkit ...`

The rest of this file writes that as `ARKIT ...`. (The install also creates an `arkit` executable next to
that Python; it is the same thing.)

Extras: `all` = `write` (PDF reading, figures, numerics for the paper studio) + `lit` (PDF text for the
literature library). The core has no third-party dependency, so a plain `pip install .` is a working
install with those two capabilities reduced; `arkit doctor` says exactly which packages are missing and
what they are for.

### If pip cannot reach the network

`pip install .` downloads the build tool (setuptools) even though arkit itself needs nothing. When that
fails (offline machine, blocked index), install without pip. Run from `<kit>`:

```
<venv python> -c "import sysconfig, pathlib; pathlib.Path(sysconfig.get_paths()['purelib'], 'arkit_src.pth').write_text(str(pathlib.Path('src').resolve()), encoding='utf-8')"
```

This makes `<venv python> -m arkit` work from the unpacked sources. The kit directory must then stay where
it is. Tell the user that the optional packages (pymupdf, numpy, matplotlib) are not installed, which
capabilities that limits (doctor lists them), and that they can be added later with
`<venv python> -m pip install pymupdf numpy matplotlib` once a network or a company mirror is available.
If the user names a mirror, use it: `pip install --index-url <their mirror> ".[all]"`.

## 3. Check the machine

```
ARKIT doctor
```

Read the output; `ARKIT doctor --json` gives the same as data. Exit code 1 means something required is
missing. How to treat what it reports:

| Finding | What to do |
|---|---|
| Python too old | Step 1. |
| No agent CLI found | arkit can still be installed and self-tested, but it cannot do real work. Tell the user they need at least one of Claude Code, Codex or Antigravity installed and logged in, and that they should install it from its official site and start it once to log in. Do not install or log in for them unless asked. |
| A CLI is found but "not logged in" | Ask the user to start that CLI once themselves and log in. Never handle credentials. |
| Login state "unknown" | Normal for some CLIs. Offer step 5 (a tiny real call) to find out. |
| No LaTeX | Not an error. The paper studio will produce `.tex` sources, figures and tables but no PDF. Tell the user; if they want PDFs they install TeX Live (Linux, Windows), MacTeX (macOS) or MiKTeX (Windows) themselves, then rerun doctor. |
| Missing Python packages | `<venv python> -m pip install` the packages doctor names, or reinstall with `".[all]"`. |
| Little free disk space | Tell the user; a real run writes logs and working copies (hundreds of MB, more for paper corpora). |

## 4. Acceptance test (offline, free, about a minute)

```
ARKIT selftest
```

It builds a toy project in a temporary directory and runs the whole chain with a built-in stand-in agent:
no network, no login, no LaTeX. The last line is `selftest: ok` or `selftest: FAILED <step>`, and the exit
code is 0 only on success. `ARKIT selftest --interrupt` additionally kills a run in the middle and resumes it.

**The install is accepted only if selftest ends with `selftest: ok`.** If it fails, show the user the last
lines and the kept directory it names; do not claim the install works.

## 5. Optional: one tiny real call

Only if the user agrees, because it uses a little of their agent quota (one short reply per CLI):

```
ARKIT doctor --live
```

This proves that each detected CLI can actually be driven from this machine and returns a usable answer.

## 6. Create the user's project

Ask the user where their research project should live (a new, empty directory they are willing to hand to
unattended agents), then:

```
ARKIT init <project dir>
```

`init` picks the default agent from what is logged in (`--agent claude|codex|agy` to choose,
`--language zh|en` for the language of outputs, `--domain <dir>` to start from a ready domain pack).
Running it again is safe: it never overwrites the user's files.

**Free dry run.** `ARKIT init <another dir> --agent mock` makes a project whose workers are the built-in
stand-in agent: no login, no network, no tokens. Use it when no CLI is logged in yet, or when the user only
wants to see the whole flow (plan, approval, gates, deliverables) before spending anything. Everything such a
project produces is synthetic placeholder text, not research; say so, and keep it in a directory separate
from the real project (or set `[roles] default` in its `arkit.toml` to a real CLI before real work).

The project now contains `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` (identical). They are the driver guide:
any agent started in that directory reads it and knows how to run the system. **Your job as installer ends
here.**

## 7. What to tell the user

Tell them, briefly and in their language:

1. Where the kit and the project are, and the result of `selftest` (and of `doctor --live` if it ran).
2. Anything reduced: no LaTeX (no PDF), missing packages, a CLI that is not logged in.
3. What happens next: they open their agent CLI **in the project directory** and say what they want to
   research; the agent will ask questions, propose a plan with a time and token estimate, and start nothing
   expensive before they say yes.
4. The safety note, in plain words: during a run, worker agents execute shell commands, read and write files
   and use the network **unattended, inside the project directory, with the user's own agent login and
   quota**. They should keep nothing in that directory that they would not hand to an agent.
5. The honest limits from `README.md`: verified so far on one field only; results need the user's own
   expert judgement before they are used.

Then ask exactly one question:

> "安装完成。你想研究的方向是什么？（一句话就行；也可以先说你的专业领域和目标期刊。）"
> (English users: "Installed. What would you like to research? One sentence is enough.")

If you are the agent they will keep using, change into the project directory and follow the guide there
(`AGENTS.md`) from its first step.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `No module named arkit` | You are not using the environment's Python. Use the full path from step 2. |
| `python -m venv` fails on Debian/Ubuntu | The system lacks the venv module. Ask the user to run `sudo apt install python3-venv` (you do not run sudo), or use any Python that has it. |
| Chinese text shows as garbage on Windows | Set `PYTHONUTF8=1` for the command, or read the `--json` output instead. arkit already switches its own output to UTF-8 where it can. |
| `selftest` times out | A very slow disk or an antivirus scanning the temp directory. Rerun with `--timeout 600`. |
| A run seems stuck | `ARKIT status` and `ARKIT next` say what it is waiting for; most "stuck" runs are waiting for the user's decision. |
| Uninstall | Delete `<kit>` (with its `.venv`). Projects are plain directories and stay usable as files. |
