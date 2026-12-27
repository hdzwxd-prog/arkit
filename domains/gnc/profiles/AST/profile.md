# AST (Aerospace Science and Technology, Elsevier) — empirical writing profile

> Distributed copy: every number below was measured on the source project's corpus. The per-paper files this profile cites (`cards/`, `hardstats.json`, `patterns.json`, `figstyle_index.json`) and the scripts behind them are not part of this pack; only `ranges.json` and `blacklist.json` are. The sentence-pattern files (`lexicon/`) mentioned below are left out too: they were never compared line by line with the source papers. Rebuilding the profile from your own exemplars (capability `domain`, `reprofile=true`) creates those files anew.

**Corpus composition.** 81 AST papers of the source project's corpus. They are **highly cited (101–359 citations)** and published **2006–2022**: ≤2012 has 10 papers, 2013–2017 has 29, ≥2018 has 42. The topics are GNC-heavy: quadrotor/UAV control, spacecraft attitude/formation, missile guidance, and multi-UAV planning. The profile describes how *successful* AST papers in this sub-field were written up to 2022, not the journal's average or its 2023+ practice. Statistics give period strata where the period matters.

**Sources and methods.** Hard counts come from two independent script parses of the paper texts, called shared and local below. The two agree exactly on pages, figures, tables and references for all 81 papers. They differ on body words, because the shared script counts fewer words (median 4802 vs 5864), and on paragraph and appendix counts. Shared and local page/figure/table counts also match the agent-read cards for 81/81 papers. Structure, moves, validation and figure styles come from `cards/*.json`: 81/81 papers, each read in full by sub-agents with 2–3 page images viewed. Lexical rates come from regex counts over 0.48 M words of body text. Notation: "n/81" means papers; "pN" means percentile.

---

## 1. Macro volume and layout

| metric | p10 | p25 | p50 | p75 | p90 | ≤2012 p50 | 2013–17 p50 | ≥2018 p50 |
|---|---|---|---|---|---|---|---|---|
| pages (double-column Elsevier) | 8 | 10 | 11 | 13 | 16 | 9.5 | 10 | 12 |
| body words (shared hardstats) | 3312 | 4037 | 4802 | 6153 | 6720 | 3775 | 4816 | 5140 |
| body words (local parse, incl. captions/inline math tokens) | 3970 | 4928 | 5864 | 6829 | 7775 | 4376 | 5557 | 6192 |
| abstract words | 105 | 129 | 160 | 193 | 222 | 123 | 159 | 177.5 |
| figures | 6 | 8 | 11 | 15 | 18 | 7.5 | 10 | 12.5 |
| tables | 0 | 1 | 1 | 3 | 4 | 0 | 2 | 2 |
| numbered equations | 20 | 26 | 39 | 49 | 68 | 42.5 | 33 | 42 |
| references | 22 | 29 | 34 | 42 | 48 | 23 | 34 | 36 |
| share of refs ≤5 years old | 0.27 | 0.44 | 0.57 | 0.67 | 0.80 | 0.35 | 0.57 | 0.59 |
| top-level sections | 5 | 5 | 5 | 6 | 6 | 5 | 5 | 5 |
| paragraphs (shared heuristic) | 21 | 25 | 35 | 42 | 51 | 23.5 | 36 | 36.5 |

