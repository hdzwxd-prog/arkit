"""toy: regenerate the hash manifests (sha256 with CRLF normalised to LF).  Run after ANY change to the package.

1. eval/HASHES.json: every file the score depends on and every code file under eval/.  score.py checks it on every
   call (catches drift; not tamper-proof, since it sits in the package).
2. contract.json "package_sha256": every package file except contract.json, routes.json, lit/ and scratch.
   eval/verify_package.py compares a copy of the package with it.
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as C  # noqa: E402

h = C.current_hashes()
(C.EVAL / "HASHES.json").write_text(json.dumps(h, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
pk = {f: C.sha256(C.PKG / f) for f in C.package_files()}
cp = C.PKG / "contract.json"
if cp.exists():
    c = json.loads(cp.read_text(encoding="utf-8"))
    c["package_sha256"] = dict(sorted(pk.items()))
    cp.write_text(json.dumps(c, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
print(f"HASHES.json: {len(h)} files; contract.json package_sha256: {len(pk)} files")
