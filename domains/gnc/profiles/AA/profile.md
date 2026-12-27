# AA (Acta Astronautica) — empirical writing profile

> Distributed copy: every number below was measured on the source project's corpus. The per-paper files this profile cites (`cards/`, `hardstats.json`, `patterns.json`, `figstyle_index.json`) and the scripts behind them are not part of this pack; only `ranges.json` and `blacklist.json` are. The sentence-pattern files (`lexicon/`) mentioned below are left out too: they were never compared line by line with the source papers. Rebuilding the profile from your own exemplars (capability `domain`, `reprofile=true`) creates those files anew.

**Corpus.** 47 AA papers of the source project's corpus. Every one was read in full and has a card (47/47, 100% coverage). The sample is **high-citation-biased** and spans **2006–2022**. By paper_id year it splits into 19 papers ≤2012, 20 in 2013–2017 and 8 ≥2018. Eight papers carry a volume year one higher than the id (e.g. 0296_2013 is in vol. 95, 2014); the id year is used throughout. The genre mix is 29 Full Papers, 9 Surveys/Reviews, 8 Mission Descriptions and 1 Position paper. That mix is itself a finding: AA publishes many non-method papers. Two recent items, 0032_2022_AA and 0046_2021_AA, are preprint or pre-proof layouts, so their page counts are not journal pages. The ≥2018 stratum has only 8 papers, so treat its trends as indicative.

**Sources.**
- Numbers marked (H) are script counts over the paper texts, corrected with card values for n_refs/n_figs/n_tables and card paragraph counts. A second, independent script count agrees on pages, figures, tables and refs except in 6 papers, each off by 1–3 items. It differs on n_paragraphs (regex p50 29 vs card 52) and n_eqs (regex p50 2, because numbering was lost in extraction, vs card estimate 9).
- (C) marks the 47 cards.
- (T) marks script text statistics over 305,548 body words.
- (F) marks `figstyle_index.json`.
- p50 [p25–p75] is used unless stated otherwise. "Research papers" means the 29 papers of type Full Paper.

---

## 1. Macro size and layout

| metric (research papers, n=29) | p50 | p25–p75 | p10–p90 | all 47 papers p50 |
|---|---:|---:|---:|---:|
| pages (Elsevier 2-column) (H) | 12 | 10–14 | 9–16.6 | 11 |
| body words (H) | 5,817 | 5,035–7,621 | 3,406–9,321 | 5,817 |
| abstract words (H) | 182 | 145–237 | 127–293 | 190 |
| level-1 sections incl. Intro & Conclusion (H) | 6 | 5–6 | 4.8–8.4 | 6 |
| level-2 subsections (H) | 8 | 6–11 | 2–14 | — |
| paragraphs (sum of card outlines) (C) | 52 | 38–64 | 33–84 | 52 |
| figures (C) | 11 | 6–16 | 5–22 | 11 |
| tables (C) | 3 | 1–5 | 0–7 | 2 |
| displayed equations (card estimate) (C) | 19 | 7–45 | 2–61 | 9 |
| references (C-corrected) (H) | 28 | 19–36 | 16–42 | 27 (surveys: 83–427) |
| share of refs ≤5 years older than the paper (H) | 0.52 | 0.44–0.65 | 0.28–0.78 | 0.52 |

- **Trend by stratum** (all types, p50: ≤2012 / 2013–2017 / ≥2018). Pages 12 / 11 / 14, figures 8 / 12.5 / 13, tables 1 / 2.5 / 3.5, references 19 / 26 / 40.5 (H). Recent AA papers are longer and carry more figures, tables and references.
- **Components** (C, of 47):
  - Keywords: 42 (89%).
  - Acknowledgment: 31 (66%).
  - Nomenclature: 7 (15%), e.g. 0103_2010_AA, 0120_2015_AA, 0104_2015_AA.
  - Appendix: 7 (15%), e.g. 0103_2017_AA (proof and Jacobians), 0032_2022_AA, 0111_2018_AA.
  - Declaration of competing interest: 4, all in the ≥2018 stratum (0117_2021_AA, 0207_2021_AA, 0046_2021_AA, 0112_2022_AA).
  - Highlights: 1 (0046_2021_AA pre-proof).
  - CRediT, data availability, graphical abstract: 0.

  For generated papers, add Keywords (4–6), a Declaration of competing interest, the AI-use statement placeholder and an Acknowledgment for funding. Use a Nomenclature or Appendix only when the content needs it.
- **Section numbering:** Elsevier style "1. Introduction", "2.1. …", "2.2.1. …". References are numeric in square brackets, [1] and [4–7], in all 46 papers that have references. 0136_2008_AA has none.