- **Papers are growing.** From ≤2012 to ≥2018 the median grows from 9.5 to 12 pages, 23 to 36 references and 7.5 to 12.5 figures. Long outliers are 0161_2021_AST (23 pp), 0121_2020_AST (22 pp), 0170_2021_AST (21 pp) and 0144_2020_AST (20 pp). The two surveys have 86 refs (0120_2018_AST) and 106 refs (0144_2019_AST).
- **Paper type.** Cards classify 79/81 as Full Paper. There is 1 Survey (0120_2018_AST) and 1 technology review (0144_2019_AST). No Engineering Notes or Correspondence exist in this corpus.
- **Components** (hardstats/cards):
  - Keywords: 80/81.
  - Nomenclature: 8/81 (0102_2016, 0103_2021, 0111_2008, 0141_2017, 0144_2019, 0172_2020, 0206_2017, 0288_2019).
  - Appendix: 19/81 by cards. Heading match gives 13/81 (shared) or 20/81 (local). It is used for long proofs or derivations, as in 0113_2015_AST, 0206_2017_AST and 0163_2018_AST.
  - Declaration of competing interest / conflict-of-interest statement: 0/10 for ≤2012, 28/29 for 2013–2017, 39/42 for ≥2018. This is standard after 2013.
  - Acknowledgments: 61% (by text match). They usually name NSFC grants: the trigram "natural science foundation" appears in 49/81 papers.
  - CRediT statement: 1/81. Data availability: 2/81.
  - Highlights and graphical abstract: 0/81 in the PDFs. Elsevier collects highlights separately, so they are not a measurable writing feature here.
- **Section headings** use Arabic numbering "1. Introduction", "2.1. …". The final section is "Conclusion" (42) or "Conclusions" (31), occasionally "Concluding remarks". The results section is usually "Simulation results" (15), "Simulation" (11), "Numerical simulations", or "Simulation and analysis".

## 2. Narrative and paragraph-level patterns

- **Skeleton.** The modal outline has 5 top-level sections:
  1. Introduction
  2. Problem formulation / Mathematical model / Preliminaries
  3. Controller (guidance law / algorithm) design, with stability analysis inside or as its own section
  4. Simulation results
  5. Conclusion(s)

  Card median is 5 top-level sections (p25–p75: 5–6). `patterns.json` lists 14 fine patterns under 6 macro classes:

| macro | fine patterns (n) | representative (newest first) |
|---|---|---|
| Controller design with Lyapunov proof | Observer/ESO composite (15); finite-time / terminal SMC (14); NN-approximation adaptive (5); prescribed performance (3); optimal/MPC/geometric spacecraft (4) | 0103_2021, 0199_2020, 0172_2020; 0164_2022, 0113_2022, 0111_2021; 0123_2022, 0161_2021; 0151_2019, 0113_2018; 0144_2017, 0132_2016 |
| Guidance law design | single-missile impact angle/time (5); cooperative multi-missile (3) | 0163_2018, 0122_2015; 0163_2021, 0206_2017 |
| Multi-agent cooperative control | consensus multi-UAV formation (6); spacecraft formation/synchronization (3) | 0170_2021, 0121_2020; 0108_2021, 0110_2017 |
| Planning and decision algorithms | metaheuristic path/mission planning (7); field-based path planning (5); task assignment/game/RL (4) | 0150_2022, 0247_2020; 0117_2021, 0171_2020; 0205_2020, 0144_2020 |
| Navigation / estimation / test systems | (5) | 0167_2021, 0102_2019, 0269_2010 |
| Survey | (2) | 0144_2019, 0120_2018 |

  The control-design macro covers 41/81 papers and is the default AST GNC paper.

- **Introduction.** It has a median of 6 paragraphs (p25–p75: 5–7). Literature review sits inside the Introduction in 75/81 papers; a separate "Related works" section appears only in 0102_2019_AST and 0120_2018_AST. Moves, counted per paper from cards:
  1. **Establish territory** (P1 in 28+ papers; 64/81 overall). Opens with "In recent years," (13 papers sentence-initial), "With the development of" (8), or an application list.
  2. **Review by method family** (55). One paragraph per family, each cited "[Author] et al. [N] proposed …" or "In [N], …"; "In [N]," is the top intro opener at 36 papers. Each paragraph ends with a drawback.
  3. **Gap** (76). "However, …" opens 34 papers' gap sentences. The gap names a property: chattering, asymptotic-only convergence, a priori disturbance bounds, singularity, actuator saturation.
  4. **Purpose** (78). "Motivated by the above discussion(s)," (12 papers) and "In this paper," (26 papers in the Introduction).
  5. **Contributions** (≈60). See §3.
  6. **Outline** (68). This is the last paragraph in 60/81 papers: "The rest/remainder of this paper is organized as follows" (21/17 papers).
