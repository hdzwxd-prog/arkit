# IEEE Transactions on Aerospace and Electronic Systems (TAES) — empirical writing profile

> Distributed copy: every number below was measured on the source project's corpus. The per-paper files this profile cites (`cards/`, `hardstats.json`, `patterns.json`, `figstyle_index.json`) and the scripts behind them are not part of this pack; only `ranges.json` and `blacklist.json` are. The sentence-pattern files (`lexicon/`) mentioned below are left out too: they were never compared line by line with the source papers. Rebuilding the profile from your own exemplars (capability `domain`, `reprofile=true`) creates those files anew.

**Corpus composition (read first).** 107 TAES papers of the source project's corpus, all with full text and page images; every paper has a card in `cards/` (107/107). The set is **citation-selected** (cites p10/p50/p90 = 109/145/244), so it represents *successful* TAES papers, not the average submission. Years 2006–2025, concentrated in 2006–2022 (2023–2025: 7 papers). Strata used throughout: **≤2012 n=33, 2013–2017 n=35, ≥2018 n=39**. Topic mix is GNC-heavy: 53/107 are Lyapunov-style control/guidance papers (class A), 27 estimation/navigation/GNSS (D+E), 16 optimization/planning (C), 7 analytical guidance/games (B) — radar/signal-processing TAES papers are under-represented relative to the journal. 20/107 text files are accepted-manuscript (single-column preprint) layouts; page counts below use the 87 final typeset papers. Numbers come from script counts over the paper texts, the 107 cards and body-text scripts. TCST/AUT/TAC were not used for any statistic here.

Use the **≥2018 stratum** as the target style for a new paper; use the full-corpus p10–p90 as the acceptable envelope (`ranges.json`).

---

## 1. Macro volume and layout

| Metric | p10 | p50 | p90 | ≥2018 median | source |
|---|---|---|---|---|---|
| Pages (final typeset, n=87) | 10 | 14 | 18 | 13 | hardstats/ranges |
| Body words | 3,295 | 5,496 | 8,753 | 5,064 | hardstats |
| Abstract words | 72 | 124–126 | 201 | 123 | hardstats |
| Level-1 sections (incl. Intro & Conclusion) | 5 | 6 | 7.4 | 6 | hardstats |
| Subsections | 3 | 7 | 12 | — | hardstats |
| Paragraphs (heuristic) | 21 | 37 | 59 | — | hardstats |
| Figures | 5 | 11 | 17 | 11 | hardstats |
| Tables | 0 | 1 | 4 | 2 | hardstats |
| Numbered equations | 16 | 36 | 68 | 40 | hardstats |
| References | 17 | 32 | 48 | **38** (p10–p90 29–52) | hardstats |
| Share of refs ≤5 years old | 0.18 | 0.50 | 0.78 | **0.46–0.85** (p10–p90) | hardstats |

- References grew with time: median 23 (≤2012) → 33 (2013–17) → 38 (≥2018); recency share p50 rose from ≈0.3 to ≈0.65. A new paper should cite ≈35–45 works with ≥half from the last 5 years.
- Article types (cards): Full Paper 96, Technical Correspondence/Letter 10 (e.g. 0194_2021, 0195_2021, 0127_2021, 0202_2013, 0136_2012), Engineering Note 1 (0114_2019).
- Components (cards): author biographies 88% (TAES prints bios with photos); funding statement 63% (≥2018: 87%); Appendix 28% (≥2018: 15%) — used for long proofs (0122_2021, 0150_2021, 0210_2015); Acknowledgment 25% (≥2018: 13%; funding moved to the first-page footnote); Nomenclature 6.5% (0125_2025, 0124_2021, 0103_2018, 0109_2017, 0150_2014); Index Terms 15% (only in accepted-manuscript layouts — the final TAES typeset shows none); Highlights 0%.
- Conclusion length: one paragraph in 68/107 papers (64%), two in 22.

## 2. Narrative and paragraph-level paradigm

**Pattern classes** (`patterns.json`, two-level, emerged from cards): A. Lyapunov design–prove–simulate (53: A1 spacecraft attitude/orbit control 17, A2 quadrotor/multi-UAV control 15, A4 constrained homing guidance 9, A3 DOBC/HOSM flight control 5, A5 interval/reliability control 2); B. analytical optimal guidance & games (7); C. optimization/learning/planning (16: C1 convex/indirect trajectory optimization 4, C2 DNN guidance 2, C3 UAV mission/path planning 10); D. estimation & navigation (21: D1 INS/GNSS/KF 10, D2 sensor-based navigation & calibration 9, D3 LEO opportunistic-navigation letters 2); E. GNSS signal/integrity analysis (15: E1 receiver tracking analysis 7, E2 integrity/RAIM 5, E3 spoofing detection 3). In ≥2018, A dominates (≈60% of the stratum).

