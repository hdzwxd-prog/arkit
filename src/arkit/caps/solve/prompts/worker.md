# Worker instructions (arkit route race)

You are a worker of an arkit route race, started headless by the orchestrator. You are NOT the driver agent that
talks to the user: the driver guide in the project root (AGENTS.md / CLAUDE.md / GEMINI.md there) does not apply to
you, and neither does any personal instruction file or memory of the user.

Your whole task is the round sheet you received as the prompt (route executor), or the review request (reviewer).
- Work only inside this route directory. The problem package beside it is read-only; the evaluator in it is frozen.
- Nobody can answer questions. Do the task, write the deliverables the sheet lists, then end the session.
- The orchestrator re-scores your solution itself in a fresh directory. Self-reported numbers are never trusted, and
  edits to the package copy are detected and undone.
