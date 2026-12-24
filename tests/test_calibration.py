"""Tests for the calibration statistics. Every expected number is worked out by hand."""
import pytest

from nebula.evaluation.calibration import brier_score, expected_calibration_error, reliability_table, wilson_interval, z_for

MIXED = [(0.1, False), (0.1, False), (0.1, True), (0.95, True), (0.95, True)]


def test_the_normal_multiplier_for_95_percent_is_1_96():
    assert z_for(0.95) == pytest.approx(1.96, abs=0.001)


def test_no_data_means_no_knowledge():
    assert wilson_interval(0, 0) == (0.0, 1.0)


def test_a_perfect_small_sample_proves_little():
    low, high = wilson_interval(10, 10)
    assert low == pytest.approx(0.7224, abs=0.001) and high == pytest.approx(1.0)


def test_a_large_error_free_sample_proves_a_lot():
    assert wilson_interval(699, 699)[0] > 0.994
    assert wilson_interval(0, 10)[1] == pytest.approx(0.2775, abs=0.001)


def test_brier_score_by_hand():
    assert brier_score([(0.9, True), (0.2, False)]) == pytest.approx((0.01 + 0.04) / 2)


def test_reliability_bands_report_stated_confidence_against_observed_accuracy():
    low, high = reliability_table(MIXED)
    assert (low["from"], low["fields"], low["mean_confidence"], low["accuracy"]) == (0.0, 3, 0.1, 0.3333)
    assert (high["to"], high["fields"], high["mean_confidence"], high["accuracy"]) == (1.0, 2, 0.95, 1.0)


def test_expected_calibration_error_by_hand():
    # 3/5 of the fields are off by |0.3333 - 0.1|, 2/5 by |1.0 - 0.95|
    assert expected_calibration_error(MIXED) == pytest.approx(0.6 * 0.2333 + 0.4 * 0.05, abs=1e-4)


def test_a_perfectly_calibrated_system_has_no_error():
    assert expected_calibration_error([(0.9, True)] * 9 + [(0.9, False)]) == pytest.approx(0.0)