**Canonical outline (class A, ≥2018)**: I. Introduction → II. Preliminaries and Problem Formulation (model, assumptions, lemmas) → III. [Controller/Guidance Law] Design (and Stability Analysis, sometimes its own section) → IV. Simulation Results (or Numerical Simulations) → V. Conclusion. Example: 0242_2024 (I. Introduction / II. Preliminaries and Problem Formulation / III. Design of Position Subsystem / IV. Design of Attitude Subsystem / V. Simulation Results / VI. Conclusion); 0182_2023; 0118_2023. Most common level-1 titles: INTRODUCTION 107, CONCLUSION(S) 62+, SIMULATION RESULTS 15, PROBLEM FORMULATION 9, PRELIMINARIES 8.
Classes D/E add model sections (signal model, error model, coordinate systems) and real-data/experiment sections (0194_2021: Received Signal Model → Proposed Framework → Experimental Results); C3 papers add a "Related Work" section (0119_2022, 0113_2022, 0104_2019).

**Introduction** (cards): median 7 paragraphs (mode 7; IQR 5–8). CARS moves (sum over all intros): review 206, establish territory 141, gap 99, purpose 86, outline 84, contributions 84. Most frequent collapsed sequences:
1. territory → review → gap → purpose → contributions → outline (12 papers; e.g. 0242_2024 style)
2. territory → review → gap → contributions → outline (9)
3. territory → gap → purpose → outline (5) and territory → review → purpose → outline (5) — older, contribution-less intros (≤2012)
4. territory → review → gap → review → contributions → outline (4) — "review-gap cycles" per sub-problem (common in A2/A4).
Literature review is inside the Introduction in 89/107 papers (83%); a separate Related-Work section in 14 (5 separate-only + 9 both). Review paragraphs are organised by approach family, each ending with its shortcoming ("However, …"), and cited with grouped numeric brackets ("[3]–[7]") or author-named ("Wang et al. [12] proposed…", rising in ≥2018).
The outline paragraph ("The rest of this article is organized as follows.") is present in 84 intros; 18 of 39 ≥2018 papers use the "rest/remainder of this article" wording.

**Body sections** (most frequent non-intro moves over all cards): result description 248, simulation setup 177, remark 160, stability proof 133, comparison 132, design step 116, physical explanation 115, summary 113, system model 95, assumption 86, derivation 85, algorithm walkthrough 75, problem statement 72. Class-A design sections are a repeating unit *design step → control law → Theorem → Proof → Remark(s)*; Remarks (46 papers) carry discussion of parameters, singularity avoidance and comparisons with prior laws.

**Conclusion**: summary-first; future work present in 47% (≥2018: e.g. 0242_2024, 0118_2023, 0128_2023); 22% (24 papers) also contain a one-clause limitation, almost always converted into the future-work sentence ("However, [X] is not considered; future work will …" — 0153_2017, 0112_2023, 0215_2017, 0127_2021). No paper has a Limitations section, and explicit limitation vocabulary is rare (see blacklist: "a limitation of/is" 2/107, "limitations of this work" 0/107). For this pipeline (SPEC §6) keep only the future-work clause.

## 3. Contribution packaging

- Location: end of Introduction in 90/107 (84%), middle of intro 13, abstract-only 2 (0298_2015 style specifications), none 1.
- Form shifts strongly with year: ≤2012 inline paragraph 26/33, enumerated inline 5, numbered list 2; 2013–17 inline 22/35, enumerated 9, numbered 4; **≥2018 numbered list 24/39 (62%)**, enumerated inline 7, inline 7, bullet 1. Typical ≥2018 lead-in: "The main contributions of this article are as follows." / "…are summarized as follows:" followed by 1)–3) items (0242_2024, 0118_2023, 0128_2023, 0182_2023, 0112_2023).
- Count: mode 3 (52/107); ≥2018: 3 items 19, 4 items 10, 2 items 7, 5 items 3.
- Strength (card rating): moderate 53, strong 35, modest 19. Each item = verb of creation (propose/design/develop/construct) + what is new + property guaranteed or advantage over named prior work ("Compared with [ref], the proposed … does not require …"). "Novel" appears in 40/107 papers, concentrated in intro/contributions (52 of 92 occurrences); "to the best of our/the authors' knowledge" 9/107 (one per paper max). Full skeleton list: `lexicon/skel_contrib.md`.

