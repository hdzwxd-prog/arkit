"""Where a tool finds things: `config.json` next to the tool (written when the paper directory or a desk is laid out).

  corpus      directory of the real papers (index.json, texts, page images), or null when the project has none
  journal     id of the target journal        since   first year of the papers to learn from
  pythonpath  where the arkit package is, for the tools that call into it (build.py, far.py)
"""
import json, os, sys
from pathlib import Path


def utf8():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def load(here):
    f = Path(here) / "config.json"
    try:
        c = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    if os.environ.get("ARKIT_CORPUS"):
        c["corpus"] = os.environ["ARKIT_CORPUS"]
    return c


def arkit_path(here):
    """Make `import arkit` work in a tool that an agent starts with a plain python."""
    p = load(here).get("pythonpath")
    if p and p not in sys.path:
        sys.path.insert(0, p)