- **Design sections.** The sequence is model → assumptions/lemmas → law → Theorem + proof → Remarks.
  - Median counts: 1 Assumption, 1 Theorem, 2 Remarks. Remarks appear in 60% of papers, Lemmas in 41%.
  - Recent papers stack ≥4 Remarks to argue novelty and parameter tuning: 0108_2021, 0113_2018, 0123_2022, 0151_2019, 0161_2021, 0164_2022, 0170_2021.
  - Long proofs go to an Appendix (0113_2015_AST, 0206_2017_AST, 0122_2015_AST).
- **Results sections.** They open with "In this section, …" (34–36 papers), then a parameter list or table ("The parameters of …", 10 papers), then figure-by-figure description: "Fig. N shows the …" (28 papers), "It can be seen (from Fig. N) that" (16), "As shown in Fig. N" (14). Each case closes with a comparison sentence.
- **Conclusion.** It is one paragraph in 61/81 papers. It opens with "In this paper," (21 papers) or "This paper has investigated …", restates the method and the guaranteed property, then states that simulation results demonstrate effectiveness. The cards record a future-work move in 39/81 conclusions, usually one neutral sentence ("In future work, …", "Future work will focus on …"). This is the only accepted place for forward-looking text.

## 3. Contribution packaging

- **Form.** In-paragraph 43/81, numbered list 20, bullet list 10, none 8. Lists rise with time:

  | period | numbered or bullet list |
  |---|---|
  | ≤2012 | 0/10 |
  | 2013–2017 | 7/29 |
  | ≥2018 | 23/42 (numbered 14, bullets 9) |

  Numbered-list examples: 0163_2021_AST, 0161_2021_AST, 0123_2022_AST, 0113_2018_AST, 0199_2020_AST. Bullet examples: 0164_2022_AST, 0111_2021_AST, 0106_2019_AST.
- **Count.** 3 items is modal (37/81), then 4 (16) and 2 (13). ≤2012 papers typically state 1–2 contributions.
- **Position.** The last or penultimate Introduction paragraph, immediately before the outline paragraph (≈45 papers by card description). Lead-in: "The main contributions of this paper are (summarized) as follows:" (sentence-initial in 14 papers).
- **Strength.** Card judgements: moderate 36, modest 23, strong 22.
  - "novel" appears in 47/81 papers (3.4/10k words) and "new" in 63/81, so neither is blacklisted.
  - "for the first time" appears in only 8 papers.
  - "To the best of our/the authors' knowledge" is rare in this corpus: 2/81 papers (0108_2021_AST, 0154_2016_AST). Novelty is argued by comparison with prior work instead.
  - Items are typically comparative ("Different from/Unlike [refs], the proposed [X] does not require [Y]") and property-based (finite-time, chattering-free, no a priori bound, singularity-free).
- Skeletons: `lexicon/skel_contrib.md` (314 merged entries).

## 4. Validation and analysis habits

