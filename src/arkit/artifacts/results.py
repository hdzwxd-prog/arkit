"""Artifact kind "results": a directory of the user's own results, by convention <project>/results/<name>/.

The one test of such a directory: the plan check, `arkit check results <dir>` and the packer of the writing
capability all call it, so that what would be refused at run time is already refused before the user approves.
"""
from __future__ import annotations

from pathlib import Path

DESC_ZH = ("自备结果目录（用户自己提供，约定放在 results/<name>/）：README.md（至少两百字，说明做了什么、主要结果、"
           "各数据和代码文件是什么、哪些结论已核实），加上数据、图、代码（单个文件 5 MB 以内）")
README_MIN = 200            # characters: shorter than this no README says what was done, what came out and what each file is
MAX_FILE = 5_000_000        # bytes: larger files are not handed to the authors
WHAT = "说明做了什么、主要结果是什么、各数据文件和代码是什么、哪些结论已核实"


def check(path: Path, project=None) -> list[str]:
    src = Path(path)
    if not src.is_dir():
        return ["不是一个目录"]
    readme = src / "README.md"
    if not readme.is_file():
        return [f"里面要有一份 README.md（至少两百字），{WHAT}"]
    out = []
    try:
        n = len(readme.read_text(encoding="utf-8-sig", errors="replace").strip())
    except OSError as e:
        return [f"README.md 读不出来（{e}）"]
    if n < README_MIN:
        out.append(f"README.md 只有 {n} 个字，至少要两百字：{WHAT}")

    def usable(f: Path) -> bool:
        try:
            return (f.is_file() and f.name != "README.md" and "__pycache__" not in f.parts and ".git" not in f.parts
                    and f.suffix != ".pyc" and f.stat().st_size <= MAX_FILE)
        except OSError:
            return False
    if not any(usable(f) for f in src.rglob("*")):
        out.append("除了 README.md 没有可用的数据或代码文件（超过 5 MB 的文件不拷贝）")
    return out
