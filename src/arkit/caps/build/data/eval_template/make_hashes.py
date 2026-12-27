"""Regenerate eval/HASHES.json (sha256 with CRLF normalised to LF).  Run after ANY change under eval/:
    python -I -B eval/make_hashes.py
score.py checks the manifest on every call.  The orchestrator recomputes it once more when it freezes the package
and stamps contract.json "package_sha256" itself; do not write that field by hand.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

h = C.current_hashes()
(C.EVAL / "HASHES.json").write_text(json.dumps(h, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
print(f"HASHES.json: {len(h)} files")
