"""Grading and format rules, loaded from config/grading.yaml.

Plain-English logic: the rules that describe a grade card (which letter grades exist, how many
points each is worth, what an enrollment number looks like) belong to the institute, not to the
pipeline. So they live in a YAML file. This module reads that file once and checks that it is
sensible. Another institute's card should need a different YAML file, not different code.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional, Tuple

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from nebula.paths import CONFIG_DIR

DEFAULT_CONFIG_PATH = CONFIG_DIR / "grading.yaml"


class GradingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grade_scale: Dict[str, float]
    enrollment_pattern: str
    course_code_pattern: str
    semester_range: Tuple[int, int]
    credits_per_course_range: Tuple[float, float]
    gpa_range: Tuple[float, float]
    gpa_decimals: int = 2  # SGPA and CGPA are printed with this many decimal places
    gpa_tolerance: float = 0.01  # how far a printed GPA may be from the recomputed one (rounding conventions differ)

    @field_validator("grade_scale")
    @classmethod
    def _scale_must_not_be_empty(cls, value: Dict[str, float]) -> Dict[str, float]:
        if not value:
            raise ValueError("grade_scale must not be empty")
        return value

    @field_validator("enrollment_pattern", "course_code_pattern")
    @classmethod
    def _pattern_must_be_a_valid_regex(cls, value: str) -> str:
        try:
            re.compile(value)
        except re.error as exc:
            raise ValueError(f"not a valid regular expression: {exc}") from exc
        return value


@lru_cache(maxsize=None)
def load_grading(path: Optional[Path] = None) -> GradingConfig:
    """Read and validate the grading config. The result is cached, so the file is read once."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    with config_path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    return GradingConfig(**raw)
