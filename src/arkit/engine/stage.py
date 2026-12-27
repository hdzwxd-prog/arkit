"""One agent task carried to a validated end: the retry policy by terminal status.

    ok          validate the outputs; when something is missing send a follow-up turn naming it (resume the session
                if the CLI gave one, else a fresh session); still missing -> counts as a try
    transient   back off (exponential, capped), then go on in the same session; does not count as a try
    quota       hold every new call of this CLI (hold file), raise Paused; does not count as a try
    refused, auth, denied, budget   StepFailed at once: never retried, never rephrased, never another model
    no_session / the model was not reached   same prompt again without counting (a few times)
    too_large   resuming would resend the oversized conversation and fail for ever -> NEW session that
                continues from the files on disk; counts as a try
    timeout     fresh session that only finishes what is missing; counts as a try
    killed      "the previous run was interrupted" in the same session if there is one; counts as a try
    error       same prompt, fresh session; counts as a try
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from .errors import Paused, StepFailed

SLEEP = time.sleep  # tests replace this
TERMINAL = ("refused", "auth", "denied", "budget")

TERMINAL_ZH = {
    "refused": "模型拒绝了这个任务（不重试、不换模型、不改写提示词）",
    "auth": "智能体 CLI 没有登录或登录已过期，请先登录后再续跑",
    "denied": "智能体需要的工具权限被拒绝，通常是访问级别配置过低（arkit.toml [access] 或能力卡片的 access）",
    "budget": "智能体 CLI 自身的花费上限已到",
}

FOLLOW_UP = """Your previous turn ended, but the task is not complete:
{problems}
Fix exactly these points now. Do not redo work that is already on disk."""

RETRY_AFTER_INCOMPLETE = """

A previous attempt at this task ended incomplete. What it wrote is still in the working directory; check it and \
finish the task. What was missing:
{problems}"""

AFTER_TRANSIENT = """The previous turn was cut off by a temporary error on the service side; nothing is wrong \
with the task. Continue from where you stopped. The task was:

{prompt}"""

AFTER_KILLED = """The previous run was interrupted from outside before it finished. Files it left may be stale or \
half written: check them before relying on them, then finish the task. The task was:

{prompt}"""

FROM_FILES = """

Note: an earlier session on this task could not continue because its conversation grew too large. Its work is on \
disk in the working directory. Continue from those files instead of starting over, and do not load images or very \
large files into the conversation."""

WRAP_UP = """

