# arkit — note for agents

This directory is the **arkit kit** (AutoResearch Kit): a tool that lets an agent CLI run long research
pipelines for a researcher. It is not a research project.

- **If you were asked to install or set this up: follow `INSTALL.md`, step by step.** Never ask the user
  for keys or passwords; arkit has none and uses the agent CLIs the user is already logged in to.
- After the install, the user's work lives in a project directory created by `arkit init`. Each project
  carries its own guide (`AGENTS.md` / `CLAUDE.md` / `GEMINI.md` inside the project). Work from there and
  follow that guide; do not run research from this directory.
- If you were asked to change arkit itself: the interfaces are in `docs/SPEC.md`, file formats in
  `docs/FORMATS.md`, and `python -m pytest tests -q` must stay green. The core is standard library only.

`README.md` is for people. `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` in this directory are identical.
