---
name: toy-packing
domain_line: Discrete and computational geometry (spreading points, packing equal circles); purely numerical, no model is trained.
language: zh
---
# 领域包：玩具示例（点集分散）

这是 arkit 自带的最小领域包，只为 `arkit selftest` 和 `arkit demo` 服务。换成自己的领域时，照这个文件的结构重写，
并把 `journals.json` 换成真实的目标期刊。

## 领域一句话（会填进工人智能体的提示词）

Discrete and computational geometry: spreading points and packing equal circles in simple regions. Purely numerical
and geometric work; no model is trained.

## 这个领域的问题长什么样

- 给定一个区域和点数 n，求一组点，使某个几何量（最近两点的距离）最好。
- 结果能用程序打分：读一个坐标文件，算一个数。这是使用 arkit 的前提。

## 指标与词汇

- 主指标：最小两点距离（min pairwise distance），越大越好。
- 常用说法：接触图（哪些点对达到最小距离）、自由点（可以移动而不改变最小距离的点）、等圆装填。
- 结论的可信等级没有专门的分级表，按“闭式并有推导 / 数值复算 / 猜想”三档如实写。

## 期刊

只有一个虚构期刊 TOYJ，用通用模板（family = generic）。没有范文（exemplars/ 为空），所以写作环节拿不到
期刊风格画像，只按通用模板成文。真实使用时请在 `exemplars/<期刊 id>/` 放入自己有权使用的范文 PDF。

## 工具与环境

只用 Python 标准库；不需要联网、不需要 LaTeX 以外的任何外部工具。
