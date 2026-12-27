# JGCD writing profile (Journal of Guidance, Control, and Dynamics)

> Distributed copy: every number below was measured on the source project's corpus. The per-paper files this profile cites (`cards/`, `hardstats.json`, `patterns.json`, `figstyle_index.json`) and the scripts behind them are not part of this pack; only `ranges.json` and `blacklist.json` are. The sentence-pattern files (`lexicon/`) mentioned below are left out too: they were never compared line by line with the source papers. Rebuilding the profile from your own exemplars (capability `domain`, `reprofile=true`) creates those files anew.

**Corpus composition.** 219 JGCD papers of the source project's corpus. Mostly high-cited papers, years 2006–2022, heavily weighted to early years: 133 papers ≤2012, 69 from 2013–2017, 17 ≥2018 (2018–2022: 7/2/2/3/3). Types (hardstats): 172 Full Papers, 41 Engineering Notes, 6 surveys. Six files are not the typeset AIAA version (author manuscripts/preprints/thesis: 0113_2008, 0121_2009, 0134_2020, 0151_2021, 0153_2012, 0405); they are excluded from layout statistics (pages, ranges) but kept for language statistics. 0181_2008 carries a repository cover page (page counts −1).
Statements about "newer" practice rest on only 17 papers ≥2018 (all carded) and should be read as tendencies, not norms. TCST/AUT/TAC papers were **not** used in any number below.

**Data behind this profile.** Script counts over all 219 papers, 219 per-paper cards (100% coverage), corpus regex/n-gram counts over 1.9 M words, a pattern classification and a figure-style index built from the cards, `lexicon/`, `blacklist.json`.

---

## 1. Macro volume and layout

| metric (median [p10–p90]) | Full Paper (n=166 typeset) | Engineering Note (n=41) | Survey (n=6) |
|---|---|---|---|
| pages | 13 [9–18] | 6 [4–9] | 22 [14–22] |
| body words | 7,366 [4,783–10,670] | 2,947 [2,057–4,885] | 14,639 |
| abstract words | 169 [126–217] | none (Notes have no abstract) | — |
| figures | 12 [6–19] | 7 [2–11] | 10 |
| tables | 2 [0–5] | 0 [0–2] | 0 |
| numbered equations | 47 [20–86] | 29 [14–54] | 28 |
| references | 32 [16–52] | 15 [8–26] | 114 |
| top-level sections | 6 [5–8] | 5 [5–7] | 6 |
| share of refs ≤5 yr old | 0.38 | 0.43 | 0.30 |

- **Growth over time (Full Papers):** pages 12 → 14 → 14, references 26 → 40 → 42, tables 1 → 2 → 3, equations 45 → 49 → 56, subsections 7 → 9 → 12 (≤2012 → 2013–17 → ≥2018). Recent-reference share jumps to 0.59 for ≥2018 papers (n=10). Engineering Notes grew from 6 to 8 pages and 12 to 25 refs (n=5 ≥2018). Use `ranges.json` (`full_paper_ge2013` block) when targeting a current submission.
- **Components:** Nomenclature 37% overall (Full Paper 42%, Note 5%), falling from 50% (≤2012) to 20% (≥2018 Full Papers); Appendix 37% (Full Paper 42%); Acknowledgments 68% (72% / 49%); **Keywords and Highlights: 0/219**; AI-use/other statements: 1 card. Conclusions section is always last (205 "Conclusions", 6 "Conclusion").
- **Section numbering:** Roman numerals for sections (I. Introduction …), capital letters for subsections (A., B.), numbered inline headings below that. References in AIAA bracket style ([N]) in 201/219 papers.
- Representatives: Full Paper 0113_2022_JGCD, 0140_2019_JGCD, 0114_2021_JGCD; Engineering Note 0005_2022_JGCD, 0107_2017_JGCD, 0271_2012_JGCD.

## 2. Narrative and paragraph-level patterns

- **Clusters (patterns.json, 7 macro / 16 fine, emerging from cards):**

  | macro | n | fine patterns (n) |
  |---|---|---|
  | A. Design–Analyze–Simulate: new guidance/control law | 88 | A1 PN-family missile guidance (18), A2 sliding-mode/Lyapunov robust guidance (13), A3 spacecraft attitude/relative-motion controllers (35), A4 aircraft/UAV/flight-vehicle control (22) |
  | C. Numerical optimization and onboard algorithms | 51 | C1 convexification (12), C2 pseudospectral/collocation (10), C3 indirect/low-thrust/global trajectory optimization (20), C4 predictor-corrector/MPSP guidance (9) |
  | B. Analytical derivation papers | 27 | B1 closed-form optimal/differential-game guidance (17), B2 analytical astrodynamics/relative-dynamics models (10) |
  | D. Estimation, navigation and uncertainty | 22 | D1 filters with MC/experiments (13), D2 covariance/observability/uncertainty propagation (9) |
  | E. Hardware/flight-validated GNC | 14 | E1 (14) |
  | F. Surveys and benchmark comparisons | 11 | F1 surveys (9), F2 comparative evaluations (2) |
  | G. Modeling, concept and system studies | 6 | G1 (6) |

- **Default outline** (13 of 18 A1, 11 of 13 A2, 21 of 35 A3 papers; also the modal outline of A4/B1/C1/C3/C4): `I. Introduction → II. Problem Formulation (engagement/dynamics model) → III–IV. Law/Method design (+ analysis of properties) → V. Numerical Simulations/Results → VI. Conclusions (→ Appendix)`. C2/C3/D papers often skip a separate formulation section (`Introduction → Method → Results → Conclusions`).
- **Introduction moves** (219 cards): establish territory 97%, review 95%, purpose 91%, gap 88%, contributions 71%, roadmap 68%, application motivation 62%. Two dominant chains (16 and 15 papers): `territory > application > review > gap > purpose > contributions > outline` (e.g., 0132_2022_JGCD, 0142_2019_JGCD, 0101_2018_JGCD) and `territory > review > gap > purpose > contributions > outline` (0113_2022_JGCD, 0111_2021_JGCD, 0114_2021_JGCD). Intro length: Full Paper 7 paragraphs [4–9], Note 4 [2–7].
- **Literature review is integrated into the Introduction** in 186/219 papers (84.9%); 25 have review both in intro and a later background section; only 5 have a stand-alone review section (mostly surveys: 0205_2017_JGCD, 0226_2017_JGCD, 0356_2012_JGCD). Organization is method-by-method with author-named citations ("Name et al. [N] developed …").
- **Gap** almost always opens with sentence-initial *However,* (91% of papers) and names a concrete deficiency (requires time-to-go estimate, ignores actuator limit, needs linearization, computational burden).
- **Method sections**: problem statement → assumptions → derivation (prose with "can be written as", "Substituting Eq. (N) into …") → properties/special cases → remarks. Theorem/Lemma/Proof blocks are used in 25–33% of papers, concentrated in A2/A3/A4/C1; analytic guidance papers (A1/B1) argue in prose.
- **Conclusions**: 1 paragraph (Notes) or 2 (Full Papers), present-perfect opener "A [X] has been developed …" then findings in present tense; future-work sentence in 38%. Numbered-finding lists are rare.
- Representatives: A1 0113_2022_JGCD / 0160_2017_JGCD; A3 0101_2018_JGCD; C1 0140_2019_JGCD; C3 0132_2022_JGCD; D1 0114_2015_JGCD; E1 0142_2016_JGCD.

## 3. Contribution packaging

- **Location**: last 1–2 paragraphs of the Introduction, after the gap; sometimes echoed in the abstract.
- **Form**: inline paragraph 81% (177/219), numbered list 8% (18: 16 Full Papers + 2 Notes, spread over all periods; recent examples 0113_2022_JGCD, 0114_2021_JGCD, 0133_2018_JGCD, 0640_2017_JGCD, 0114_2015_JGCD), no explicit statement 11% (24; analytical/older papers, e.g., 0106_2020_JGCD, 0115_2018_JGCD).
- **Count**: median 3 points [1–4] (Notes: 2).
- **Strength**: moderate 49%, strong 38%, modest 13%; strong share rises 32% (≤2012) → 45% (2013–17) → 59% (≥2018). Strong-but-native forms: "The main contributions of this paper are …", "Unlike [existing laws], the proposed [law] does not require …". "novel" in 31% of papers; "to the best of the authors' knowledge" in 4%; "for the first time" in 7% — use at most once.
- **Abstract**: 169 words [126–217] for Full Papers, one paragraph; move order context → problem → method → (qualitative) result → implication. Abstracts are impersonal ('this paper' in 51%, 'we' in 9%) and seldom quantified (only 9 abstracts coded with a quantified result).
- Representative strong packaging: 0113_2022_JGCD, 0111_2021_JGCD, 0140_2019_JGCD; restrained classic: 0005_2022_JGCD, 0271_2012_JGCD.

## 4. Validation and analysis habits

| (cards, share of papers) | all (219) | ≤2012 (133) | 2013–17 (69) | ≥2018 (17) | Full Paper | Note |
|---|---|---|---|---|---|---|
| numerical cases/scenarios (median [p10–p90]) | 3 [1–7] | 3 | 3 | 3 | 3 [2–8] | 2.5 [1–6] |
| baselines compared (median) | 1 | 1 | 1 | **2** | 1 | 1 |
| ≥1 baseline | 72% | 63% | 81% | **100%** | 77% | 62% |
| Monte Carlo | 24% | 22% | 19% | **59%** | 28% | 12% |
| robustness/uncertainty test | 48% | 47% | 45% | 71% | 52% | 40% |
| parameter sensitivity | 43% | 40% | 45% | 65% | 46% | 38% |
| ablation-like (component on/off) | 17% | 18% | 16% | 18% | 21% | 7% |
| HIL / hardware | 7% | 8% | 7% | 0% | 8% | 2% |
| flight test | 6% | 8% | 4% | 0% | 7% | 2% |

- **Monte Carlo** size: median 500 runs (IQR 100–1000) among 50 cards reporting the run count; 1000 is the modal choice (14 papers) (e.g., 0140_2019_JGCD, 0142_2019_JGCD, 0134_2020_JGCD, 0138_2013_JGCD).
- **Baselines** are specific prior laws (PPN, an earlier impact-angle law, GPOPS/pseudospectral reference, standard EKF), named and cited; ≥3 baselines in e.g. 0142_2019_JGCD, 0101_2018_JGCD, 0143_2018_JGCD.
- **Metrics** (cards): miss distance, impact-angle/impact-time error, control effort (∫a² dt), lateral acceleration, settling time, control torque, CPU/computation time, number of iterations, final mass/ΔV, RMS estimation error vs 3σ.
- **Expression scale**: claims are stated as absolute values read from figures/tables ("the miss distance is below [N] m in all cases"); percentage-improvement statements ("reduces … by N%") occur in only 6% of papers; "order(s) of magnitude" in 23%. Parameters are given inline (42%) or inline + table (41%).
- Every result is paired with a physical explanation ("This is because …", 46 papers; "As expected," 54).
- Representatives: MC-heavy 0140_2019_JGCD, 0114_2021_JGCD; hardware/flight 0142_2016_JGCD, 0110_2013_JGCD, 0197_2012_JGCD; benchmark-style 0142_2019_JGCD.

## 5. Figures, tables and mathematics

- **Figure kinds** (2,704 entries in figstyle_index.json; share of carded papers using the kind): time-history subplots 74%, geometry/engagement schematic 69%, single time-history line plot 60%, 2-D trajectory 35%, parameter table 37%, three-line table 37%, results table 35%, block diagram 29%, 3-D trajectory 21%, scatter 12%, contour/heat map 11%, MC dispersion overlay 8%, hardware photo 10%, flowchart 10%, bar 6%, algorithm box 6%.
- **Recent (≥2018) high-frequency kinds** per paper vs ≤2012: line-subplots 3.8 vs 2.8, geometry schematic 2.1 vs 1.3, three-line tables 1.18 vs 0.47, results tables 1.12 vs 0.66, 3-D trajectories 0.94 vs 0.49, contour/heat maps 0.53 vs 0.21; 2-D trajectory plots decline (0.53 vs 1.05).
- **Plot style** (from the 1,074 entries whose page image was viewed by the card agents): line-style coding of compared methods (solid/dashed/dash-dot/dotted) is the norm, frequently black/gray or MATLAB default colors (blue/red); boxed legend inside the axes; dotted grid common; axis labels with units after a comma ("Time, s"; "Altitude, km"); stacked subplots sharing the time axis; zoom insets for steady-state; MC results as many overlaid thin gray/black curves. Captions are short noun phrases ("Time histories of …"), figure numbering continuous; sub-figures cited as "Fig. 3a" (86 papers; "Fig. 3(a)" in 1).
- **Tables**: AIAA three-line style; parameter tables two-column (parameter | value); results tables compare methods row-wise with units in headers.
- **Math conventions**: "Eq. (12)" in 214/219 papers, "Eqs. (3) and (4)" in 198; "Sec. III" in 168; equations introduced in running prose and followed by "where …" (181 papers); "It is assumed that" (92) / "Assume that" (100); numbered Assumption blocks only in 34 papers. Bold vectors in 3-D attitude/orbit papers, plain scalars in planar engagement papers; overdot time derivatives; frames named explicitly (inertial frame in 75 papers, body frame, LOS frame). Nomenclature list optional and declining.
- Representatives: geometry schematic + subplots 0113_2022_JGCD; MC overlays 0180_2010_JGCD; 3-D trajectories and hardware photos 0142_2016_JGCD; results/parameter tables 0140_2019_JGCD.

## 6. Language and rhetoric

- **Tense/voice** (lexicon/tense_voice.md): present tense everywhere; past for specific prior work and for what was simulated; present perfect in intro ("has received considerable attention") and conclusion opener. Passive 16–26 per 1k words in every section. 'we' accepted (149/219 cards use it) but concentrated in method sections (74% of papers) and nearly absent from abstracts (9%) and conclusions (16%).
- **Connectives** (lexicon/cohesion.md): However (91% of papers), Therefore (76%), Note that (76%), Finally (68%), Thus (64%), Furthermore (56%); "Additionally," 23%, "Notably," 3%, "Overall," 10%.
- **Hedging** (lexicon/hedge_scale.md): proof words (guarantee 61%, ensure 68%) for theorem-backed claims; "can" and "show" carry neutral reporting; speculation ("might" 35%, "seem/appear to" 27%) is limited to explanations. Stacked hedges absent.
- **Self-reference**: "this paper" / "this Note"; "the proposed [law]" usage rose sharply (median 0.11 → 1.49 per 1k words, ≤2012 → ≥2018).
- **Collocations** (lexicon/collocations.md): propose a guidance law/method/approach; demonstrate the effectiveness; guarantee convergence/stability; satisfy the terminal constraints; minimize the cost/control effort; achieve the desired impact angle; intercept the target; solve the optimal control problem; linearize the engagement kinematics.
- **What JGCD authors do not write** (blacklist.json, 85 patterns, each with measured corpus frequency; rule: ≤10/219 papers): AI-tone vocabulary (delve, leverage 8 papers, showcase, pivotal, seamless, synergy, "plays a crucial role" ...), contractions, "Section 3"/"Fig. 3(a)" styles, Chinese-English calques ("with the development of", "more and more"), stacked hedges, and explicit limitation/disclaimer passages. Caution: JGCD authors *do* state scope conditions — 37% of conclusions mention a limitation in a clause and "drawback" occurs in 54 papers — so only the rare disclaimer forms are blacklisted; SPEC §6 (no proactive limitation lists) is stricter than corpus practice.

---

## Coverage and open issues

- **Cards: 219/219 (100%).** The 12 papers whose first card run was stopped by the safety filter (batches 06 and 16: 0169_2014, 0151_2021, 0148_2013, 0114_2008, 0172_2015, 0103_2007, 0151_2015, 0119_2014, 0190_2008, 0110_2012, 0227_2008, 0105_2009) were re-carded in small batches (2–3 papers per sub-agent) with an explicit writing-analysis-only scope; all succeeded on the first retry. All card-derived numbers in this file, patterns.json, figstyle_index.json and lexicon/ are computed on 219 cards.
- Card fields are model-extracted; paragraph counts and move labels are estimates. Two card agents used journal-volume years differing from the index (index year is used throughout).
- Only ~40% of figure entries were checked against page images; the rest infer style from captions.
- ≥2018 strata are small (17 cards, 10 typeset Full Papers, 5 Notes).
