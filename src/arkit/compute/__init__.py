"""Compute spreading (SPEC section 11): run a shard command N times at once, with retries, and gather the results.

    from arkit.compute import spread, rule_text
    r = spread("python sweep.py", 8, cwd, ["out/part_{shard}.csv"])     # r["ok"], r["failed"], r["results"]
"""
from .jobs import JobBusy, clean, compute_config, has_rule, load, rule_text, spread, stop

__all__ = ["spread", "load", "stop", "clean", "rule_text", "has_rule", "compute_config", "JobBusy"]
