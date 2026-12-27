# arkit.latex — 把论文目录编译成 PDF、页面图和文字

写作能力和定稿能力都通过这个包编译论文；也可以单独用。只用标准库；有 PyMuPDF 时额外给出页面图和抽取的文字。
机器上没有 LaTeX 时不报错，而是如实返回“没有编译”及原因。

```python
from arkit import latex
latex.init_paper("JGCD", "paper", project)            # 把期刊骨架复制到 paper/
r = latex.build("paper", "JGCD", project)             # 编译
# r = {"pdf": 路径或 None, "pages": 页数, "page_images": [...], "text": 路径或 None, "log": 路径或 None,
#      "skipped": 没编译的原因或 None, "style", "submission_pdf", "compile": {...}, "pub": {...} 或 None,
#      "warnings": [...], "out_dir": 路径}
```

命令行：

    arkit latex doctor                      找到了哪个引擎
    arkit latex families                    随包的模板族
    arkit latex init <期刊id> <目录>        建论文骨架
    arkit latex build <论文目录> <期刊id> [--style submission|published|auto] [--out 目录]
    arkit latex selftest                    每个模板族编译一篇样例

## 1. 引擎

只在 PATH 里找，不假定任何安装位置。按顺序使用找到的第一个：

1. `latexmk`（需要 Perl；有 latexmk 但没有 Perl 时跳过）；
2. `pdflatex` + `bibtex`（自己循环：pdflatex → bibtex → pdflatex，直到交叉引用稳定，最多几轮）；
3. `tectonic`。

环境变量 `ARKIT_LATEX_ENGINE` 可以指定 `latexmk`、`pdflatex`、`tectonic` 或 `none`（`none` 用来在有 LaTeX 的机器上试“没有引擎”的路径）。

没有引擎时 `build()` 返回 `pdf = None`、`skipped` 写明原因，并在输出目录写一个 `BUILD_SKIPPED` 文件；上一次留下的 PDF 和日志会先删掉，不会被当成这一次的结果。
没装 PyMuPDF 时 PDF 照常生成，`page_images` 为空、`text` 为 None。

安装建议：Windows 装 MiKTeX，Linux 和 macOS 装 TeX Live（或 MacTeX），或者任何系统上装 tectonic。
MiKTeX 专有的命令行选项只在 `pdflatex --version` 表明自己是 MiKTeX 时才加；编译时不允许它弹窗装包，缺的宏包会作为错误报告出来，请先用它的包管理器装好。

已验证的范围：Windows 上的 MiKTeX（latexmk 与 pdflatex+bibtex 两条路径）。TeX Live 和 tectonic 两条路径按文档写了代码，没有在真实安装上跑过。

## 2. 输出

默认输出目录是论文目录旁边的 `build/`：

| 文件 | 内容 |
|---|---|
| `main.pdf` | 投稿版式的 PDF |
| `main.log` | 引擎日志 |
| `compile.json` | `ok`、`clean`、`errors`、`warnings`、`undefined_refs`、`undefined_cites`、`multiply_defined`、`overfull`、`pages`、`dims`、`engine`、`rc`、`runtime_s`、`cmd`、`skipped`；路径都是相对的 |
| `pages/pNN.png`、`text.txt` | 每页一张图（105 dpi）和带页码标记的抽取文字，需要 PyMuPDF |
| `pub/` | 仅在 `style` 为 `published` 或 `auto` 时：刊出版样式的源文件、编译目录和 `build.json` |

同一个输出目录同一时间只跑一个编译，第二个调用会等第一个结束。编译有超时（默认 600 秒），不读键盘输入。

## 3. 模板族

| 族 | 文档类 | 用于 |
|---|---|---|
| `elsevier` | `elsarticle`（数字编号参考文献） | Elsevier 期刊 |
| `ieee` | `IEEEtran` | IEEE 期刊 |
| `aiaa` | `new-aiaa`；没装时用随包的 `aiaa-fallback.sty` 近似 | AIAA 期刊 |
| `article` | `article` | 兜底：任何 TeX 安装都能编 |