- **Simulation-only is the norm.** 74/81 papers use simulation only. Exceptions: flight tests 0117_2021, 0172_2020, 0243_2006, 0124_2006; HIL 0167_2021; SIL 0170_2021; lab experiment 0269_2010.
- **Cases and baselines.** Median 2–3 simulation cases (≥2018 modal 3) and a median of 1 baseline. 18/81 papers have no baseline: the older papers and the formation papers. Baselines are generic: conventional SMC, PID/PD, linear sliding mode, PNG, "the method in [N]", or competing metaheuristics (PSO/GA/GWO) in planning papers.
- **Robustness.** Disturbance, uncertainty, fault or parameter variation is tested in 56/81 papers.
- **Monte Carlo.** 16/81 overall; 11/42 for ≥2018. It is concentrated in planning/learning papers and prescribed-performance attitude control (0103_2018, 0113_2018). Planning examples: 0150_2022, 0247_2020, 0210_2017, 0137_2016.
- **Ablation-style "with/without component" comparison.** 17/81, e.g. 0161_2021 and 0199_2020.
- **Quantification.** Mostly figure-based qualitative description plus selected numbers: settling/convergence time, steady-state error magnitude, miss distance, impact angle error.
  - 43/81 papers include a numeric comparison table.
  - Percentage-improvement statements appear in 17/81, mainly planning/RL papers: 0247_2020_AST ("X%, Y% and Z% better than"), 0144_2020_AST, 0205_2020_AST.
  - Top metrics in cards: convergence time, settling time, control torque/input (often a chattering check), tracking error, miss distance, LOS rate, planning time.
- **Proof tools.** Most common are Lyapunov and finite-time Lyapunov; fixed-time, UUB, barrier Lyapunov and Barbalat also appear. 21 cards report no Lyapunov proof, mainly the planning/navigation/survey papers.

## 5. Figure, table and math conventions

- **Figure kinds** (1152 entries in `figstyle_index.json`):

  | kind | entries |
  |---|---|
  | multi-panel line | 375 |
  | line | 205 |
  | schematic/geometry | 181 |
  | three-line table | 145 |
  | 3-D trajectory | 62 |
  | block diagram | 58 |
  | 2-D trajectory | 30 |
  | photo | 24 |
  | flowchart | 21 |
  | algorithm box | 18 |
  | bar | 10 |

  Figure kinds used by ≥25% of the ≥2018 papers: schematic/geometry 83%, three-line table 83%, multi-panel line 81%, block diagram 55%, single line 50%, 3-D trajectory 31%, flowchart 26%. Block diagrams of the closed loop grow over time: 10% (≤2012), 34% (2013–17), 55% (≥2018).
- **Plot style** (from 672 line/trajectory notes):
  - Time-history panels are stacked 3×1 per channel (roll/pitch/yaw, x/y/z) or arranged 2×2. Subfigures are labelled (a)(b).
  - Methods are distinguished by solid/dashed/dotted/dash-dot lines in red/blue/black/green; these are MATLAB default-looking plots.
  - The legend is boxed and placed in the upper right.
  - Zoom-in insets of steady state or terminal phase appear in 13% of plot entries; they are a recent signature: 0112_2018, 0123_2022, 0164_2022, 0163_2021.
  - Background grids are rare.
- **Tables.** Three-line tables for simulation parameters, often split into two Parameter/Value column pairs side by side (0121_2020_AST, 0103_2019_AST). Comparison tables list settling time / steady-state error by method and case.
- **Math.**
  - Vector notation: plain 39/81, bold 28, mixed 11, arrow 3. Among ≥2018 papers, 18/42 use bold vectors.
  - Attitude parameterization: Euler angles in 30 papers (quadrotor, missile); quaternion in ≥10 and MRP in 7 (spacecraft).
  - Frames are named "inertial frame / body-fixed frame (/ desired frame)".
  - Equation lead-ins (see `skel_model_math.md`): "… can be described as", "is given by", "Differentiating [X] with respect to time yields", "Substituting (N) into (M) yields", "Consider the following Lyapunov function candidate". "one can obtain" appears in 14 papers.
  - Proofs end with "This completes the proof" or □.
  - Assumptions, Lemmas, Theorems and Remarks are numbered separately.

## 6. Language and rhetoric

