"""Typeset paper/ as the journal prints it.  build.py  ->  build/two_col.pdf, build/pages/pNN.png, build/text.txt; prints errors and page count.

Without a LaTeX installation nothing can be typeset: build/text.txt is then made from the source, build/BUILD_SKIPPED says so,
and page images do not exist. Go on with the text and say in your reply that the pages could not be looked at.
"""
import sys
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import toolcfg  # noqa: E402


def main():
    toolcfg.utf8()
    if len(sys.argv) > 1:
        print(__doc__)
        return 2
    toolcfg.arkit_path(H)
    try:
        from arkit.caps.write import typeset
    except ImportError as e:
        print(f"the arkit package cannot be imported here ({e}); run this tool with the python named in CLAUDE.md")
        return 2
    r = typeset.typeset(H.parent, toolcfg.load(H).get("journal") or "")
    for line in r["messages"]:
        print(line)
    if not r["pdf"]:
        print("no PDF:", r["why"], "-> build/text.txt was made from the source")
        return 0 if r["skipped"] else 1
    print("pages:", r["pages"], "->", H.parent / "build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
