# Week 3 Error Analysis

## Scope & Methodology

To satisfy the 30+ labelled sample requirement while keeping the frozen 26-card `test` split strictly sealed until Phase 7 (Decision D47), we ran `python -m nebula.evaluation.errors` across **31 unsealed labelled grade cards (1,027 fields total)**:

- **`dev` split:** 21 cards (737 fields) using the built-in `standard_grade_card` template.
- **`data/new_format_eval/`:** 10 held-out labelled cards (290 fields) in an unseen layout processed with our approved LLM-drafted template (`format_9b76805a`, `--no-llm`).

Every wrong field was traced back to the **first stage where the value went wrong** and assigned to one of the seven standard error categories. For any `Missed by checks` error, both the missed check and its original cause are recorded.

---

## Before vs. After Fixing the Highest-Harm Category

Before the fix, the most harmful failure was **`Missed by checks`**: a silent wrong `AUTO_ACCEPT` on `eval_04` where both OCR engines agreed on a sans-serif `I` → `l` misread (`Pranav Iyer` → `Pranav lyer`) at `0.9499` confidence.

**Fix implemented (`src/nebula/schema.py` + `tests/test_schema.py`):** Tightened `_check_person_name()` so that whenever a name contains a capitalised word, any other non-particle word starting with a lowercase letter (such as `lyer`) fails validation instead of silently passing (standard surname particles like `van`, `de`, `al` remain allowed). No characters are guessed or altered (preserving Decisions D32 and D34).

| Metric (31 Samples, 1,027 Fields) | Before Fix | After Fix | Change |
| :--- | :---: | :---: | :---: |
| Correct fields / total fields | 1,021 / 1,027 (99.42%) | 1,021 / 1,027 (99.42%) | — |
| Wrong fields | 6 | 6 | — |
| Wrong fields caught (`HUMAN_REVIEW`) | **5 / 6 (83.3%)** | **6 / 6 (100.0%)** | **+16.7 pp** |
| Fields in `AUTO_ACCEPT` records | 339 (33.0%) | 310 (30.2%) | -29 fields (`eval_04`) |
| Silent errors in `AUTO_ACCEPT` (all 31 cards) | **1 / 339 (0.29%)** | **0 / 310 (0.00%)** | **Eliminated** |
| Silent errors in `AUTO_ACCEPT` (`new_format_eval` only) | **1 / 203 (0.49%)** | **0 / 174 (0.00%)** | **Eliminated** |
| Automated test suite (`pytest`) | 235 passed | 236 passed | +1 regression test |

---

## Error Counts by Category

| Category | Count (Before) | Caught (Before) | Count (After) | Caught (After) |
| :--- | :---: | :---: | :---: | :---: |
| Input quality | 1 | 1 / 1 (100%) | 1 | 1 / 1 (100%) |
| Preprocessing damage | 2 | 2 / 2 (100%) | 2 | 2 / 2 (100%) |
| Recognition | 2 | 2 / 2 (100%) | 3 | 3 / 3 (100%) |
| Template or mapping | 0 | — | 0 | — |
| Normalisation | 0 | — | 0 | — |
| Missed by checks *(original cause: Recognition)* | **1** | **0 / 1 (0%)** | **0** | — |
| False alarm | 0 | — | 0 | — |
| **Total** | **6** | **5 / 6 (83.3%)** | **6** | **6 / 6 (100.0%)** |

*(Note: On `eval_09`, `Ananya lyer` was already routed to `HUMAN_REVIEW` before the fix only because `courses[4].course_code` was flagged uncertain; after the fix, `student_name` is explicitly flagged `invalid_field: student_name` on both `eval_04` and `eval_09`.)*

---

## Per-Field Error Log (All 6 Wrong Fields Across 31 Samples)