`new-aiaa` 不在 CTAN 上，要从 AIAA 的作者模板里取出 `new-aiaa.cls` 等文件放进论文目录或 TeX 的本地目录；没有它时骨架自动改用近似样式，版面接近但不是官方的。

每个族的目录里有 `main.tex`、`refs.bib`、`sections/*.tex`（带 `TODO(writer)` 占位）和 `template.json`。
`template.json` 是给写作智能体和检查脚本看的版式说明：文档类和选项、参考文献样式、栏宽（画图用）、章节文件清单、交叉引用写法、AI 使用声明放哪。

**期刊用哪个族**，按顺序取第一个有的：

1. `domain/templates/<期刊id>/template.json` 里的 `family`；
2. `domain/journals.json` 里该期刊的 `family`；
3. 期刊 id 本身就是一个族名；
4. 都没有或族名不认识：用 `article`，并在 `warnings` 里说明。代码里不偏向任何期刊。

## 4. 给一本期刊加模板

在项目的 `domain/templates/<期刊id>/` 下放文件，不用改工具包。期刊 id 只能含字母和数字。

**只改几处。** 放一个 `template.json`，写上 `family` 和要改的键，其余沿用该族的值（按键逐层合并）；同目录下的其他文件会盖在族的骨架上，例如自己的 `sections/declarations.tex`。

```json
{"family": "elsevier", "class_options": "review,12pt", "bst": "elsarticle-harv"}
```

**期刊有自己的文档类。** 把它的 `main.tex`、类文件（`.cls`、`.bst`）、`sections/` 和一份完整的 `template.json` 都放进这个目录，`family` 写一个随包没有的名字；
此时整套骨架都取自这个目录。`main.tex` 里写 `{{JOURNAL_NAME}}` 的地方会换成 journals.json 里的期刊全名。照随包的 `templates/article/` 抄一份改最省事。

写好后用 `arkit latex init <期刊id> <空目录>` 和 `arkit latex build <该目录> <期刊id>` 试一次。

## 5. 刊出版样式（可选）

投稿版式多是单栏稿件样式。`style="published"` 或 `"auto"` 时，在投稿 PDF 之外再排一份接近期刊刊出样子的双栏 PDF（放在 `pub/`），成功时 `build()` 返回的 `pdf`、页面图和文字都取这一份，`submission_pdf` 仍指向投稿版。
这一步做不成（缺宏包、文档类行认不出、编译失败）不会让论文失败：退回投稿 PDF，原因写进 `warnings`。`build()` 的默认是 `submission`，因为写作循环里要反复编译；定稿时再用 `auto`。

- 随包的三个出版社族都有这个样式（`template.json` 的 `pub` 块：`adapter`、`sty`、`column_width_bp` 等）；`article` 族没有。
- 页眉写的是“Author preprint”，不冒充期刊正式版面。
- 需要的宏包：newtx（newtxtext、newtxmath）、XCharter、microtype、titlesec、caption、fancyhdr、etoolbox、lettrine、geometry、xcolor。
- 排双栏时会自动调整浮动体：过宽的图表改成跨栏、长表格改写、过长的行内公式拆行；改的是 `pub/src/` 里的副本，不动你的源文件。
- 期刊级的微调写在 `domain/templates/<期刊id>/template.json` 的 `pub.preamble` 里（一段插进导言区的 LaTeX）。

## 6. 排错

| 现象 | 原因与处理 |
|---|---|
| `skipped` 说找不到引擎 | PATH 里没有 latexmk、pdflatex、tectonic；装一个，或把它所在目录加进 PATH，再跑 `arkit latex doctor` |
| `errors` 里有 `File 'xxx.sty' not found` | 缺宏包，用 TeX 发行版的包管理器安装 |
| `undefined_cites` 不为空 | `refs.bib` 里没有这个条目，或条目有语法错（看 `compile.json` 的 `warnings` 里 bibtex 的部分） |
| `warnings` 说用了 article 版式 | 期刊的 `family` 没填或不认识，见第 3、4 节 |
| 有 PDF 但没有页面图 | 没装 PyMuPDF：`pip install "arkit[pdf]"` |
