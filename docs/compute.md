# compute — 把一批计算分片并行跑 (`arkit jobs`, `arkit.compute`)

任何仿真、扫参、蒙特卡洛、批量评测都按同一条规矩办：先用一两个算例计时，全部串行超过两分钟就分片并行；互不依赖的几批同时开跑；
放后台等结束标记 `far: end`，不按猜的时间睡眠；一批争取 30 分钟内出结果（依次加并行、改算法、减到够用的规模）。
本模块提供这条规矩的工具和写进提示词的那段话。只用标准库；Windows、Linux、macOS 都能当控制端。

## 1. 命令

```
arkit jobs spread "<命令，可含 {shard} 和 {nshards}>" [<结果文件模式> ...] [-n N] [-C 目录]
                  [--name 作业名] [--push 路径]... [--tries 2] [--timeout 秒] [--fresh]
arkit jobs load  [-C 目录]              各处多少核在忙、能同时跑几份
arkit jobs stop  [-C 目录] [--name 作业名]   结束本目录作业的全部进程（不给名字 = 本目录全部作业）
arkit jobs clean [-C 目录] [--name 作业名]   删除作业记录、日志和主机上的作业目录；结果文件保留
arkit jobs rule  [-C 目录] [--check 文件 ...] 打印并行计算段落；--check 检查提示词文件是否带有当前版本
```

没有装顶层命令的地方（计算节点、沙箱）用 `python -m arkit.compute jobs ...`，效果相同。

脚本只需要知道三个环境变量：

```python
S, N, P = (int(os.environ.get(k, d)) for k, d in (("SHARD", 0), ("SHARDS", 1), ("PROCS", 1)))
if __name__ == "__main__":                       # Windows 的进程池需要这一行
    with Pool(P) as p:
        for r in p.imap_unordered(case, cases[S::N]):
            print(r, flush=True)                 # 每完成一个算例打印一行
    # 写 out/part_{S}.csv：每个分片一个结果文件
```

- `SHARD` 分片号（0..SHARDS-1），`SHARDS` 分片数，`PROCS` 这一份可以用的进程数。
- 另外固定设置 `OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=MKL_NUM_THREADS=1`、`PYTHONUTF8=1`、`PYTHONUNBUFFERED=1`、`MPLBACKEND=Agg`。
- 命令是一行 shell 命令（本机：POSIX 用 `/bin/sh -c`，Windows 用 `cmd /c`；ssh 主机：`sh -c`）。命令里的 `python` 在本机后端指运行 arkit 的那个解释器。
- 结果文件模式是相对工作目录的路径，可含 `{shard}` 和通配符 `* ? [ ]`，不能含空格、`..` 或 shell 语法。
  一个分片“完成”= 退出码 0 且每个模式至少匹配到一个文件。

输出（等待方只需要认最后一行）：

```
far: job sweep-3fa2c1: 8 parts, 6 at once, PROCS=1; logs .arkit-jobs/sweep-3fa2c1/logs
[local:3] <分片 3 打印的一行>
far: part 3 on local done after 41 s
far: part 5 on local FAILED after 12 s (exit 1, log .arkit-jobs/sweep-3fa2c1/logs/shard_5.try1.log); try 2 of 2 follows
far: 2 parts wait; n2 is full
far: end, 7 of 8 parts done, failed: [5]
```

等待写法：`until grep -q "^far: end" log; do sleep 10; done`。分片自己打印的以 `far: end` 开头的行会被滤掉，所以只有最后一行能匹配。
退出码：全部完成 0，有分片失败或被停止 1，参数或配置错误 2。

## 2. 行为

- **重试**：失败的分片再跑一次（`--tries` 可改）；两次都失败的在最后一行列出，绝不悄悄丢掉。每次尝试的完整输出在
  `.arkit-jobs/<作业>/logs/shard_<i>.try<k>.log`。
- **结果必须是本次运行写出的**：分片退出码 0 还不够，每个结果模式都要有一个本次运行新建或改写过的文件（按修改时间和大小判断）。
  只有以前留下的旧文件时按失败处理（`result file not written by this run, an older one is in place`），`--fresh` 也一样；
  旧文件不会被删除。所以脚本每次运行都要写出自己的结果文件，即使它自己判断“没有要补的算例”。
- **没能开跑**（结果模式或目录不合法、同名作业还在跑）：错误写到标准错误，标准输出最后一行是
  `far: end, not started: <原因>`，退出码 2——等 `far: end` 的循环照样会结束。
- **续跑**：同一目录、同一条命令再跑一次，只补没完成的分片和结果文件丢了的分片；`--fresh` 全部重算。
  作业名默认由目录名和命令算出，所以“同一命令 = 同一作业”，不同命令可以在同一目录同时跑。
- **停止**：`stop` 先让调度进程结束（否则它会把被杀的分片重新发出去），调度进程按自己持有的句柄结束各分片的整棵进程树；
  调度进程已经死掉时，按记录里的进程号结束残留进程，并且只在进程启动时间与记录一致时才动手（进程号被系统另作他用就不碰）。
  从不按命令行匹配杀进程：别的作业会跑同名脚本。
- **时限**：`--timeout` 给单个分片设时限，到时结束其进程树并按失败处理。
- **同名作业不能同时跑两个**：会报 `job still running here`；要并行就换命令或给 `--name`。

## 3. 后端

`arkit.toml`：

