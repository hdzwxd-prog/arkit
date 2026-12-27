"""arkit engine: runs capabilities with memoized steps, agent calls with a retry policy, gates, a usage ledger,
and executes plans in a background worker. Interface: docs/SPEC.md section 6.

    from arkit.engine import Run, Paused, StepFailed          # for capabilities
    run_plan(project, plan_id, only=None) -> state            # execute / resume in this process
    reset_step(project, plan_id, step) -> dict                # run a step again from nothing (`arkit reset`)
    plan_status(project, plan_id) -> dict                     # for `arkit status` / `arkit next`
    bg.start / bg.stop / bg.worker                            # detached worker
    decide(project, gate_id, option, note="")                 # answer a gate (then start the plan again)
    list_gates(project, plan=None, status=None), holds(project), release_hold(project, cli)
    usage_total(project, plan=None), usage_table(project, plan=None, by=("plan", "step", "role"))
"""
from . import bg, gates, ledger, stage
from .errors import AlreadyRunning, Paused, StepFailed
from .executor import (PlanError, approval_problem, deps, list_plans, load_plan, order, plan_dir, plan_file,
                       plan_status, reset_step, resolve_inputs, resolve_outputs, resolve_params, run_cap, run_plan,
                       step_sig)
from .bg import worker_main
from .run import Run, missing_need, reply_protocol
from .stage import Policy, run_stage

decide = gates.decide
list_gates = gates.gates
gate_id = gates.gate_id
holds = gates.holds
release_hold = gates.release_hold
usage_total = ledger.total
usage_table = ledger.table
usage_rows = ledger.rows

__all__ = ["Run", "Paused", "StepFailed", "AlreadyRunning", "PlanError", "Policy", "run_stage", "run_plan",
           "run_cap", "reset_step", "step_sig", "plan_status", "list_plans", "load_plan", "plan_file", "plan_dir", "approval_problem",
           "deps", "order", "resolve_inputs", "resolve_outputs", "resolve_params", "decide", "list_gates", "gates", "gate_id",
           "holds", "release_hold", "usage_total", "usage_table", "usage_rows", "worker_main", "bg", "stage",
           "ledger", "missing_need", "reply_protocol"]
