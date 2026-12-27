"""`python -m arkit.engine _worker <plan>`: the plan worker without the command-line front end."""
import sys

from .bg import worker_main

if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["_worker"]:
        args = args[1:]
    sys.exit(worker_main(args))