```toml
[compute]
backend = "local"      # local | ssh
workers = 0            # 本机同时跑几份；0 = 空闲核数减 2（至少 1）
mem_limit_pct = 80     # ssh 主机内存占用超过它就不派活
tries = 2
```

**local（默认）**：同时跑 `min(分片数, workers)` 份，`PROCS = workers // 同时份数`（Windows 上限 60，进程池超过 60 会卡死）。
不给 `-n` 时分片数 = workers。环境变量 `ARKIT_WORKERS` 可临时覆盖。工作目录就是作业目录，不拷贝任何东西。

**ssh（可选）**：主机写在 `[compute.hosts.<名字>]`，名字只是标签（会出现在日志和提示词里）：

```toml
[compute]
backend = "ssh"

[compute.hosts.n1]
ssh = "user@host-or-alias"   # ssh 目标；省略则用表名
dir = "arkit-jobs"           # 主机上的基目录，作业放在 <dir>/<作业名>；可用 ~ 或 $HOME
slots = 2                    # 同时跑几份
procs = 0                    # 每份的 PROCS；0 = 主机线程数 / slots
path = ""                    # 放到 PATH 最前面的目录（如虚拟环境的 bin）
nice = 0
headroom = 1.0               # 只用到线程数的这个比例
polite = false               # true = 只在有空位时用，全忙时也不硬派
shell = "sh"
```

- 主机必须是 POSIX（Linux、macOS），有 `sh`、`tar`；控制端需要 `ssh`（免密登录，`BatchMode=yes`）。本机一侧的打包解包用 Python 的 `tarfile`。
- `--push <路径>` 列出主机需要的代码和数据；一台主机没有拿到这些文件就不给它派活（旧副本会算出错结果），欠的文件记在
  `.arkit-jobs/<作业>/owed.<主机>.json`，送达后删除。`__pycache__` 不拷。
- 派活看负载：主机不应答或内存超限不派；`忙线程 + PROCS <= 线程数 × headroom` 才派；全忙满 3 分钟后每台（非 polite）先派一份；
  ssh 连不上（退出码 255）不算分片的错，最多重发 3 次；分片失败后的第二次尝试换一台主机（只有一台或已等 60 秒时除外）。
  30 分钟没有任何主机接活且无分片在跑，剩余分片按失败结束（`no host took the rest`），不会无限等。
- 分片成功后结果文件用 tar 拉回工作目录的同一相对路径。`stop` 会在各主机上结束当前目录位于作业目录内的进程
  （Linux 用 `/proc/<pid>/cwd`；没有 `/proc` 的主机按记录的进程号）。`clean` 删除各主机上的 `<dir>/<作业名>`。
- 运行时间只在同一台机器、相近负载下比较；跨机器的时间不可比。

## 4. Python 接口（给能力模块用）

```python
from arkit.compute import spread, load, stop, clean, rule_text

r = spread("python sweep.py", 8, cwd, ["out/part_{shard}.csv"])        # 阻塞到 far: end
# r = {"ok", "job", "nshards", "done", "failed", "skipped", "stopped", "results", "log_dir", "seconds"}
```

`spread(cmd, nshards, cwd, results, *, project=None, name=None, push=(), tries=None, timeout_s=0, fresh=False,
workers=None, transport=None, out=print)`：`project` 可以是项目对象（`.config`）、配置字典、项目目录或 None（从 `cwd` 向上找 `arkit.toml`，
找不到就用本机后端）。`out` 接收每一行输出。同名作业在跑时抛 `JobBusy`，参数或配置不合法抛 `ValueError`。

`rule_text(project=None, *, cwd=None, arkit=None) -> str` 返回按当前后端措辞的并行计算段落（英文，一段，以
`Parallel computing (mandatory):` 开头），由 `compute/rule.md` 渲染。凡是会发起计算的提示词都要带上它——别处的智能体只看得到自己的提示词。
段落里的命令默认是 `arkit_command()`：当前解释器的完整路径（正斜杠）加 `-m arkit`，例如 `<kit>/.venv/bin/python -m arkit`。
安装不改 PATH，裸的 `arkit` 在智能体的 shell 里找不到；路径含空格时带双引号（PowerShell 里要在前面加 `& `）。
`arkit=` 只在提示词的读者要用别的入口时才传（write 能力传论文目录里的 `tools/far.py`）。因为命令里有本机路径，
`has_rule` / `--check` 要用渲染提示词的同一个解释器来跑。
`has_rule(text, project)` 判断一段提示词是否带有当前版本；`arkit jobs rule --check <文件>` 是它的命令行形式。
日志标记 `far: end` 被提示词和工具引用，不要改名。

## 5. 没有做的

- Windows 远程主机（源系统靠 PowerShell 编码命令和进程树遍历实现）没有移植；Windows 只能当控制端或本机后端。
- 源系统写死的主机表、`on <主机> run|pull|ps` 单机子命令没有移植；主机一律在 `arkit.toml [compute]` 里配置。
- 没有调度器（Slurm 等）后端；`_hosts()` 是加新后端的位置：一个带 `room / deliver / start / pull / stop / clean / load` 的类。
- 本机后端在 macOS 上读不到内存占用（显示 `?`），不影响派活。
- “结果是本次运行写出的”只在控制端的工作目录里判断。ssh 后端下，主机作业目录里留着上一轮的结果、而本地那份已被删掉时，
  拉回来的旧文件会被当成新的；换了算法要重算时先 `arkit jobs clean`（它删主机上的作业目录）。
  修改时间精度很粗的文件系统上，同一时间刻度内被改写成同样大小的文件会被看成没变。
