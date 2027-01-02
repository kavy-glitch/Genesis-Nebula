# Decision log

Every open decision gets one entry: what we chose and why, in one or two lines. Newest last.

**D1 (Phase 0): Document family.** A single-page semester grade card with a course table, printed English text. One input type, gone deep: the card has built-in arithmetic (credits × grade points = SGPA) that gives validation and conflict detection real work to do.

**D2 (Phase 0): Fields.** 6 header, 4 per course row, 3 summary (see `src/nebula/schema.py`). Each is either high-stakes (grades, credits, GPA, enrollment number) or anchors a cross-check (identity fields, semester).

**D3 (Phase 0): The grade scale is configuration.** It lives in `config/grading.yaml`, default AA to FF = 10 to 0. This default is an assumption: confirm it against a real grade card. The scale belongs to the institute, not to the code.

**D4 (Phase 0): Format patterns are configuration too.** The enrollment number and course code patterns are assumed shapes. Tighten them against real cards: tighter patterns catch more reading errors, such as O for 0 or S for 5.

**D5 (Phase 0): Two kinds of conflict.** (a) Inside one card, (b) between cards of the same student. (a) is must-have; (b) is the first thing cut if Week 3 slips. Whether two independent readers disagreeing counts as a conflict is decided in Phase 3.

**D6 (Phase 0): Light start.** Python 3.10+, Pydantic v2, PyYAML, pytest. OCR and app libraries are added in the phase that first needs them, each with its licence logged here.

**D7 (Phase 0): Structure.** `src/` layout, one package per stage, stages talk through typed objects. A teammate can review one stage without reading the rest (R5).

**D8 (Phase 0): The tracker is checked by tests.** `docs/requirements.yaml` can mark an item `done` only if its evidence files exist. The final requirement-to-evidence table is then a view of real files.

**D9 (Phase 1): English only.** All text on every card is English: no bilingual headers, no other scripts, Tesseract's English data (`eng`) only. This is a project assumption from the team, and it keeps the one input type focused.

**D10 (Phase 1): macOS, Windows and Linux.** Paths go through `pathlib`; fonts are bundled in `assets/fonts`; Tesseract is found by `src/nebula/tesseract.py` (the `TESSERACT_CMD` variable, then the PATH, then the usual install folders); `pip install -r requirements.txt` also installs the project, so `python -m nebula...` works from any folder; `.gitattributes` keeps line endings the same; `python -m nebula.doctor` checks a machine; a GitHub Actions workflow runs the tests on all three systems. Status: written to be portable but run only on Linux so far. The doctor on a Mac and a Windows PC, and the first workflow run, are the proof.

**D11 (Phase 1): Synthetic data only.** Every student, name and number is invented. Real academic records are personal data, and invented ones come with exact ground truth for free. `data/private/` is git-ignored for any real scans a member wants to try locally.

**D12 (Phase 1): The test set is committed and frozen.** Images and labels live in the repo so everyone scores the same files. `python -m nebula.dataset.build` can recreate it but refuses to overwrite without `--force`. Labels repeat exactly from the seed; pictures can differ slightly between operating systems because font drawing differs.

**D13 (Phase 1): 47 samples, split by student: 21 dev and 26 test.** Dev is for building and tuning. Test stays sealed until Phase 7: the baseline command refuses to score it without `--final`. The split is by student so one student's cards never straddle it, and every hard-case tag appears on both sides (a test checks this).

**D14 (Phase 1): The hard cases are written down on purpose** in `src/nebula/dataset/recipes.py`. Picture problems: blur, skew, noise, faded print, low resolution, phone-photo look, stamp over text, pen marks, sideways page. Content problems: look-alike characters, an ink-blotted field, a printed SGPA or credit total that contradicts the table, a re-issued card that disagrees with the original, a CGPA that disagrees with the semester history, and a duplicate scan as a no-conflict control. Pen marks are simple strokes, not real handwriting, and the photo look is simulated.

**D15 (Phase 1): Labels record what is printed,** even when the card contradicts itself. The pipeline must read faithfully and then flag the contradiction, not repair it.

**D16 (Phase 1): Baseline = Tesseract on the raw image, no cleaning, regular expressions, accepts everything.** Page-segmentation mode 6, picked on dev only: psm 3 scored 52.6%, psm 4 51.1%, psm 6 52.8% (all within 1.7 points). The parser was loosened twice after reading the OCR text of two clean dev cards (a missing space inside a label, lowercase course codes). No test data was used.

