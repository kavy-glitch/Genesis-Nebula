"""Where things live, worked out from this file's own location.

Plain-English logic: every folder the project uses is computed from where the code sits, not from the
folder you happen to run a command in, and always through pathlib. That is what lets the same code run
on macOS, Windows and Linux, and from any terminal folder.
"""
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"
DATA_DIR = REPO_ROOT / "data"
SAMPLES_DIR = DATA_DIR / "samples"
LABELS_DIR = DATA_DIR / "labels"
CLEANED_DIR = DATA_DIR / "cleaned"
REPORTS_DIR = REPO_ROOT / "reports"
FONTS_DIR = REPO_ROOT / "assets" / "fonts"