| Sample | Field | Expected | Actual | Conf. | Before Route | After Route | Category (After) | Original Cause |
| :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- | :--- |
| `dev_10` | `sgpa` | `8.07` | `807` | `0.1322` | `HUMAN_REVIEW` | `HUMAN_REVIEW` | Preprocessing damage | Coloured stamp removal erased decimal |
| `dev_10` | `cgpa` | `8.42` | `8` | `0.0000` | `HUMAN_REVIEW` | `HUMAN_REVIEW` | Preprocessing damage | Coloured stamp removal erased `.42` |
| `dev_13` | `cgpa` | `7.37` | *(null)* | `0.0000` | `HUMAN_REVIEW` | `HUMAN_REVIEW` | Input quality | Solid dark ink blot on raw scan |
| `dev_17` | `programme` | `B.Tech. Electrical Engineering` | `B.Tech. Electrical Engincering` | `0.4744` | `HUMAN_REVIEW` | `HUMAN_REVIEW` | Recognition | RapidOCR `e` → `c` on blurred card |
| `eval_04` | `student_name` | `Pranav Iyer` | `Pranav lyer` | `0.9499` | `AUTO_ACCEPT` *(missed)* | `HUMAN_REVIEW` | Recognition *(was Missed by checks)* | Both engines read sans-serif `I` as `l` |
| `eval_09` | `student_name` | `Ananya Iyer` | `Ananya lyer` | `0.9569` | `HUMAN_REVIEW` *(incidental)* | `HUMAN_REVIEW` | Recognition | Both engines read sans-serif `I` as `l` |

Full machine-readable CSV logs are stored in `reports/errors_dev.csv` and `reports/errors_new_format_eval.csv`.

---

## Three Real Examples with Evidence

### 1. Silent High-Confidence Misread (`eval_04`, `student_name` — `Missed by checks` → Fixed)
- **Expected vs. Actual:** `"Pranav Iyer"` vs. `"Pranav lyer"` (confidence `0.9499`).
- **Evidence:** `{"source_text": "Pranav lyer", "engines": {"tesseract": "Pranav lyer", "rapidocr": "Pranav lyer"}, "flags": [], "box": [294, 224, 477, 265], "file": "data/new_format_eval/eval_04.png", "page": 1}`.
- **Why it happened:** In sans-serif `DejaVuSans`, capital `I` and lowercase `l` are visually identical, so both OCR engines agreed with zero flags. `_NAME` in `schema.py` accepted any letter case.
- **After fix:** `_check_person_name()` rejects `"lyer"` inside a capitalised name, routing `eval_04` to `HUMAN_REVIEW` with `["invalid_field: student_name"]`.

### 2. Stamp-Removal Erasing a Decimal Point (`dev_10`, `sgpa` & `cgpa` — `Preprocessing damage`)
- **Expected vs. Actual:** `sgpa` `"8.07"` vs. `"807"` (`conf = 0.1322`); `cgpa` `"8.42"` vs. `"8"` (`conf = 0.0`).
- **Evidence:** Stage 1 cleaning logged `coloured_ink_fraction: 0.00451`; Stage 2 logged `sgpa: {"source_text": "807", "engines": {"tesseract": "€.97", "rapidocr": "807"}, "flags": ["engines_disagree"], "suggestion": "8.07"}` and `cgpa: {"source_text": "8", "engines": {"tesseract": "Sa2", "rapidocr": "8"}, "flags": ["engines_disagree"]}`.
- **Why it happened:** Stage 1 paints a 7-pixel margin over coloured stamp ink (D21). Where the stamp overlapped printed summary digits, painting over the stamp removed the decimal point and adjacent black strokes. Stage 2 disagreement and Stage 3's two-decimal GPA check caught both fields and even produced the arithmetic suggestion `"8.07"` for the reviewer.

### 3. Single-Engine Misread on Sharpened Blurry Scan (`dev_17`, `programme` — `Recognition`)
- **Expected vs. Actual:** `"B.Tech. Electrical Engineering"` vs. `"B.Tech. Electrical Engincering"` (`conf = 0.4744`).
- **Evidence:** Stage 1 logged `sharpness: 51.4, sharpen_amount: 6.0`; Stage 2 logged `{"source_text": "B.Tech. Electrical Engincering", "engines": {"tesseract": "B.Tech. Electrical Engineering", "rapidocr": "B.Tech. Electrical Engincering"}, "flags": ["engines_disagree"], "box": [634, 456, 1218, 507]}`.
- **Why it happened:** Tesseract read the sharpened image correctly, while RapidOCR confused `e` with `c` at slightly higher word confidence. Because both strings are valid text and no institute/programme dictionary is hardcoded (D41), Stage 2 flagged `engines_disagree`, lowered confidence to `0.4744`, and routed the card to `HUMAN_REVIEW` with both readings preserved.