Note: an earlier session on this task ran into the time limit. Its work is on disk in the working directory. Do not \
re-check what is already there; write only the deliverables that are still missing."""


@dataclass
class Policy:
    tries: int = 2                 # attempts that count
    followups: int = 1             # follow-up turns per attempt for a missing reply / missing files
    backoff_s: float = 30.0        # first transient back-off; doubles each time
    backoff_max_s: float = 1800.0  # 30 min cap
    transient_max: int = 20        # consecutive transient errors before giving up (about 8 h of waiting)
    unreached_max: int = 3         # free retries when nothing reached the model
    unreached_wait_s: float = 5.0
    quota_hold_s: float = 1200.0   # hold a CLI at least 20 min after a usage / rate limit


def call_adapter(profile: dict, workdir, prompt: str, **kw) -> dict:
    """The agent adapter (arkit.agents.run_agent). Looked up at call time so tests can replace this function."""
    from .. import agents
    return agents.run_agent(profile, workdir, prompt, **kw)


def _bullets(problems) -> str:
    return "\n".join(f"- {p}" for p in problems)


def run_stage(call: Callable[[str, str | None], dict], prompt: str, *,
              validate: Callable[[dict], tuple[Any, list[str]]] | None = None,
              session: str | None = None, policy: Policy | None = None,
              check_hold: Callable[[], None] | None = None,
              set_hold: Callable[[float, str], None] | None = None,
              before_call: Callable[[], None] | None = None,
              log: Callable[[str], None] = lambda s: None, label: str = "agent") -> dict:
    """Run `call(prompt, session) -> AgentResult` until `validate(result) -> (value, problems)` has no problems.

    Returns {"value", "result" (the last AgentResult), "calls", "tries"}. Raises Paused (quota hold; also whatever
    check_hold / before_call raise) or StepFailed.
    """
    pol = policy or Policy()
    used = transient = unreached = followups = calls = 0
    cur, cur_session = prompt, session
    fresh = prompt        # what to send if the session we wanted to resume turns out to be unusable
    problems: list[str] = []

    def spend(reason: str, status: str) -> None:
        nonlocal used, followups
        used += 1
        followups = 0
        log(f"{label}: try {used}/{pol.tries} failed ({reason})")
        if used >= pol.tries:
            raise StepFailed(f"{label}: 试了 {used} 次仍未完成，最后一次: {reason}", status=status)

    while True:
        if check_hold:
            check_hold()
        if before_call:
            before_call()
        r = call(cur, cur_session)
        calls += 1
        st = r.get("status") or "error"
        sess = r.get("session") or None
        detail = str(r.get("detail") or "").strip()[:300]
        if st != "transient":
            transient = 0

        if st == "ok":
            unreached = 0
            value, problems = validate(r) if validate else (None, [])
            if not problems:
                return {"value": value, "result": r, "calls": calls, "tries": used + 1}
            if followups < pol.followups:
                followups += 1
                log(f"{label}: incomplete, follow-up turn ({'; '.join(problems)[:300]})")
                fresh = prompt + RETRY_AFTER_INCOMPLETE.format(problems=_bullets(problems))
                cur, cur_session = (FOLLOW_UP.format(problems=_bullets(problems)), sess) if sess else (fresh, None)
                continue
            spend("incomplete: " + "; ".join(problems)[:400], "incomplete")
            cur = fresh = prompt + RETRY_AFTER_INCOMPLETE.format(problems=_bullets(problems))
            cur_session = None
            continue

        if st in TERMINAL:
            raise StepFailed(f"{label}: {TERMINAL_ZH[st]}" + (f"（{detail}）" if detail else ""), status=st)

        if st == "quota":
            if set_hold:
                set_hold(pol.quota_hold_s, detail)
            raise Paused(f"{label}: 额度或速率限制已用尽，已暂停新的调用" + (f"（{detail}）" if detail else ""),
                         kind="hold", ref=str(r.get("cli") or ""))

        if st == "transient":
            transient += 1
            if transient > pol.transient_max:
                raise StepFailed(f"{label}: 连续 {transient - 1} 次临时性错误（网络或服务端），已停止；"
                                 f"稍后重新运行即可续跑。最后一次: {detail}", status=st)
            wait = min(pol.backoff_s * 2 ** (transient - 1), pol.backoff_max_s)
            # a fast-failing loop must be visible: one line per back-off
            log(f"{label}: transient error #{transient}, waiting {wait:.0f}s ({detail})")
            SLEEP(wait)
            if sess and r.get("reached_model", True):
                cur, cur_session = AFTER_TRANSIENT.format(prompt=fresh), sess
            continue

        if st == "no_session" or r.get("reached_model") is False:
            # nothing reached the model, so repeating the prompt cannot duplicate work
            unreached += 1
            if cur_session is not None:  # the session to resume may be gone: start over from the full prompt
                cur, cur_session = fresh, None
            if unreached <= pol.unreached_max:
                log(f"{label}: the model was not reached ({st}: {detail}), same prompt again without counting")
                SLEEP(pol.unreached_wait_s)
                continue
            unreached = 0

        spend(f"{st}: {detail}" if detail else st, st)
        if st == "too_large":
            cur, cur_session = prompt + FROM_FILES, None
        elif st == "timeout":
            cur, cur_session = prompt + WRAP_UP, None
        elif st == "killed":
            cur, cur_session = AFTER_KILLED.format(prompt=prompt), sess
        else:
            cur, cur_session = prompt, None
        fresh = cur if cur_session is None else AFTER_KILLED.format(prompt=prompt)
