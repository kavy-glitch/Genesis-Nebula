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