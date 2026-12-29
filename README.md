# NEBULA

![tests](https://github.com/kavy-glitch/Genesis-Nebula/actions/workflows/tests.yml/badge.svg)

NEBULA reads scanned English-language academic grade cards and turns them into structured records. When it isn't sure about a reading, it is designed to send it to a human instead of guessing.

Built for **Genesis 2.0** (CEV × ACM SVNIT), Data & AI track, Problem Statement 03.

## Status

Phase 5 is complete.

| Component | Status |
|---|---|
| Labelled test set and baseline | ✅ Done |
| Stage 1: image cleaning | ✅ Done |
| Stage 2: text extraction | ✅ Done |
| Stage 3: validation | ✅ Done |
| Confidence routing | ✅ Done |
| Human review | ⏳ Planned |

## Quick start

**Requirements:** Python 3.10 or newer and Tesseract OCR.

### 1. Install Tesseract

- **macOS:** `brew install tesseract`
- **Debian/Ubuntu:** `sudo apt install tesseract-ocr`
- **Windows:** install the [UB-Mannheim build](https://github.com/UB-Mannheim/tesseract/wiki)

### 2. Get the code

```bash
git clone https://github.com/kavy-glitch/Genesis-Nebula.git
cd Genesis-Nebula
```

### 3. Install dependencies

macOS / Linux:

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

If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process Bypass` first.

### 4. Check the setup

```bash
python -m nebula.doctor
python -m pytest -q
```

## Usage

| Task | Command |
|---|---|
| Score the baseline (dev split) | `python -m nebula.evaluation.run_baseline --split dev` |
| Score the baseline on cleaned images | `python -m nebula.evaluation.run_baseline --split dev --clean` |
| Run cleaning and save images | `python -m nebula.cleaning.run --split dev --save-images` |
| Run cleaning and extraction, with scores | `python -m nebula.extraction.run --split dev` |
| Try extraction on a few cards | `python -m nebula.extraction.run --split dev --only dev_01,dev_02` |
| Check the baseline runs on the test split (no scores) | `python -m nebula.evaluation.run_baseline --split test --check` |
| Rebuild the frozen test set | `python -m nebula.dataset.build --force` |
| Run validation on saved extraction results | `python -m nebula.validation.run --split dev` |
| Calibrate confidence | `python -m nebula.routing.calibrate` |
| Apply the automation boundary | `python -m nebula.routing.run` |
| Run full pipeline live on one or more unseen images | `python -m nebula.inspect path/to/card1.png [card2.png] --json` |

## Data

The frozen set contains 47 synthetic grade cards, each with a JSON label. The **test split stays sealed until Phase 7**, so use the dev split while developing.

## Project structure

## Project structure

```text
├── assets/fonts/     Bundled fonts
├── config/           Grade scale, format patterns, calibration and automation policy
├── data/
│   ├── samples/      Grade card images
│   └── labels/       JSON labels
├── docs/             Plan, decisions and requirements
├── reports/          Baseline, cleaning, extraction, validation and routing results
├── src/nebula/
│   ├── dataset/      Synthetic data generation
│   ├── cleaning/     Stage 1: image cleaning
│   ├── extraction/   Stage 2: dual-OCR extraction and raw confidence
│   ├── validation/   Stage 3: independent rules and conflict detection
│   ├── routing/      Phase 5: confidence calibration and automation boundary
│   ├── review/       Human review app (planned)
│   ├── evaluation/   Baseline and metrics
│   ├── inspect.py    Live CLI for single or multiple unseen images
│   └── schema.py     Target record
├── tests/            Test suite
└── CHECKS.md         Buddy-check verification report
```

## Validation & confidence overview

- **Stage 2 confidence:** Dual-OCR agreement (Tesseract + RapidOCR). Agreement averages both confidences; disagreement keeps the higher-confidence reading with `0.5 × max_conf × SequenceMatcher_ratio`; single-engine readings are halved; missing or blot-obscured fields (`>= 20%` dark-blot overlap) get `0.0`.
- **Stage 3 validation (independent of Stage 2 confidence):** Schema/regex/2-decimal GPA checks, lossless normalization, tie-breaking via valid rules, within-card checks (`sgpa_matches_courses`, `total_credits_match_courses`, `cgpa_equals_sgpa_in_sem1`, `no_duplicate_courses`), and cross-card checks (`same_student_same_details`, `same_semester_agrees`, `cgpa_follows_history`).
- **Automation boundary (Phase 5):** Fields are grouped into trust classes calibrated on `dev` (`config/calibration.json`) and auto-accepted only when they hold one valid value, belong to a proven class (`<= 1%` error at 95% confidence), and have zero rule flags. Full details are in [docs/DECISIONS.md](docs/DECISIONS.md) (D28–D47) and buddy-check logs in [CHECKS.md](CHECKS.md).

## Documentation

- [Implementation plan](docs/IMPLEMENTATION_PLAN.md)
- [Design decisions](docs/DECISIONS.md)
- [Requirements](docs/requirements.yaml)
- [Buddy checks](CHECKS.md)