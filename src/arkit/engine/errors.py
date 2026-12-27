"""The two exceptions capabilities and the engine speak in."""
from __future__ import annotations


class Paused(Exception):
    """A gate is pending or a hold is on; the run exits cleanly and can be resumed.

    kind: "gate" | "hold"    ref: gate id, or the CLI that is on hold
    """

    def __init__(self, msg: str = "", *, kind: str = "gate", ref: str = ""):
        super().__init__(msg)
        self.kind, self.ref = kind, ref


class StepFailed(Exception):
    """A step failed after its tries (or at once, for a status that must not be retried)."""

    def __init__(self, msg: str = "", *, status: str = ""):
        super().__init__(msg)
        self.status = status


class AlreadyRunning(Exception):
    """Another worker process is executing this plan."""