**D17 (Phase 1): Metrics.** Field accuracy, card exact match, review rate, silent error rate (wrong fields among the ones accepted), and missing and spurious rows. Numbers are compared as numbers (9.14 equals 9.140), names ignore case and spacing, IDs and grades must match exactly, and course rows are lined up by course code. The pipeline is judged on the same numbers.

**D18 (Phase 1): New dependencies and their licences.** Pillow (MIT-CMU), NumPy (BSD-3-Clause, plus 0BSD, MIT, Zlib and CC0-1.0 for bundled parts), pytesseract (Apache-2.0), the Tesseract program (Apache-2.0), DejaVu fonts (free licence, full text in `assets/fonts/LICENSE-DejaVu.txt`).

**D19 (Phase 2): Stage 1 returns a cleaned grey-scale page plus notes, not a black-and-white image.** The OCR engines binarise better than a fixed rule can. The steps, in order: cut a photographed card out of its desk, paint over coloured ink, smooth grain, even out the lighting, turn the page upright, straighten the tilt, sharpen if blurry, erase table rules, enlarge to 1600 pixels wide, and report solid dark blots. The notes (turns, tilt, grain, contrast, sharpening, ink, blots) are for the later stages and the review app.

**D20 (Phase 2): OpenCV (`opencv-python-headless`, Apache 2.0) does the image work.** The headless build avoids GUI libraries and installs the same way on macOS and Windows. The cleaning tests pass on OpenCV 5.1 and on 4.14.

**D21 (Phase 2): Settings were chosen on dev only, each from a small measurement.** Grain smoothing starts at a noise estimate of 6 (clean cards measure 1.0 or less, noisy ones about 19) and uses strength 0.6 times the noise plus a median filter (without the median the noisy cards scored 0.000). Ink removal starts at 0.03% coloured pixels (cards with ink measure 0.11% and 0.45%) and paints a 7-pixel margin. The page is 1600 pixels wide (0.967 on a 6-card check, against 0.957 at 1240 and 0.948 at 2000). Table rules are straight runs longer than a twelfth of the page width: a shorter limit ate letter strokes (dev accuracy 94.4% then, 96.1% after).

**D22 (Phase 2): Sharpening strength is chosen per blurry page by Tesseract's own confidence.** Five strengths are tried and the one the engine reads most confidently wins. On both blurred dev cards the confidence peaked at the same strength as the accuracy (8 and 6). Sharpening comes before line removal because blurred rules are too faint to find.

**D23 (Phase 2): Orientation trusts Tesseract's detector only when it is confident** (confidence of at least 2.0; it was wrong once, at 0.7, on a blurred card). When unsure, a text-direction test finds sideways pages and Tesseract's confidence picks the direction. Known limit: an upside-down page is only fixed when the detector is confident.

**D24 (Phase 2): Stage 1 reports some problems instead of repairing them.** Coloured ink is removed by its colour, so black ink stays. A solid dark blot is never repaired: it is listed in `dark_blobs`, and thick solid regions are protected from line removal, so later stages can send that field to a human.

**D25 (Phase 2): The `--clean` run is an ablation, not the baseline.** It puts the same baseline reader on Stage 1 pictures to show what cleaning alone buys. The sealed test rules still apply: scoring needs `--final`, and `python -m nebula.cleaning.run --split test` only proves the stage can process those images; it computes no accuracy.

**D26 (Phase 3): The second reader is RapidOCR, not PaddleOCR itself.** RapidOCR runs PaddleOCR's PP-OCR models through ONNX Runtime. It installs with one `pip install`, carries its models inside the package (so it works offline, which matters for a live demo) and needs no large framework on macOS or Windows; PaddlePaddle needs a big framework and downloads models on first use. Licences: rapidocr Apache-2.0 (models too), onnxruntime MIT. Versions used: rapidocr 3.10.1, onnxruntime 1.32.0.

