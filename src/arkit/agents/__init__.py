"""arkit.agents: run one headless turn of an agent CLI (claude, codex, agy) or of the offline mock.

    from arkit.agents import run_agent, detect, selftest
    r = run_agent(profile, workdir, prompt, name="s1.route.r1", tier="strong", access="full")
    r["status"]   # ok | refused | quota | transient | too_large | no_session | auth | denied |
                  # timeout | killed | budget | error

A profile is one table of `arkit.toml [agents.<name>]`: cli, bin, max_parallel, tiers. Optional keys the
adapter also reads: name (the semaphore key; defaults to cli + bin), env (extra environment of the CLI),
extra_args (appended to the command line), refusal_patterns (extra regexes from the domain pack),
stall_s (kill a turn whose event stream stays silent this long; 0 = off, the default, because a long
shell computation is silent too). The environment key ARKIT_KEEP_HOST_ENV=1 passes a hosting Claude Code
session's own variables on to a child `claude` (see claude.clean_env).

Usage is this turn's alone for every CLI: `input` excludes cached tokens, `cache_read` and
`cache_create` hold them, and `cost_usd` is None where the CLI reports no price.
"""
from .base import (ACCESS, CLIS, STATUSES, AgentResult, Usage, classify, detect, parse_json_tail,
                   run_agent, selftest)
from .mock import MockStatus

__all__ = ["run_agent", "AgentResult", "Usage", "detect", "selftest", "STATUSES", "ACCESS", "CLIS",
           "classify", "parse_json_tail", "MockStatus"]