## 4. Validation and analysis habits

| | all (107) | ≤2012 | 2013–17 | ≥2018 |
|---|---|---|---|---|
| Median simulation cases/scenarios | 3 | 3 | 3 | 3 |
| ≥1 baseline compared | 83% | 76% | 83% | 90% |
| ≥2 baselines | 41% | 36% | 40% | 46% |
| Monte Carlo study | 22% | 24% | 17% | 26% |
| Robustness test (uncertainty, disturbance, noise, faults) | 60% | 52% | 66% | 62% |
| Ablation / component-wise comparison | 26% | 27% | 23% | 28% |
| Real data / experiment / HIL / flight test | 23% | 39% | 14% | 18% |

- Experiments: real data 15, lab experiment 6, flight test 3, HIL 1 (0169_2017); most in estimation/GNSS (0115_2012 flight test, 0194_2021/0195_2021 real LEO signals, 0148_2008) and some ≥2018 quadrotor papers (0128_2023, 0129_2022, 0124_2021 lab/flight).
- Monte Carlo run counts are heterogeneous (100, 200, 500, 1000, 3000, 10000; e.g. 0122_2021, 0207_2021, 0120_2020, 0119_2022); MC is standard for planning/learning/estimation (C2 100%, D2 56%, C3 50%) and rare for class-A control (A1 6%, A2 7%), where robustness is shown by a few deterministic cases with uncertainty/disturbance.
- Metrics most named: convergence/settling time, miss distance, control torque/input magnitude, steady-state and tracking error, impact time/angle error, computation time, RMSE.
- **How results are claimed**: comparisons are qualitative + figure/table pointer ("It can be seen from Fig. [N] that the proposed [X] achieves faster convergence and smaller overshoot than [baseline]"); absolute numbers with units ("within about [N] s", "less than [N] m"). Percentage-improvement frames ("reduces [X] by [N]%") occur in only **1/107** papers; any "%" appears in 46/107. Comparison tables increased (table-comparison 0.24/paper ≤2012 → 0.74 ≥2018).
- Class-A papers rarely add a separate discussion section; physical explanation is folded into result paragraphs and Remarks (115 "physical explanation" moves).

## 5. Figure, table and math conventions

**Figures** (`figstyle_index.json` + `figstyle_stats.json`, 1,440 figure/table entries from 107 cards; 573 figures inspected on page images, the rest inferred from captions):
- Kinds overall: subplot-grid 319, multi-line-compare 298, line 136, geometry-sketch 118, table-param 95, 3d-traj 68, block-diagram 67, 2d-traj 67, table-result 62, table-comparison 51, photo/hardware 22, flowchart 22, scatter 23, heatmap/contour 12, map 11, bar 8, histogram 6.
- ≥2018 high-frequency kinds (per paper vs ≤2012): **subplot-grid 4.03 vs 1.61**, multi-line-compare 2.33 vs 2.73, table-param 1.13 vs 0.58, block-diagram 0.82 vs 0.58, **3d-traj 0.82 vs 0.30**, geometry-sketch 0.79 vs 0.94, **table-comparison 0.74 vs 0.24**.
- Style (inspected figures): colour lines in 68% of ≥2018 figures vs 10% in ≤2012 (≤2012: black/grey with dashed/dotted line types 75%); zoom insets 18% of ≥2018 figures (0112_2023, 0122_2020); stacked 2×1/3×1 subplots for per-axis states (0171_2021, 0150_2021); legends in ≈43% of figures; grid lines declining (41% → 11%). Typical ≥2018 result figure: MATLAB-style, 2×1 or 3×1 panels sharing time axis, solid (proposed) vs dashed/dotted (baselines), legend inside axes, inset magnifying the convergence phase.
- Engagement/geometry sketches (A4, B1: 0191_2013, 0106_2019, 0480_2007) and system block diagrams are standard first figures (Fig. 1).
- Tables: IEEE style, caption above in small caps ("TABLE I"), Roman numerals; parameter tables and comparison tables; three-line/booktabs-like rules in 53 of 181 inspected tables vs full grid in 36.
- Algorithms: pseudo-code box in 12/107 (mostly C/D classes: 0112_2023, 0119_2022, 0160_2018, 0280_2018); numbered steps in text in 41; none 54.