**D27 (Phase 3): Both engines are read by one layout parser,** so their readings can be compared field by field. It finds the printed labels (one wrong character is allowed in a long label), takes the text after a label up to the next label as its value, reads table rows between the table header and the totals, and takes the institute name from the tallest line above the details, ignoring a logo that stands apart. Values are kept exactly as read: a value that is not found is None, never a guess, and case or format fixes are left to Stage 3. Two parser fixes were made after looking at the dev results (a label stuck to its value, "CGPA:8.49", and the logo-gap rule). The merge rule in D29 was fixed before any results were seen and has not been tuned.

**D28 (Phase 3): This settles D5.** Two engines disagreeing is not a conflict in the document; it is a likely misreading. It lowers the field's confidence, and both candidate readings are kept (`engines`), so Stage 3 can arbitrate with its own rules. Conflicts in the document itself (D5 a and b) are decided in Phase 4, from the record.

**D29 (Phase 3): The confidence rule.** Same value from both engines: the average of their own confidences. Different values: keep the more confident engine's value, with confidence 0.5 times the higher confidence times how similar the two readings are (so "U22Mc003" against "U22MC003" scores higher than "A" against "4"). Found by one engine only: half its confidence. Nothing read: 0. Under an ink blot reported by Stage 1: 0. These are raw ranking scores, not probabilities; Phase 5 measures how often each level is really right.

**D30 (Phase 3): Stage 2's confidence deliberately ignores formats and arithmetic.** Whether an ID matches its pattern, or an SGPA matches the course table, is Stage 3's business. Stage 3 must stay independent of how the values were read.

**D31 (Phase 3): Known limits.** Both engines read the same Stage 1 picture, so a Stage 1 mistake (an erased stroke) can be shared by both. Two engines can agree on a wrong value (none did on dev, but 21 cards cannot show how rare that is). When the engines disagree, the more confident engine's value was right in 24 of 35 dev cases, which is why Stage 3 arbitrates instead of trusting that default.

**D32 (Phase 4): Stage 3 judges values, not readings.** It uses one definition of each field (the types in `schema.py`, shared with the labels), the arithmetic rules and the cross-card rules. It never looks at Stage 2's confidence (a test checks that), and it may choose between the two engines' candidate readings but never invents characters.

**D33 (Phase 4): Every field ends with one status.** `ok`: one valid reading, or both engines gave the same valid value. `normalized`: valid after a lossless tidy-up. `resolved_by_rules`: the engines differed and the rules left exactly one valid choice. `ambiguous`: two different valid readings, and the rules cannot choose. `invalid`: every reading breaks the rules. `missing`: nothing was read. Only the first three leave exactly one valid value.

**D34 (Phase 4): Only lossless tidy-ups.** Extra spaces; capital letters for fields whose schema is capitals only (enrollment number, course code, grade); and, when two valid readings differ only in capitals, the regularly capitalised one ("NOV", not "NoV"). A letter O in place of a zero is not repaired, because repairing would be guessing.

**D35 (Phase 4): New format rules.** GPAs are printed with exactly two decimals (configurable, `gpa_decimals`). This was added after dev showed a CGPA read as "8" passing as a valid number. Names, institute, programme, course titles and exam sessions also have shape rules, which catch a stray apostrophe, logo junk and a letter O in a year.

**D36 (Phase 4): Arithmetic can break ties.** When a grade, credit figure, SGPA or total has two valid readings, every combination of candidates is tried against the card's own sums. If exactly one combination makes the card add up it wins (an accidental fit is unlikely); with none or several it stays ambiguous. More than 64 combinations are left to a human.

**D37 (Phase 4): Rules inside one card.** SGPA equals the credit-weighted grade points rounded half-up (tolerance 0.01, `gpa_tolerance`, since institutes round differently); total credits equal the sum; CGPA equals SGPA in semester 1; no course is listed twice. A rule whose inputs are not valid is listed as skipped, never as passed. The rule code is separate from the data generator's SGPA code on purpose, so one shared bug cannot hide itself.

**D38 (Phase 4): Rules across cards (settles D5 b).** Cards are grouped by enrollment number. They must show the same name, programme and institute; two cards for one semester must agree (the same card scanned twice is fine); and when the cards for semesters 1 to s are all present, the CGPA on semester s must follow from all their courses. Only fields with one valid value are compared. A card whose enrollment number is uncertain is not grouped, which is a known limit.

**D39 (Phase 4): Every issue says whether it looks like a document problem or a reading problem.** 'Document' means every involved field was read cleanly (status ok, no Stage 2 flag); otherwise 'reading'. It is a hint for the reviewer, not a verdict.

