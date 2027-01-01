# Buddy Checks

Independent testing of NEBULA modules by a teammate who did not build them. Expected results were written down before running each test case.

- **Checker:** Vivek
- **Date:** 2026-12-29
- **Scope:** Stages 1–3 (`cleaning/`, `extraction/`, `validation/`), Phase 5 (`routing/`), and live CLI (`inspect.py`)
- **Automated Test Suite:** 214 passed (`python -m pytest -q`)

---

## Check 1 — Malformed, Empty, and Unsupported Inputs
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `cleaning/pipeline.py` + `extraction/extractor.py`
- **Input:** 0-byte `tmp_empty.png`, non-image `tmp_unsupported.txt`, and corrupted `tmp_corrupt.png`
- **Expected Result:** Clear user-facing error message explaining why each file was rejected, with no crash.
- **Actual Result:** All three files raised a raw `PIL.UnidentifiedImageError` with identical generic wording and no single-file CLI wrapper to catch them cleanly.
- **Fix:** Added `src/nebula/inspect.py` with explicit validation for missing, empty, unsupported, and corrupted files, plus automated coverage in `tests/test_inspect.py`.

---

## Check 2 — Missing Required Field
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `extraction/extractor.py` + `validation/fields.py`
- **Input:** `data/samples/dev_13.png` (CGPA covered by a dark ink blot)
- **Expected Result:** Value returned as `null`, status `missing`, confidence `0.0`, nothing guessed, and card routed to `review`.
- **Actual Result:** Matched expected — `cgpa` returned `null` (`status: missing`, reason `nothing was read`) and the card was routed to `review`.
- **Fix:** None.

---

## Check 3 — High-Confidence Card with Wrong Printed SGPA
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `validation/rules.py` + `routing/boundary.py`
- **Input:** `data/samples/dev_14.png` (clear card where printed SGPA contradicts course grades)
- **Expected Result:** High OCR confidence on `sgpa`, yet Stage 3 fails `sgpa_matches_courses` with `likely_cause: document` and routing sends the card to `review`.
- **Actual Result:** Matched expected — `sgpa` was read cleanly by both engines (`raw_conf = 0.9314`), `sgpa_matches_courses` failed (`7.58` printed vs `8.39` computed), and the card was routed to `review`.
- **Fix:** None.

---

## Check 4 — High-Confidence Card with Wrong Total Credits
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `validation/rules.py` + `routing/boundary.py`
- **Input:** `data/samples/dev_15.png` (clear card where printed total credits contradict the course table)
- **Expected Result:** Stage 3 fails `total_credits_match_courses` (`17` vs `20`) with `likely_cause: document` and blocks auto-accept.
- **Actual Result:** Matched expected — `total_credits_match_courses` failed with `likely_cause: document` and the card was routed to `review`.
- **Fix:** None.

---

## Check 5 — Cross-Card Reissue Conflict (Same Semester)
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `validation/crosscard.py`
- **Input:** `data/samples/dev_16.png` and `data/samples/dev_17.png` (reissued semester cards with different grade/GPA)
- **Expected Result:** `same_semester_agrees` conflict raised with both values preserved and `cause: document`, routing both cards to `review`.
- **Actual Result:** Matched expected — flagged `EC203` grade `CC` vs `AB`, SGPA `7.96` vs `8.35`, and CGPA `7.66` vs `7.85`; both cards routed to `review`.
- **Fix:** None.

---

## Check 6 — Cross-Card CGPA History Conflict
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `validation/crosscard.py`
- **Input:** `data/samples/dev_18.png` and `data/samples/dev_19.png` (Semester 2 CGPA inconsistent with Semesters 1–2 courses)
- **Expected Result:** `cgpa_follows_history` conflict raised (`7.56` printed vs `7.86` computed).
- **Actual Result:** Conflict was caught accurately (`7.56` vs `7.86`), but `likely_cause` was marked `reading` because two grades on `dev_18` had status `normalized` (`cc` → `CC`) under Decision D39.
- **Fix:** Documented as expected conservative behavior under D39; no code change needed.

---

## Check 7 — Duplicate Scan Control (No False Conflict)
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** `validation/crosscard.py`
- **Input:** `data/samples/dev_20.png` and `data/samples/dev_21.png` (two scans of the same unchanged card)
- **Expected Result:** Zero cross-card conflicts raised.
- **Actual Result:** Matched expected — 0 cross-card conflicts.
- **Fix:** None.

---

## Check 8 — End-to-End Live Pipeline on Unseen Cards
- **Checker:** Vivek
- **Date:** 2026-12-29
- **Module:** Full pipeline (`src/nebula/inspect.py`)
- **Input:** Unseen clean card (`data/samples/test_01.png`) and unseen noisy card (`data/samples/test_07.jpg`)
- **Expected Result:** Clean card validates with 0 issues; uncertain field on the noisy card is flagged instead of guessed.
- **Actual Result:** `test_01.png` had 0 flagged fields and 0 issues; `test_07.jpg` flagged `courses[1].course_code` as `ambiguous` (`CS105` vs `CCS105`, confidence `0.4545`) and placed `no_duplicate_courses` in `skipped_rules`.
- **Fix:** None.

