"""Run computations in parallel on the machines configured for this project (`arkit jobs`).

  far.py spread "<command with {shard} and {nshards}>" [<result file pattern with {shard}> ...] [-n N]
      THE NORMAL WAY for a sweep: runs the command in N parts at once, wherever there is room, retries a part that failed, and gathers the results.
      The script takes its part of the cases from the environment, S, N = int(os.environ["SHARD"]), int(os.environ["SHARDS"]); cases[S::N],
      uses Pool(int(os.environ["PROCS"])), and writes one file per part.
  far.py load                          how many cores are free
  far.py stop                          end this paper's jobs. The only way to end processes: never select processes by their command line
  far.py clean                         remove the bookkeeping of finished jobs (results stay)
Start a long run in the background with its output in a log, and wait for its end, not for a guessed time: the last line is `far: end`;
work on something else meanwhile. Scripts need `if __name__ == "__main__":` around multiprocessing.
Print a line per finished case, try the script on two cases first, and end processes of yours that hang (`stop`).
"""
import sys
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0, str(H))
import toolcfg  # noqa: E402


def main():
    toolcfg.utf8()
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if a[0] == "jobs":                                  # the computing rule writes the command as "<this tool> jobs spread ..."
        a = a[1:] or ["--help"]
    toolcfg.arkit_path(H)
    try:
        from arkit.compute.cli import main as jobs
    except ImportError as e:
        print(f"the arkit package cannot be imported here ({e}); run this tool with the python named in CLAUDE.md")
        return 2
    if "-C" not in a:
        a = [a[0], "-C", str(H.parent), *a[1:]]         # jobs of this paper run in, and are named after, its directory
    return int(jobs(["jobs", *a]) or 0)


if __name__ == "__main__":
    sys.exit(main())
