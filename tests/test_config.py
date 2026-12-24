"""Tests for config/grading.yaml and its loader."""
import pytest
from pydantic import ValidationError

from nebula.config import GradingConfig, load_grading


def valid_config(**overrides):
    data = {
        "grade_scale": {"AA": 10, "FF": 0},
        "enrollment_pattern": ".",
        "course_code_pattern": ".",
        "semester_range": (1, 10),
        "credits_per_course_range": (0, 10),
        "gpa_range": (0, 10),
    }
    data.update(overrides)
    return data


def test_default_config_loads_the_expected_scale():
    config = load_grading()
    assert config.grade_scale["AA"] == 10
    assert config.grade_scale["FF"] == 0
    assert len(config.grade_scale) == 8


def test_gpa_formatting_and_tolerance_have_sensible_defaults():
    config = load_grading()
    assert config.gpa_decimals == 2 and config.gpa_tolerance == 0.01


def test_every_grade_point_is_inside_the_gpa_range():
    config = load_grading()
    low, high = config.gpa_range
    assert all(low <= points <= high for points in config.grade_scale.values())


def test_invalid_regular_expression_is_rejected():
    with pytest.raises(ValidationError):
        GradingConfig(**valid_config(enrollment_pattern="("))


def test_empty_grade_scale_is_rejected():
    with pytest.raises(ValidationError):
        GradingConfig(**valid_config(grade_scale={}))


def test_unknown_setting_is_rejected():
    # A typo in the YAML should fail loudly, not be silently ignored.
    with pytest.raises(ValidationError):
        GradingConfig(**valid_config(grade_scale_typo=1))