**D40 (Phase 4): Suggestions, never fills.** A missing or unusable SGPA, credit total or semester-1 CGPA gets a value worked out from the other fields, for a human to confirm. It is shown, not applied.

**D41 (Phase 4): Reference lists are not built.** Lists of known institutes, programmes or a course catalogue (code to title to credits) would settle the ambiguous text fields that remain. They are left out because real lists differ per institute, and building them from the synthetic generator's own pools would flatter the results. Ambiguous fields go to a human instead.

**D42 (Phase 5): Trust classes, not a fitted curve.** Errors are too rare on dev (a handful) to fit a detailed score-to-probability curve without fitting noise. Fields are grouped by Stage 3 status and Stage 2 flags (`agreed`, `ok_flagged`, `normalized`, `resolved_by_rules`, `ambiguous`, `invalid`, `missing`) and each group's record is counted.

**D43 (Phase 5): Calibrated probability** is (right + 1) / (total + 2) for the field's class, fitted on dev and saved in `config/calibration.json`. Checked leave-one-card-out: calibration error 0.009 and Brier 0.003, against 0.066 and 0.027 for the raw Stage 2 score.

**D44 (Phase 5): The boundary** (see plan section 10): one valid value, a proven class (95% lower bound on accuracy of at least 99%), and no rule flag. A card is automatic only if all its fields are and no cross-card conflict involves it.

**D45 (Phase 5): Why 1% errors at 95% certainty.** 699 error-free `agreed` fields put the worst-case error rate near 0.55%, so a 1% target can be shown and a 0.5% target cannot. A stricter target would automate nothing until more labelled data exist. After adding data, refit with `python -m nebula.routing.calibrate`; a class graduates to automatic only when its own record proves it.

**D46 (Phase 5): The raw Stage 2 score is not part of the rule.** It is measured and its miscalibration reported, and it acts through the flags. With no wrong `agreed` field on dev there is nothing to show that a score cut-off inside that class would help (lowest 0.67, median 0.98).

**D47 (Phase 5): The sealed test split is not used to set the boundary.** Phase 7 applies the dev-fitted boundary to the test split. If the error rate among automatic fields exceeds the target there, that goes in the "What Failed" report rather than into a quiet retune.

**D48 (Week 3): Routing adds to the Phase 5 boundary, it does not replace it.** A record is reviewed for any failed rule, conflict, missing, invalid, ambiguous or unproven field, a table with no rows, or a format problem. All reasons are listed.

**D49 (Week 3): A record is identified by the SHA-256 of its file.** The same file cannot be stored twice. A second scan is a separate record.

**D50 (Week 3): Workers only read; one process decides and writes.** This gives one SQLite writer and one current list of templates, so many files of one new format make one draft.

**D51 (Week 3): Later files can change earlier routes.** Each save re-checks all records with that enrollment number in the same transaction. A reviewer's decision is never overwritten.

**D52 (Week 3): Template matching.** A template matches when at least 80% of its labels are printed. Two close matches are ambiguous. A template with every label beats one with some missing. A required field with neither value nor label means the template does not fit.

**D53 (Week 3): The LLM proposes labels and column order only.** Code checks them against the document and the schema types; a person approves. A rejected format is tried at most three times. Known limits: a format with the same labels but another column order is not detected as new (its rules fail and it goes to review), and a different grade scale is not supported.

**D54 (Week 3): Default model phi3.5 through Ollama.** Free, runs locally, MIT licence, so no document leaves the machine.

**D55 (Week 3): Automatic acceptance in a new format is not separately calibrated.** The trust classes were measured on the two standard layouts. Score labelled documents of each new format and check them before relying on it.

**D56 (Week 3): Constrained LLM table schema and person-name casing check.** Real tests with `phi3.5` and `qwen2.5:3b` showed small local models hallucinating table column headers when given an unconstrained array schema, and both OCR engines agreeing on sans-serif `I` → `l` misreads (`Pranav lyer` at 0.95 confidence). `src/nebula/llm.py` now constrains `table_header_line` and `table_columns` with document-derived `enum`s, and `_check_person_name()` in `src/nebula/schema.py` rejects unexpected lowercase words inside capitalised names (excluding standard particles like `van`, `de`).