**Math**:
- Numbered equations p50 36 (≥2018 40); equations referenced as "(12)", "from (5) and (7)".
- Vector notation is **not uniform**: plain italic 35 papers, bold lowercase 35, mixed 18, scalar-only 14, arrows 4 (for geometric vectors with frame superscripts). ≥2018: plain 15 / bold 12 / mixed 7. Recommendation: bold lowercase vectors, bold uppercase matrices, frames named explicitly (inertial frame I, body frame B, LOS frame), consistent with A1/A2 bold users (0125_2025, 0124_2024, 0112_2023, 0122_2021).
- Theorem apparatus: Remark 46 papers, Proof 46, Theorem 43, Lemma 37, Assumption 31, Definition 14, Proposition 13 (cards). Theorem share by class: A1 82%, A2 87%, A3 100%, A4 44% (guidance laws often argue via closed-form analysis), C1 75%, B1 14%, D/E ≤22%.
- Equation lead-ins (card frequencies): "is given by" 32, "where [X] denotes" 20, "can be expressed as" 13, "is designed as" 12, "is defined as" 11, "can be rewritten as" 11, "can be written as" 8, "it follows that" 7, "Substituting (n) into (m) yields" 5. Full table: `lexicon/skel_model_math.md`.

## 6. Language and rhetoric

- **Self-reference**: "paper" → "article" switch: "In this article" 0/33 papers ≤2012, 1/35 in 2013–17, **22/39 ≥2018**; "This article proposes/presents…" 17/39 ≥2018. Use "this article".
- **Person/voice**: passive-dominant (passive ≈50–66 per 100 sentences, highest in conclusions, 75 in ≥2018 conclusions); "we" in 88/107 papers but sparse in intro (≥2018: 1.8/100 sentences) and denser in derivations (method 9.1/100: "we have", "we obtain"). "our" rare (0.7–1.9/100). Details: `lexicon/tense_voice.md`.
- **Tense**: intro present + present perfect (8.8/100) with simple past for named prior studies; method/results present; conclusion past/present-perfect ("was/has been proposed", 15.8 + 13.8 per 100).
- **Cohesion**: "However," opens 464 sentences in 97/107 papers; derivation chain Then/Therefore/Thus/Hence; additive connectives Moreover/Besides/Meanwhile rose sharply in ≥2018; caveats via "Note that" (57 papers). `lexicon/cohesion.md`.
- **Claim strength**: verbs show (87 papers) > demonstrate (74) > verify (57) > validate (36) > confirm (14); "guarantee" (68) and "ensure" (61) reserved for proven properties; "significantly" 43 papers (qualitative, no statistics); "superior/superiority" rising (5→18 papers). Weak hedges ("appear to", "to some extent", "may potentially") ≤18 papers and declining. `lexicon/hedge_scale.md`.
- **Common but often mistaken for AI tone** (kept OFF the blacklist because TAES authors use them): moreover (62 papers), ensure (61), utilize (51), furthermore (66), robust (52), significantly (43), novel (40), not only…but also (35), crucial (26), this study (27), comprehensive (17), it is worth noting (16), em dash (48).
- **Blacklist** (`blacklist.json`, 82 regexes, each with TAES count/docs): AI-tone words absent or ≤3/107 papers (delve 1, seamless 0, pave the way 0, landscape/tapestry 0, showcase 0, pivotal 3, harness 0, unprecedented 0, foster 2, notably 3, interestingly 2, …), limitation/disclaimer frames (0–2 papers), weak hedges (may/could potentially 2, arguably 0), and non-journal forms (contractions 0, "as shown in figure" 2).

## Caveats on these numbers
- Citation-selected corpus; radar/EW/signal-processing TAES topics are under-represented; 2023–2025 has only 7 papers, so "≥2018" mostly means 2018–2022.
- Card fields (moves, contribution strength, validation flags, figure kinds/styles) are model-extracted from full text by 14 parallel agents; figure-style percentages come from the 573 figures actually inspected on page images.
- Paragraph counts and passive/tense rates are heuristic regex counts on PDF text dumps; equation counts were estimated in papers with garbled math (0169_2017, 0215_2017).
- Hard counts are script counts; accepted-manuscript layouts inflate page counts (excluded from the page range).
