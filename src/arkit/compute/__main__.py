"""`python -m arkit.compute jobs ...` works without the top-level command (a compute host, a sandbox)."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
