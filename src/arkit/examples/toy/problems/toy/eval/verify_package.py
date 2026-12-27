"""toy: verify a copy of the package against the trusted contract.json "package_sha256".  Standard library only.

Run it from the TRUSTED copy, never from the copy being checked:
    python -I verify_package.py --pkg <package root to check> --contract <trusted contract.json>
Prints {"ok": bool, "mismatch": {file: sha256 found}, "extra_py": [...]} and exits 0 iff ok.
"extra_py" = *.py / *.pth files under eval/ that the manifest does not list (a planted module would be importable by
the scorer), plus EVERY bytecode or extension file (*.pyc, *.pyo, *.so, *.pyd) and every __pycache__ entry under
eval/; any such file fails the check.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True, help="package root (contains eval/)")
    ap.add_argument("--contract", required=True)
    a = ap.parse_args()
    man = json.loads(Path(a.contract).read_text(encoding="utf-8"))["package_sha256"]
    pkg = Path(a.pkg)
    bad = {}
    for f, h in man.items():
        try:
            got = sha256(pkg / f)
        except OSError:
            got = None
        if got != h:
            bad[f] = got
    extra = []
    d = pkg / "eval"
    if d.is_dir():
        for p in d.rglob("*"):
            rel = p.relative_to(pkg).as_posix()
            if not p.is_file():
                continue
            if p.suffix in (".pyc", ".pyo", ".so", ".pyd") or "__pycache__" in rel.split("/"):
                extra.append(rel)
            elif p.suffix in (".py", ".pth") and rel not in man:
                extra.append(rel)
    ok = not bad and not extra
    print(json.dumps({"ok": ok, "mismatch": bad, "extra_py": sorted(extra)}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