## 2. Narrative and paragraph-level patterns

**Genre patterns** (`patterns.json`): 4 macro classes and 12 fine patterns emerged from the cards; no count was preset.

| fine pattern | n | representatives |
|---|---:|---|
| A1 Lyapunov controller + simulation | 3 | 0134_2011_AA, 0173_2011_AA, 0277_2009_AA |
| A2 Trajectory/guidance optimisation + numerical examples | 5 | 0112_2018_AA, 0103_2017_AA, 0105_2011_AA |
| A3 Navigation/pose estimation + simulation campaign | 3 | 0178_2015_AA, 0120_2014_AA, 0122_2010_AA |
| A4 Algorithm/mechanism + lab/HIL experiment | 3 | 0102_2017_AA, 0120_2015_AA, 0103_2010_AA |
| B1 Tether/net/contactless dynamics modelling + parametric simulation | 5 | 0198_2017_AA, 0123_2016_AA, 0104_2015_AA |
| B2 Debris-environment / collision-risk analysis | 5 | 0133_2021_AA, 0111_2018_AA, 0220_2016_AA |
| B3 VLEO aerodynamic shape optimisation + DSMC | 2 | 0032_2022_AA, 0046_2021_AA |
| C1 Demonstration mission / servicing vehicle description | 8 | 0103_2016_AA, 0245_2016_AA, 0191_2015_AA |
| C2 Concept-feasibility / operations study | 3 | 0109_2014_AA, 0106_2013_AA, 0116_2013_AA |
| D1 Technical survey by method family | 4 | 0117_2021_AA, 0207_2021_AA, 0296_2013_AA |
| D2 Programme / technology-status review, position | 4 | 0112_2022_AA, 0108_2016_AA, 0389_2013_AA |
| D3 Invited-lecture review of own research line | 2 | 0136_2011_AA, 0151_2008_AA |

A GNC-improvement paper from the benchmark will normally use **A1, A2 or A3**. The skeleton for all three is Introduction → Problem formulation/Preliminaries → Method → Simulation results → Conclusion(s), usually 5–6 level-1 sections. Representatives: 0103_2017_AA, 0134_2011_AA, 0178_2015_AA.

**Introduction** (C):
- Median length is **5 paragraphs** (research papers 5; range 2–11; surveys up to 22, as in 0112_2022_AA).
- How often each CARS move appears, out of 47:

  | move | papers |
  |---|---:|
  | establish territory | 44 |
  | purpose | 41 |
  | gap | 38 |
  | review | 30 |
  | outline paragraph | 25 |
  | explicit contributions move | 15 |

- The typical research order is territory → review (grouped by method family, 1–4 paragraphs) → gap ("However, …") → purpose ("In this paper, …") → contributions, often in the same paragraph → outline ("The remainder of this paper is organized as follows"). Examples: 0103_2017_AA, 0155_2010_AA, 0122_2010_AA, 0220_2016_AA.
- **Literature review placement:** inside the Introduction in 26/47 papers; a separate section in 5 (e.g. 0123_2016_AA "2. State-of-the-art", 0032_2022_AA); both in 9 (surveys); none in 7 (mission descriptions).

**Method sections** open with a short lead paragraph. Common moves are "state assumptions → equations → define symbols ('where …') → Remark". About half of the research papers have an umbrella section with no lead paragraph (C).

**Results sections**, typical move order: set-up with a parameter table → case 1 → case 2/robustness → comparison with a baseline → physical explanation. See 0134_2011_AA (4. Simulation and results, 6 paragraphs) and 0103_2017_AA (4. Numerical results, 6 paragraphs).

**Conclusion** has a median of **2 paragraphs** in research papers (range 1–9); 10 of the 26 with a detectable Conclusion section have one paragraph (C). Order: restate the method → key quantitative findings → optional one-sentence outlook. Future work appears in 29/47 papers (C), mostly as a single sentence. 0046_2021_AA and 0032_2022_AA give it its own section or subsection.

## 3. Contribution packaging

- **Location** (C): the last paragraph(s) of the Introduction in 24/47 papers; the abstract only in 10 (mostly missions and reviews); a separate section in 3; none in 4.
- **Form** (C): an inline sentence in **39/47**. Only 3 use a list:
  - "The main contributions of this work … are:" + list (0103_2010_AA)
  - "The contributions of this paper are …" + bullets (0198_2017_AA)
  - a numbered list (0340_2009_AA)

  The IEEE/JGCD-style numbered contribution list is therefore **atypical** for AA. Prefer 1–2 sentences: "In this paper, a [X] is proposed for [Y], which [Z]." / "The main contribution of this paper is [X]."