---

# Buddy Checks — Week 3 Verification Report

Independent testing of Week 3 modules (routing, SQLite storage, batch processing, and dynamic LLM templates) by a teammate who did not write them. Expected results were written before running each batch.

- **Checker:** Vivek
- **Date:** 2027-01-01
- **Scope:** `pipeline.py`, `store.py`, `batch.py`, `templates.py`, `llm.py`, `approve.py`
- **Automated Test Suite:** 235 passed (`python -m pytest -q`), including 21/21 in `tests/test_week3.py`

---

## Check 9 — Real Local LLM Template Creation, Guardrail Verification & Approval
- **Checker:** Vivek
- **Date:** 2027-01-01
- **Module:** `llm.py` + `templates.py` + `approve.py`
- **Input:** 3 unseen-layout cards (`data/new_format_draft/new_01.png`–`new_03.png`) with new headings (`Candidate`, `Roll Number`, `Degree`, `Term`, `Held In`, `Paper / Subject / Units / Letter`, `Credit Sum`, `Term Index`, `Overall Index`), followed by 5 held-out labelled cards (`data/new_format_eval/eval_01.png`–`eval_05.png`) run with `--no-llm`.
- **Expected Result:** Local LLM proposes 1 valid `DRAFT` template on the first card; code guardrail rejects any hallucinated/digit-containing labels; after human approval via `approve.py`, the 5 held-out cards run with `--no-llm` at high accuracy.
- **Actual Result:** Initial zero-shot prompts with `phi3.5` and `qwen2.5:3b` returned student values (e.g., `'U24CS201'`, `'Term: 1'`) or invented table headers (`'Course Code'`, `'Subject Title'`, `'Grade'`); `templates.check_draft()` caught and rejected every invalid proposal safely. After adding a dummy-label example and constraining `reply_schema()` table headings with document-derived `enum`s in `src/nebula/llm.py`, `qwen2.5:3b` generated a valid draft (`format_9b76805a`) on `new_01.png` in 1 LLM call (26.7s for 3 cards). After approval (`--by Vivek`), running `data/new_format_eval` with `--no-llm` achieved **99.31% field accuracy (144/145 fields; 4 AUTO_ACCEPT, 1 HUMAN_REVIEW)**; 1 error slipped into an auto-accepted card (`reports/errors_new_format_eval.csv`), confirming D55 that new layouts should be checked before relying on auto-accept.
- **Fix:** Updated `src/nebula/llm.py` to add `SYSTEM_PROMPT`, a dummy-label example, and document-derived `enum` constraints in `reply_schema()` for `table_header_line` and `table_columns`; saved approved `config/templates/format_9b76805a.json`.

---

## Check 10 — Mixed Batch Folder (Known Formats, Duplicate, Conflict, Corrupted File & Approved New Format)
- **Checker:** Vivek
- **Date:** 2027-01-01
- **Module:** `batch.py` + `pipeline.py` + `store.py`
- **Input:** 7-file mixed folder (`01_clean.png`, byte-duplicate `02_duplicate.png`, wrong-SGPA `03_wrong_sgpa.png`, conflicting reissue pair `04_reissue_a.png` + `05_reissue_b.png`, corrupted `06_corrupted.png`, and new-format `07_new_format.png`) run with `--no-llm`.
- **Expected Result:** `01_clean` auto-accepts; `02_duplicate` is skipped via SHA-256 with 0 duplicate DB rows; `03_wrong_sgpa` goes to `HUMAN_REVIEW` (`PENDING`) naming `sgpa_matches_courses`; `04_reissue_a` and `05_reissue_b` both end in `HUMAN_REVIEW` (`PENDING`) via cross-card conflict; `06_corrupted` is marked `FAILED` without stopping the batch; `07_new_format` runs via approved `format_9b76805a` with 0 LLM calls.
- **Actual Result:** Matched expected in 28.8s (`files: 7, accepted: 1, review: 4, failed: 1, duplicates: 1, moved_to_review_by_conflicts: 1, records_in_database: 5`). `04_reissue_a.png` initially auto-accepted and was retroactively moved to `HUMAN_REVIEW` (`PENDING`) when `05_reissue_b.png` arrived. `07_new_format.png` (`eval_01.png`) matched `format_9b76805a` with `--no-llm` and conservatively routed to `HUMAN_REVIEW` (`PENDING`) due to `uncertain_field: courses[0].course_code`.
- **Fix:** None.

---

## Check 11 — Batch Idempotency & Resume Verification
- **Checker:** Vivek
- **Date:** 2027-01-01
- **Module:** `batch.py` + `store.py`
- **Input:** Re-running the exact same `python batch.py buddy_week3 --db buddy_week3.db --no-llm --workers 0` command immediately after Check 10.
- **Expected Result:** All 6 finished files (`DONE`) and 1 failed file (`FAILED`) are skipped with 0 reprocessing and 0 duplicate database rows.
- **Actual Result:** Matched expected in `0.0s` (`skipped_done: 6, skipped_failed: 1, accepted: 0, review: 0, failed: 0, duplicates: 0, records_in_database: 5`).
- **Fix:** None.