- **Person and voice.** "we" occurs at 0.6/1k words in the Introduction and 3.2/1k in design sections, and declines over time: 4.4 (≤2012), 3.0 (2013–17), 1.5 (≥2018) per 1k words. 11/81 papers never use "we".
  - The abstract is 0.76 passive constructions per sentence. It uses "In this paper, a [X] is proposed …" (17 papers open with "In this paper,"), "This paper proposes/investigates/presents" (5–6 each), and closes with "Finally, (numerical) simulation results are presented/provided to demonstrate …" ("Finally, the" opens a sentence in 11 abstracts).
- **Tense.** The Introduction mixes present perfect for the field with simple past for cited works; its was/were share is 11.6%, highest of all sections. Design and results sections use present tense. The conclusion uses present perfect or past for what the paper did ("has been proposed"). Details: `lexicon/tense_voice.md`.
- **Cohesion.** Frequent connectives: "However," "Moreover," and "Furthermore," (each in >40 papers), "In addition,", "Therefore/Thus/Hence", "Then,", "Finally,", and "Note that" / "It should be noted that" (18 papers). "Firstly/Secondly" appears in 41 papers. Details: `lexicon/cohesion.md`.
- **Hedge profile.**
  - Level-5 terms ("guarantee" 61/81 papers, "ensure" 60/81, "it is proved" 38/81) dominate abstracts and conclusions.
  - Level-4 "demonstrate/verify the effectiveness" is the standard result claim; "verify/demonstrate … the effectiveness" occurs in 68/81 papers (155 occurrences).
  - Boosters are common: "obviously" in 30 papers, "significantly" in 33, "superior(ity)" in 31.
  - Tentative modals sit mainly in gap paragraphs ("may lead to …"). Own results are not hedged.
  - Details: `lexicon/hedge_scale.md`.
- **What AST does not do** (from `blacklist.json`, 76 patterns, each with measured AST frequency; 48 of them occur 0 times in the 81 papers):
  - Generic AI-tone vocabulary: delve, tapestry, pivotal (1 paper), leverage (0), showcase (0), landscape (0), em-dash (3 papers, 4 occurrences).
  - Limitation or disclaimer paragraphs: "limitations of this work" 0–1 papers, "beyond the scope" 0, "needs to be validated" 1.
  - Over-hedging: "could potentially" 2, "it seems that" 2.
  - Several items one might expect to flag are actually common in AST and were therefore **not** blacklisted. Examples:
    - "Firstly" (41 papers)
    - "to some extent" (10)
    - "remarkable/remarkably" (12)
    - "perfectly" (17)
    - "Lastly" (5)
    - "a lot of" (9)
    - "furthermore", "moreover", "novel", "utilize", "effectiveness", "significantly"
- **Lexicon sizes** (merged, de-contented skeletons with source ids, plus corpus-mined openers):

  | file | entries |
  |---|---|
  | skel_intro.md | 470 + 80 openers |
  | skel_contrib.md | 314 + 22 |
  | skel_model_math.md | 572 + 120 |
  | skel_results.md | 659 + 106 |
  | skel_citation.md | 110 + 21 measured constructions + 37 openers |
  | skel_algorithm.md | 55 + 10 |
  | cohesion.md | 100 devices + 80 openers |
  | collocations.md | 64 curated + 120 auto + 120 trigrams + 100 bigrams |
  | hedge_scale.md | 46 expressions |
  | tense_voice.md | 13 features × 6 sections |

## Caveats for downstream use

- Paragraph counts are heuristic: shared p50 = 35, local 32. Equations break PDF text, and the two parsers disagree on body-word definition. `ranges.json` takes its p10–p90 intervals from the shared hardstats. Use card per-section paragraph counts for layout targets.
- `n_eqs` counts numbered equations only.
- Section-class assignment for lexical rates uses heading keywords. Rates for "model" vs "method" are approximate.
- Skeleton `df` counts attest that the literal anchor exists in the corpus; for most skeletons df = 1 (the source paper). Frequency of a *scene-level* frame is better read from the corpus-mined openers.
- Year strata are small (≤2012: n = 10). Treat ≤2012 figures as indicative only.