- **Count**: 2 in 16 papers, 1 in 14, 3 in 9, 4–5 in 3.
- **Strength** (C): moderate ("propose / develop / present") 22; mild ("investigate / study / analyse") 17; strong ("novel / first") 8.

  From the text (T): "novel" occurs in 7/47 papers (0.47 per 10k words), "for the first time" in 4/47, "new" in 38/47. "New" plus a concrete differentiator is the norm. Examples: 0103_2017_AA "we develop a new [X] method to simultaneously [Y]"; 0104_2015_AA "The major contribution … is the introduction of a new [X] which provides [Y]".
- Skeletons are in `lexicon/skel_contrib.md`: 212 entries covering contribution, conclusion and future-work moves.

## 4. Validation and analysis habits

| habit (C) | all 47 | ≤2012 | 2013–2017 | ≥2018 |
|---|---:|---:|---:|---:|
| robustness / perturbation cases | 10 | 4/19 | 3/20 | 3/8 |
| hardware / lab experiment | 10 | 3/19 | 7/20 | 0/8 |
| Monte Carlo | 6 | 3/19 | 1/20 | 2/8 |
| ablation / sensitivity on own parameters | 6 | 2/19 | 3/20 | 1/8 |
| flight data | 6 | 1/19 | 5/20 | 0/8 |
| HIL | 1 (0103_2010_AA) | | | |

- **Research papers** (n=29): a median of **3 cases or scenarios**. Baselines: 1 in 15 papers, **0 in 11**, 2 in 2, 4 in 1 (0277_2009_AA). Many AA modelling papers (B1/B2) validate by comparing with another model, an experiment or the literature rather than against competing methods. Examples: 0198_2017_AA compares mass-spring with ANCF; 0123_2016_AA compares with a parabolic-flight experiment.
- **Typical baselines:** GPOPS or another direct solver (0103_2017_AA, reporting time of flight and CPU time), a standard UKF (0178_2015_AA), a conventional SMC (0134_2011_AA), or a non-ADR reference scenario (0340_2009_AA).
- **Metrics** (C): domain-physical quantities dominate, with units:
  - control/estimation: settling or convergence time, steady-state attitude and position error, control torque and chattering, RMSE/MAE;
  - trajectory: Δv in m/s, time of flight, CPU time;
  - environment and drag studies: number of objects, collision probability, lifetime in days and %.
- **Quantitative expression** (C): 140 extracted, 31 of them percentages. Typical forms: "converges within [N] s", "reduced by [N]% to [M]", "is less than [N] deg", "an order of magnitude", "in good agreement with". From the text (T): "reduce … by [N]%" appears in 8 papers; "order(s) of magnitude" in 11; "good agreement" in 5.
- **Recommendation for generated papers:** use 2–3 scenarios (nominal plus a perturbed/robustness case) and one explicit baseline. Add a Monte Carlo table if the facts support it; it is rare in the corpus but rising (2/8 ≥2018). Report numbers with units in the text.

## 5. Figures, tables and mathematics

**Figure and table kinds** (F, 759 items across 47 papers; 252 checked against page images by the Map agents):

| kind | items | papers |
|---|---:|---:|
| multi-panel line | 112 | 30 |
| single line | 109 | 25 |
| schematic | 102 | 31 |
| three-line table | 84 | 25 |
| CAD render | 68 | 18 |
| photo | 68 | 17 |
| 2D trajectory | 29 | 8 |
| parameter table | 27 | 16 |
| grid table | 27 | 11 |
| contour/heatmap | 22 | 9 |
| scatter | 22 | 11 |
| flowchart | 18 | 15 |
| block diagram | 17 | 11 |
| 3D trajectory | 16 | 7 |
| bar | 14 | 5 |

- **≥2018 shift** (share of items, ≥2018 vs all): schematic 16.5% vs 13.4%, multi-panel line 15.8% vs 14.8%, contour/heatmap 8.3% vs 2.9%, grid and parameter tables 8.3% and 7.5% vs 3.6%, flowchart and block diagram 5.3% each vs ~2.3%. Single-line plots fall to 6.0% (14.4% overall).

  Recent AA favours a **workflow schematic or flowchart early**, multi-panel results and design-space contour maps (0046_2021_AA, 0032_2022_AA, 0220_2016_AA, 0207_2021_AA).
