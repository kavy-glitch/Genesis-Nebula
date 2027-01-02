# What Failed — Week 3 Report

NEBULA is built around one principle: never silently accept an unreliable reading. During Week 3, three real failures surfaced when moving from mocked unit tests to a real local LLM, a 505-file multiprocessing batch, and an unseen card format. Each failure produced a measurable code fix; one preprocessing failure remains unsolved.

---

## 1. Local LLM Template Drafting Returned Student Values & Invented Table Headers
- **What we tried:** Ran `batch.py` on 3 unseen-layout grade cards (`data/new_format_draft/`) using real local Ollama models (`phi3.5` and `qwen2.5:3b`) with our initial zero-shot prompt and an open-ended `table` JSON array schema.
- **What we expected:** One valid `DRAFT` template created on `new_01.png` and reused on `new_02.png` and `new_03.png`.
- **What happened:** **0 of 3** drafts passed `templates.check_draft()` on both `phi3.5` (`131.9s` across 3 attempts) and `qwen2.5:3b` (`160.9s` across 3 attempts). Both models output student values containing digits (`"U24CS201"`, `"Term: 1"`, `"9.19"`) instead of labels and hallucinated standard table headers (`"Course Code"`, `"Subject Title"`, `"Grade"`) that were not printed on the card. A first one-shot prompt using realistic English headers fixed all 8 header/summary fields, but `phi3.5` copied the example column names (`"Course"`, `"Cr"`, `"Mark"`). Our code guardrail rejected every broken proposal and saved zero bad templates.
- **Why it failed:** Small 3B models confuse schema field names with value extraction and hallucinate generic table headings when JSON schemas allow unconstrained strings.
- **What we changed:** Updated `src/nebula/llm.py` with a strict `SYSTEM_PROMPT`, a dummy-token example (`LBL_ID`, `HDR_CODE`) that cannot be mistaken for real headers, and document-derived `enum` constraints inside `reply_schema()` restricting `table_header_line` and `table_columns` exclusively to printed non-digit phrases on the card. On re-run with `qwen2.5:3b`, a valid draft (`format_9b76805a`) succeeded on **card 1 in 1 LLM call** (`26.7s` total for 3 cards) and achieved **99.31% field accuracy (288/290)** across 10 held-out cards with `--no-llm`.

## 2. Silent High-Confidence `I` → `l` Misread Passed Into `AUTO_ACCEPT`
- **What we tried:** Evaluated our approved new-format template (`format_9b76805a`) on 10 held-out labelled cards (`290` fields) using `python -m nebula.evaluation.errors --folder data/new_format_eval`.
- **What we expected:** Zero silent errors inside `AUTO_ACCEPT` records.
- **What happened:** `eval_04` (`"Pranav Iyer"`) was read as `"Pranav lyer"` at **`0.9499` confidence** and auto-accepted (**1/203 = 0.49%** silent error rate on new-format auto-accepted fields; **1/339 = 0.29%** across all 31 evaluated samples, lowering catch rate to **83.3% / 5 of 6**). `eval_09` (`"Ananya Iyer"` → `"Ananya lyer"` at `0.9569`) only reached review incidentally because a course code was flagged.
- **Why it failed:** In sans-serif `DejaVuSans`, capital `I` and lowercase `l` are visually near-identical, so both Tesseract and RapidOCR agreed with zero flags. Meanwhile, `_NAME` in `src/nebula/schema.py` permitted arbitrary letter casing.
- **What we changed:** Tightened `_check_person_name()` in `src/nebula/schema.py` to reject unexpected lowercase words inside capitalised names (while allowing standard particles like `van`, `de`, `al`) and added a regression test in `tests/test_schema.py`. Silent errors in `AUTO_ACCEPT` dropped to **0 / 310 (0.00%)** and overall error catch rate rose from **83.3% to 100.0% (6/6)** across all 31 samples (`236` tests passing).

## 3. Worker-Pool Crash Risk & High Card-Level Review Rate in 500-Document Batch
- **What we tried:** Stress-tested multiprocessing batch execution on **505 fictional files** (`500` cards + `5` broken files) with `python batch.py data/bulk --workers 4` and simulated sudden OCR worker crashes (`os._exit(3)`).
- **What we expected:** Every file finishes or is recorded `FAILED`, even if an OCR library crashes a worker mid-batch.
- **What happened:** In crash testing, if `ProcessPoolExecutor` died between two `submit()` calls (`BrokenProcessPool`), the file currently being submitted could be dropped silently. Separately, the 505-file run finished in `59m 27.5s` (`~7.06s/file`, `5/5` broken files isolated cleanly), with **410/500 (82.0%)** routed to `HUMAN_REVIEW` and **90/500 (18.0%)** `AUTO_ACCEPT` because strict card-level routing (D44/D48) sends an entire card to review if even 1 of ~37 fields lands in an unproven trust class.
- **Why it failed:** The pool-recovery loop only re-queued already-submitted futures, not a file whose `submit()` call itself raised `BrokenProcessPool`.
- **What we changed:** Fixed `read_all()` in `src/nebula/batch.py` (commit `7d74681`) to rebuild the pool and re-submit the interrupted file, verified by `test_no_file_is_lost_if_the_pool_breaks_while_a_file_is_being_submitted` in `tests/test_week3.py`.

---

## Still Unsolved: Coloured Stamp Removal Erasing Overlapping Printed Digits
On `dev_10.png` (coloured stamp across the summary block), Stage 1 paints over coloured pixels with a 7-pixel margin (D21) so OCR does not misread stamp text. Where the stamp directly overlaps black printed digits, inpainting erases the decimal point and strokes (`sgpa` `"8.07"` → `"807"`, `cgpa` `"8.42"` → `"8"`). Because both Tesseract and RapidOCR read the same cleaned image (D31), both engines fail on those two fields. Stage 3 catches both (`100%` routed to `HUMAN_REVIEW`, with `"8.07"` suggested from course math), so no silent error escapes—but cleanly separating overlapping coloured ink from dark printed digits without eroding characters remains unsolved. *(Also open from D53: a new layout that keeps identical printed labels while swapping table column order is not detected as a new format, though its broken column types still route to `HUMAN_REVIEW`.)*