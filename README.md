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

## Data

The frozen set contains 47 synthetic grade cards, each with a JSON label. The **test split stays sealed until Phase 7**, so use the dev split while developing.

## Project structure

```text
├── assets/fonts/     Bundled fonts
├── config/           Grade scale and format patterns
├── data/
│   ├── samples/      Grade card images
│   └── labels/       JSON labels
├── docs/             Plan, decisions and requirements
├── reports/          Baseline, cleaning and extraction results
├── src/nebula/
│   ├── dataset/      Synthetic data generation
│   ├── cleaning/     Stage 1
│   ├── extraction/   Stage 2
│   ├── evaluation/   Baseline and metrics
│   └── schema.py     Target record
└── tests/            Test suite
```

## Documentation

- [Implementation plan](docs/IMPLEMENTATION_PLAN.md)
- [Design decisions](docs/DECISIONS.md)
- [Requirements](docs/requirements.yaml)
