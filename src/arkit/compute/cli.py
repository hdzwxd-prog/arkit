"""`arkit jobs spread | load | stop | clean | rule` (SPEC section 11)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import jobs

EPILOG = """脚本约定 (what the script must do): 从环境变量取自己那一份算例，每份写一个结果文件：
    S, N, P = (int(os.environ.get(k, d)) for k, d in (("SHARD", 0), ("SHARDS", 1), ("PROCS", 1)))
    if __name__ == "__main__":
        with Pool(P) as p: ... p.imap_unordered(case, cases[S::N]) ...   # 每完成一个算例打印一行；写 out/part_{S}.csv
命令和结果模式里的 {shard} / {nshards} 换成分片号 / 分片数。失败的分片自动重试一次（ssh 后端换一台主机），两次都失败的在最后一行列出。
长计算放后台、输出写日志，等日志里出现 `far: end`，不要按猜的时间睡眠:  until grep -q "^far: end" log; do sleep 10; done
没能开跑（参数不对、同名作业还在跑）时最后一行是 `far: end, not started: <原因>`，退出码 2。
每个分片每次运行都要写出自己的结果文件：退出码 0 但结果文件没写（或只有以前留下的旧文件）算失败。
同一条命令再跑一次只补没完成的分片。每个分片的完整输出在 .arkit-jobs/<job>/logs/。"""


def _spread(a) -> int:
    r = jobs.spread(a.command, a.n, a.dir, a.results, name=a.name, push=a.push, tries=a.tries, timeout_s=a.timeout, fresh=a.fresh)
    return 0 if r["ok"] else 1


def _load(a) -> int:
    for r in jobs.load(a.dir):
        if not r["answers"]:
            print(f"{r['host']}: 无应答 (no answer)")
            continue
        busy = "?" if r["busy"] is None else r["busy"]
        mem = "?" if r["mem_pct"] is None else f"{r['mem_pct']:.0f}%"
        print(f"{r['host']}: {busy}/{r['cores']} 核忙 (cores busy), 内存 (memory) {mem}, 可同时跑 {r['slots']} 份 (parts at once), 每份 PROCS={r['procs']}")
    return 0


def _stop(a) -> int:
    jobs.stop(a.dir, a.name)
    return 0


def _clean(a) -> int:
    return 0 if jobs.clean(a.dir, a.name) else 1


def _rule(a) -> int:
    if not a.check:
        print(jobs.rule_text(cwd=a.dir))
        return 0
    bad = [f for f in a.check if not jobs.has_rule(Path(f).read_text("utf-8"), cwd=a.dir)]
    for f in bad:
        print(f"缺少或不是当前版本的并行计算段落 (missing or outdated): {f}")
    print("全部带有当前段落 (all carry the rule)" if not bad else f"{len(bad)} 个文件要补 (to fix)")
    return 1 if bad else 0


def _run(a) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    if not getattr(a, "jobs_func", None):
        a.jobs_parser.print_help()
        return 2
    try:
        return a.jobs_func(a)
    except (ValueError, jobs.JobBusy, FileNotFoundError) as e:
        print(f"arkit jobs: {e}", file=sys.stderr)
        if a.jobs_func is _spread:            # whoever waits for the end line in a log must not wait for ever
            sys.stderr.flush()
            print(f"{jobs.END}, not started: {' '.join(str(e).split())}", flush=True)
        return 2


def register(subparsers) -> None:
    p = subparsers.add_parser("jobs", help="把一批计算分片并行跑 (spread a batch of computations)", epilog=EPILOG,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    p.set_defaults(func=_run, jobs_parser=p)
    sub = p.add_subparsers(dest="jobs_cmd", metavar="spread|load|stop|clean|rule")

    def common(q, name=True):
        q.add_argument("-C", dest="dir", default=".", help="工作目录，命令和结果路径都相对它 (working directory; default: current)")
        if name:
            q.add_argument("--name", help="作业名 (job name; default: from the directory and the command)")

    q = sub.add_parser("spread", help="同时跑 N 个分片，逐片打印完成行，最后打印 far: end", epilog=EPILOG,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    q.add_argument("command", help='带 {shard} 和 {nshards} 的命令 (shell command line), e.g. "python sweep.py"')
    q.add_argument("results", nargs="*", help="每个分片的结果文件模式 (result file pattern per shard), e.g. out/part_{shard}.csv")
    q.add_argument("-n", type=int, default=0, help="分片数 (number of shards; default: as many as run at once)")
    q.add_argument("--push", action="append", default=[], metavar="PATH", help="ssh 后端：先拷到各主机的文件或目录，可重复 (copied to the hosts first)")
    q.add_argument("--tries", type=int, default=None, help="每个分片最多跑几次 (default 2)")
    q.add_argument("--timeout", type=float, default=0, help="单个分片的时限，秒；0 = 不限 (time limit per shard, seconds)")
    q.add_argument("--fresh", action="store_true", help="不续跑，全部重算 (do not resume)")
    common(q)
    q.set_defaults(jobs_func=_spread)

    q = sub.add_parser("load", help="各处有多少空闲核 (free cores per host)")
    common(q, name=False)
    q.set_defaults(jobs_func=_load)

    q = sub.add_parser("stop", help="结束本目录作业的全部进程 (end this directory's jobs)")
    common(q)
    q.set_defaults(jobs_func=_stop)

    q = sub.add_parser("clean", help="删除作业的记录、日志和主机上的作业目录；结果文件保留 (remove bookkeeping; results stay)")
    common(q)
    q.set_defaults(jobs_func=_clean)

    q = sub.add_parser("rule", help="打印写进提示词的并行计算段落；--check 检查文件是否带有它 (print the prompt paragraph)")
    q.add_argument("--check", nargs="+", metavar="FILE", help="要检查的提示词文件")
    common(q, name=False)
    q.set_defaults(jobs_func=_rule)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="arkit")
    register(ap.add_subparsers(dest="cmd"))
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 2
    return int(a.func(a) or 0)


if __name__ == "__main__":
    sys.exit(main())
