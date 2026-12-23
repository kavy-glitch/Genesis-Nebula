# NEBULA

Reads scanned academic records (semester grade cards, English only), turns them into checked structured records, and sends anything it is unsure about to a human instead of guessing.

Genesis 2.0 (CEV × ACM SVNIT) · Data & AI track · Problem Statement 03: Verifiable Data Intelligence

**Status:** Phase 3 done (labelled test set, baseline, Stage 1 cleaning, Stage 2 extraction). This README is a stub; the full version is written in Phase 8.

## Setup (macOS, Windows or Linux)

1. Install Python 3.10 or newer.
2. Install Tesseract, the OCR program. The Python package `pytesseract` only calls it.
   - macOS: `brew install tesseract`
   - Windows: install the Windows build from https://github.com/UB-Mannheim/tesseract/wiki (its default folder is found automatically)
   - Linux (Debian or Ubuntu): `sudo apt install tesseract-ocr`
3. Unzip the project (Finder or "Extract All" works; on any system you can also run `python -m zipfile -e nebula-phase1.zip .`), open a terminal in the `nebula` folder, and create an environment.

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope Process Bypass` first, or use Command Prompt and `.venv\Scripts\activate.bat`.

RapidOCR, the second reader, needs nothing extra: `pip install -r requirements.txt` installs it together with its own models, so there is no second program to install.

4. Check the machine, then run the tests (same commands on every system):

```
python -m nebula.doctor
python -m pytest -q
```

If the doctor says Tesseract was not found, install it as in step 2, or set the environment variable `TESSERACT_CMD` to the full path of the `tesseract` program.

## Commands

| Command | What it does |
|---|---|
| `python -m nebula.doctor` | Checks Python, packages, fonts, Tesseract and the test set on this machine |
| `python -m pytest -q` | Runs all tests |
| `python -m nebula.evaluation.run_baseline --split dev` | Scores the simple baseline on the dev split and saves `reports/baseline_dev_*.json` |
| `python -m nebula.evaluation.run_baseline --split test --check` | Proves the baseline can process the sealed test split. It computes no scores |
| `python -m nebula.cleaning.run --split dev --save-images` | Runs Stage 1 (cleaning) on every dev card, saves notes to `reports/cleaning_notes_dev.json`, and writes the cleaned pictures to `data/cleaned/` (not committed) so you can look at them |
| `python -m nebula.extraction.run --split dev` | Runs Stages 1 and 2 on the dev split and scores each engine, the merged reading and its confidence. Takes a few minutes. Saves `reports/extraction_dev_*.json`. Add `--only dev_01,dev_02` for a few cards |
| `python -m nebula.evaluation.run_baseline --split dev --clean` | Same reader on cleaned pictures: shows what Stage 1 alone buys. Not the baseline |
| `python -m nebula.dataset.build --force` | Rebuilds the frozen test set. Only if you really mean to |

The test split stays sealed until Phase 7. Tune on the dev split only. Baseline numbers depend on the Tesseract version, so the final numbers must be rerun on the machine used for the demo.

## Where things are

- `docs/IMPLEMENTATION_PLAN.md`: phases, 4-week schedule, who builds and who reviews, risks, findings so far
- `docs/DECISIONS.md`: every open decision, what we chose and why
- `docs/requirements.yaml`: what is done and the file that proves it (checked by tests)
- `config/grading.yaml`: grade scale and format patterns (assumed defaults; confirm against a real card)
- `data/samples/` and `data/labels/`: the frozen labelled test set (47 synthetic cards, each with a JSON label)
- `reports/`: saved baseline and cleaning results
- `assets/fonts/`: bundled fonts, so cards look the same on every system
- `src/nebula/schema.py`: the target record, i.e. which fields are in scope
- `src/nebula/dataset/`: builds the test set (`recipes.py` lists every hard case)
- `src/nebula/cleaning/`: Stage 1 (`steps.py` has each fix on its own, `pipeline.py` runs them in order)
- `src/nebula/extraction/`: Stage 2 (`engines.py` the two readers, `layout.py` reads fields by their position, `extractor.py` merges the readings and sets each field's confidence)
- `src/nebula/evaluation/`: the baseline, the scoring and the confidence analysis
- `src/nebula/<stage>/`: one package per pipeline stage (validation, routing, review still to come)
