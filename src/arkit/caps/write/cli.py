"""Hook for the arkit command line (SPEC section 10: every `arkit.caps.<id>.cli` is imported at start).

The writing studio adds no command of its own. Being imported is the point: it loads the package, which registers the
artifact kind `results` (a user's own results directory), so that `arkit plan check`, `arkit check results <dir>` and the
background worker all know the kind before they look at a plan.
"""


def register(subparsers) -> None:
    return None