- **Plot style** (F notes, e.g. 0102_2017_AA p11, 0103_2006_AA p6, 0032_2022_AA p10):
  - MATLAB-like line plots in coloured solid, dashed and dash-dot lines;
  - boxed legend inside the axes;
  - axis labels with units in brackets, "t [s]" or "Time (s)";
  - (a)/(b) subpanels named in the caption;
  - grids optional.

  Captions are short noun phrases ("Fig. 4. Attitude tracking error—controller (27).") with no sentence-long explanations.
- **Tables:** three-line (booktabs-like) is the majority, 84 three-line vs 27 grid (F). Parameter tables are titled "Simulation parameters" / "Initial conditions".
- **Mathematics** (C):
  - Vectors are mostly bold lower-case (20/47 papers); arrows in 5 (e.g. 0104_2015_AA, 0032_2022_AA); 18 papers have no vector notation (equation-free mission/review papers). Matrices are bold upper-case.
  - Quaternions are scalar-first, q0 or η plus ε (0134_2011_AA, 0112_2018_AA, 0173_2011_AA). The cross-product matrix is written [r×].
  - Frames are named explicitly: ECI F_i, LVLH/Hill F_l, body F_b (0277_2009_AA, 0173_2011_AA, 0103_2010_AA, 0198_2017_AA).
  - Only 4 papers use Lemma/Theorem/Proof environments (0134_2011_AA, 0173_2011_AA, 0277_2009_AA, 0104_2015_AA). Remarks appear in 0178_2015_AA and 0103_2017_AA, where the proof sits in an Appendix.
  - Lead-ins: "… is given by", "can be written/expressed as", "is defined as"; "where [X] is/denotes [Y]" after the display. The script counts are in `lexicon/collocations.md` and `skel_model_math.md` (249 entries).
- **Algorithms:** no paper uses a formal "Algorithm" float (H n_algorithms = 0). Procedures are written as "Step 1 … Step 4" prose or numbered lists (0103_2017_AA, 0178_2015_AA, 0105_2011_AA, 0120_2015_AA).

## 6. Language and rhetoric

- **Voice** (T): passive sentences are 42% of intro, 45% of method, **52% of results** and 50% of conclusion sentences. "we/our" appears in only 3.6–5.7% of sentences (median per paper 2.2%).

  Card judgement: passive/impersonal dominant in 22 papers, "we" dominant in 10, mixed in 10, institutional third person in 5 (missions). "This paper/study" as subject occurs in 5.3% of intro and 6.8% of conclusion sentences.
- **Tense** (T/C): present-dominant in every section (57–60% of sentences). Present perfect is concentrated in the Introduction (9.6%) and Conclusion (10.0%), e.g. "has been proposed" and "This paper has presented". Past tense is used for performed simulations and experiments (8.8% of results sentences). "will" is used for signposting in methods (6.4%) and for planned operations in mission papers.
- **Spelling** (C): US 30/47, UK 10/47 (European authors: 0032_2022_AA, 0046_2021_AA, 0104_2015_AA), mixed 7/47. Either is accepted; be consistent.
- **Cohesion** (T): the most frequent sentence openers, as papers using them out of 47, are However (40), Thus (23), Furthermore (21), Therefore (21), Finally (21), In addition (19), On the other hand (15), Moreover (15), In this paper (14). "Furthermore," and "Moreover," are normal in AA and are not blacklisted.
- **Hedging** (T, `lexicon/hedge_scale.md`):

  | item | papers | per 10k words |
  |---|---:|---:|
  | may | 41 | 9.2 |
  | show | 43 | 18.7 |
  | demonstrate | 32 | 4.2 |
  | significant(ly) | 30–36 | 5.1 |
  | approximately | 24 | 1.9 |
  | outperform | 0 | — |
  | superior | 4 | — |
  | excellent | 7 | — |

  Claims are evidential ("Fig. [N] shows that …", "It can be seen that …"). "guarantee" and "prove" appear only alongside a Lyapunov proof.
- **Limitations — corpus fact versus pipeline rule.** 34 of 47 AA papers mention limitations briefly in their own words, usually one clause in the Conclusion or Results (e.g. 0122_2010_AA, 0111_2018_AA, 0296_2013_AA). 13 state none. The pipeline rule in SPEC §6 still applies: no limitation or disclaimer sentences in generated text. The rule is stricter than AA practice, but it does not make the text look un-AA, because 13/47 papers (e.g. 0134_2011_AA, 0103_2017_AA, 0173_2011_AA, 0178_2015_AA) state none.
- **Register:** AA tolerates some informal items: "a lot of" in 4 papers, "actually" in 17, contractions in 3, all in non-native or institutional papers. Generated text should not imitate these; they are in `blacklist.json` where rare.

