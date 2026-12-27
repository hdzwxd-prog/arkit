"""Tools of the writing studio. Each file is copied into a paper directory (or a desk) and run there by the agents
as `python tools/<name>.py`; the orchestrator loads the same files through `load()`."""
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ("toolcfg.py", "corpus.py", "evidence.py", "build.py", "cite.py", "lint.py", "gap.py", "textfeats.py", "far.py")


def load(name: str):
    """The tool module `name`, imported under a private name so that a copy in a paper directory never shadows it."""
    key = f"_arkit_write_tool_{name}"
    if key in sys.modules:
        return sys.modules[key]
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))      # the tools import each other by bare name, as they do when copied
    spec = importlib.util.spec_from_file_location(key, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod
