# NEBULA: implementation plan

Genesis 2.0 (CEV × ACM SVNIT) · Data & AI track · Problem Statement 03: Verifiable Data Intelligence
Input type: scanned academic records (English only) · Team of 2–3 · 4 weeks · Python · free and open-source tools only · must run on macOS and Windows

## 1. Goal

Read a scanned grade card, turn it into a checked structured record, and send anything doubtful to a human instead of guessing.

## 2. Scope

**In:** one document family, a single-page semester grade card with a course table (printed English text).

Fields: 6 header (institute name, student name, enrollment no., programme, semester, exam session), 4 per course row (course code, title, credits, grade), 3 summary (total credits, SGPA, CGPA). The exact list is `src/nebula/schema.py`.

**Out:** multi-page transcripts, other certificate types, other languages (all text is English), reading handwriting as a field (pen marks and stamps appear only as noise in hard test cases), audio.

## 3. How it works

```
scanned card
   │
   ▼
1 CLEAN ──► 2 EXTRACT ──► 3 VALIDATE ──► ROUTER
 image      fields +      schema, rules   │
            confidence    and conflicts   ├─ confident and consistent ──► accepted ─────┐
                                          └─ anything else ─► review queue ─► human ────┴─► SQLite
```

- Stages talk only through typed objects, so one stage can be reviewed, tested or replaced on its own.
- Stage 3 does not trust Stage 2. It checks values with rules that do not depend on how they were read.
- The router accepts a field automatically only under the rule written and justified in Phase 5.
- The baseline and the pipeline are scored on the same labelled test set.

## 4. Phases

| # | Builds | Done when | Tracker items |
|---|--------|-----------|---------------|
| 0 | Plan, scope, repo scaffold, tracker | Tests pass from a fresh clone | R5.1 |
| 1 | Labelled test set (30+, hard cases) and baseline | Every sample has a label that loads as a `GradeCardRecord`; every hard-case tag is in both splits; baseline scored on dev; test split stays sealed (baseline only checked on it, never scored) until Phase 7 | R4.1, R4.2 |
| 2 | Stage 1: cleaning | Cleaned output for every sample, including table grid lines and sideways pages (section 9); tests; review recorded | R1.1, R5.2 |
| 3 | Stage 2: extraction with per-field confidence | Every in-scope field has a value (or None) and a confidence on every sample; both candidate readings kept for Stage 3; tests; review recorded | R1.2, R5.2 |
| 4 | Stage 3: validation and conflict detection | Rules independent of the extractor and of its confidence; seeded contradictions flagged with no false alarms on dev; every wrong field left carries a status that asks for a human; tests; review recorded | R1.3, R2.1, R2.2, R5.2 |
| 5 | Confidence check and automation boundary | Calibration measured; rule written down with evidence; router and tests; review recorded | R1.4, R2.3, R2.4, R5.2 |
| 6 | Review app and queue | Upload, fields with confidence, queue, resolve, saved; works locally | R3.1 to R3.4, R5.2 |
| 7 | Evaluation | Baseline vs pipeline from real runs; error analysis; "What Failed" report | R4.3 to R4.5 |
| 8 | Hardening and handover | Break-it session done; README; 5-minute demo script; Q&A notes; requirement-to-evidence table | R5.3, R5.4 |

## 5. Four-week schedule

| Week | Phases |
|------|--------|
| 1 | 0, 1, 2 |
| 2 | 3, 4 (conflicts inside one card) |
| 3 | 4 (conflicts across cards), 5, 6 |
| 4 | 7, 8, swap-repos break session, demo rehearsal, buffer |

If we fall behind, cut in this order: cross-card conflicts (R2.2), then extra layout variants. Everything else in R1 to R5 stays.

## 6. Who builds, who reviews

Replace A, B, C with names. With two members, C's phases are split between A and B. Every phase is still reviewed by someone who did not build it.

| Phases | Builder | Reviewer |
|--------|---------|----------|
| 1, 7 (data, baseline, evaluation) | A | B |
| 2, 3 (cleaning, extraction) | B | C |
| 4, 5 (validation, boundary) | C | A |
| 6 (review app) | A | B |
| 8 (hardening, demo) | all | all |

Everyone must be able to explain every module in the demo, so each builder walks the others through their code at the end of the phase.

## 7. Risks

| Risk | What we do |
|------|------------|
| Reading the course table from a scan is the hardest part | Start with header and summary fields, then rows. If row parsing is unreliable, send the table to review rather than guess |
| Synthetic scans look too clean | Hard cases are made on purpose (blur, skew, noise, faded print, low resolution, phone-photo look, stamps, pen marks, sideways pages). The photo look is simulated; real printed-and-photographed samples are an optional extra |
| Tuning on the same samples we score on | Fix the dev/test split in Phase 1, before any threshold is chosen |
| OCR tools are hard to install on some laptops | Run `python -m nebula.doctor` on every machine, Mac and Windows. Tesseract is located by code (`src/nebula/tesseract.py`). The second reader, RapidOCR (PaddleOCR's models run through ONNX Runtime), installs with pip and carries its own models, so there is no second program to set up |
| Works on one laptop only | `python -m nebula.doctor` on each machine, and the GitHub Actions workflow runs the tests on Linux, macOS and Windows on every push |
| Confidence scores that sound sure but are not | Measure and calibrate against real accuracy (Phase 5) instead of only reporting them |

## 8. Working agreements

- The plain-English logic goes in each module's docstring before the code.
- Every module ships with tests. Every phase ends with a teammate review, recorded in the tracker.
- Free and open-source only. Each new dependency and its licence are logged in `docs/DECISIONS.md`.
- No real student data in the repo. Real scans, if any, live in `data/private/` (git-ignored).
- Report only numbers that were actually run, with the command that produced them.
- Update `docs/requirements.yaml` in the same commit that completes an item.
- Work on macOS and Windows alike: `pathlib` for paths, `python -m ...` for commands, UTF-8 for text files, no OS-specific code without a fallback.
- Everything is English. Do not add other languages.
- The test split stays sealed until Phase 7. Tune on dev only.

## 9. Findings so far (these feed the Phase 7 "What Failed" report)

Phase 1, dev split, baseline (Tesseract 5.3.4, psm 6, no cleaning). Command: `python -m nebula.evaluation.run_baseline --split dev`

- 52.8% of fields are read correctly. 47.2% of the fields it accepts are wrong, because the baseline never asks a human.
- Layout A (gridded table) scores 24.0%, layout B (borderless) 78.8%. On gridded cards Tesseract skips the credits and grade columns, so Phase 2 must deal with table lines.
- The sideways page (`rotated_90`) scores 0%, so Phase 2 must fix page orientation.
- Per-tag numbers rest on 1 to 4 cards each and are tangled up with the layout effect. Treat them as hints for the error analysis, not as conclusions.

Phase 2, dev split, the same reader on Stage 1 cleaned pictures. Command: `python -m nebula.evaluation.run_baseline --split dev --clean`. This is not the baseline; it isolates what cleaning alone buys.

- Field accuracy 52.8% becomes 96.1%. Wrong fields accepted: 348 becomes 29. Missed table rows: 68 becomes 0. Gridded layout A: 24.0% becomes 96.6%; layout B: 78.8% becomes 95.6%. The sideways page reads at 100% and the phone photo at 97.6%.
- The 29 wrong fields left: 11 are the right letters in the wrong case ("cc" for "CC"), 10 are misread characters (S read as 8, a stray O), 5 are nothing read (digits under a stamp ring, one blotted field), 3 are emblem junk after the institute name. Phase 3 (reading by layout) and Phase 4 (format and case rules) are where these get fixed or flagged.
- Stage 1 cannot repair a blotted field. It reports the blot (`dark_blobs`), and that field must go to a human.
- Still open: black ink is not removed (only coloured ink); an upside-down page is fixed only when Tesseract's orientation detector is confident; every setting was tuned on 21 dev cards, so the test split will show how much of the gain holds.

Phase 3, dev split, Stage 1 plus Stage 2. Command: `python -m nebula.extraction.run --split dev` (Tesseract 5.3.4, RapidOCR 3.10.1).

- Field accuracy: Tesseract alone 96.6% (25 wrong), RapidOCR alone 98.0% (15 wrong), the merged reading 98.4% (12 wrong of 737). Cards with every field right: 33.3%, 52.4% and 61.9%.
- The confidence ranks the fields well on dev: mean 0.94 on right fields and 0.21 on wrong ones, AUROC 0.988. At a cut-off of 0.5, 5.2% of fields go to a human, none of the 12 wrong ones is accepted, and 26 right fields (3.6% of the right ones) are reviewed unnecessarily.
- The engines disagreed on 35 fields. Keeping the more confident engine's value was right in 24 and wrong in 11. In 8 of the 12 wrong fields one engine had the right value, so Stage 3's rules can win some back. The other 4 were two numbers hidden by a stamp ring, the blotted CGPA, and a lowercase grade that both engines misread.
- Weak spots on dev: the stamp card (89.7%), the enrollment number (85.7%, mostly case slips like "U22Mc003"), semester and CGPA (90.5% each).
- Caution: that is 21 cards, and no wrong field was read confidently by both engines. The test split will show how often two engines share a mistake. The scores are not calibrated yet (Phase 5).

Phase 4, dev split, Stage 3 on top of the saved Stage 2 results. Command: `python -m nebula.validation.run --split dev`.

- Field accuracy 98.4% becomes 99.5% (733 of 737): 8 wrong fields fixed, 0 right fields broken, 4 still wrong.
- The statuses carry information. Fields marked `ok` (701), `normalized` (16) or `resolved_by_rules` (10) were all right: 727 of 727. Marked `ambiguous`: 7 fields, 6 right. `invalid` (2) and `missing` (1) were all wrong.
- All 4 wrong fields left carry a status that asks for a human: a stamp-covered SGPA and CGPA, a blotted CGPA, and one "Engincering" where both readings looked valid. None slips through as trusted. Stage 3 also sends 6 right fields to a human unnecessarily (the right ones among the ambiguous), mostly course titles where one engine dropped a trailing "I".
- Contradictions: 4 of 4 seeded kinds found (a wrong SGPA, a wrong credit total, a re-issued card that disagrees with the original, a CGPA that disagrees with the history). The duplicate scan, the control, was not reported. 0 false alarms. One of the 4 was labelled a reading problem rather than a document problem because a field involved was shaky, so that label is a hint, not a verdict.
- It also offered one suggestion for a human to confirm: the stamp-covered SGPA, recomputed from the courses as 8.07, which was exactly right.
- Caution: that is 21 cards with one seeded example of each contradiction, so "4 of 4 and no false alarms" is thin evidence. And rules cannot catch a wrong value that both engines read the same way and that looks valid, such as a wrong grade that still lets the card add up. The test split will show how often that happens.

## 10. The automation boundary (Phase 5)

A field is accepted automatically only if all three hold; otherwise it goes to a person with the reason written next to it:

1. Stage 3 left it with exactly one valid value.
2. Its trust class is proven: on labelled data the 95% lower bound on its accuracy is at least 99% (`config/automation.yaml`).
3. No rule has flagged it (not part of a broken arithmetic rule or a conflict between cards).

A card is accepted automatically only if every field is and no conflict involves the card. The table is fitted on dev only (`python -m nebula.routing.calibrate`); the sealed test split is kept for Phase 7.

Phase 5, dev split. Commands: `python -m nebula.routing.calibrate` and `python -m nebula.routing.run`.

- The raw Stage 2 score ranks errors well but is not a probability (calibration error 0.066, Brier 0.027). The calibrated class probability, each card scored with a table that never saw it: calibration error 0.009, Brier 0.003.
- Trust classes: `agreed` 699 of 699 right (proven), `normalized` 16 of 16, `resolved_by_rules` 10 of 10, `ambiguous` 6 of 7, `ok_flagged` 2 of 2, `invalid` 0 of 2, `missing` 0 of 1. Only `agreed` is proven. The evidence cannot prove an error rate of 0.5% or less at all, so a stricter target would automate nothing for now.

| Rule tried on dev | Fields automatic | Fields to a person | Wrong values accepted | Cards with no person needed | Contradiction cards accepted |
|---|---|---|---|---|---|
| Stage 2 score at least 0.5 | 699 | 5.2% | 0 | 5 of 21 | 1 of 6 |
| Stage 2 score at least 0.9 | 664 | 9.9% | 0 | 0 of 21 | 0 of 6 |
| Stage 3 says one valid value | 727 | 1.4% | 0 | 13 of 21 | 4 of 6 |
| ... and no rule flags it | 697 | 5.4% | 0 | 9 of 21 | 0 of 6 |
| The boundary (evidence required) | 669 | 9.2% | 0 | 4 of 21 | 0 of 6 |

- The rules are what keep contradiction cards out: a card read perfectly can still contradict itself.
- Requiring evidence cost 28 extra field reviews (5.4% to 9.2%) and 5 fully automatic cards, and prevented no error on dev, because no unproven class made one. It is insurance, justified by the guarantee rather than by these results. Phase 7 will show whether it was needed.
- 0 wrong of 669 automatic fields still only shows the error rate is below about 0.6% (95%), and 21 cards are few.
