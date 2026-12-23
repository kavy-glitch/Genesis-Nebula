"""Tests for the confidence analysis. Every expected number is worked out by hand."""
import pytest

from nebula.evaluation.confidence import accept_above, auroc, describe, pairs_of, sweep
from nebula.evaluation.metrics import FieldResult, SampleScore


def field(key, confidence, correct):
    return FieldResult(key=key, correct=correct, accepted=True, predicted="x", truth="x", confidence=confidence)


def card(*items):
    return SampleScore("t", ["clean"], "dev", [field(f"f{index}", confidence, correct) for index, (confidence, correct) in enumerate(items)])


def test_a_perfect_ranking_scores_one_and_a_reversed_one_scores_zero():
    assert auroc([(0.9, True), (0.8, True), (0.3, False)]) == 1.0
    assert auroc([(0.2, True), (0.8, False)]) == 0.0


def test_ties_count_half_and_one_win_in_two_is_a_half():
    assert auroc([(0.5, True), (0.5, False)]) == 0.5
    assert auroc([(0.9, True), (0.4, True), (0.6, False)]) == 0.5  # 0.9 beats 0.6, 0.4 does not


def test_the_ranking_score_is_undefined_without_both_kinds_of_field():
    assert auroc([(0.9, True), (0.8, True)]) is None
    assert auroc([(0.1, False)]) is None


def test_describe_gives_the_mean_confidence_of_right_and_wrong_fields():
    summary = describe([(0.9, True), (0.7, True), (0.2, False)])
    assert summary["mean_confidence_right"] == 0.8
    assert summary["mean_confidence_wrong"] == 0.2
    assert summary["wrong_fields"] == 1 and summary["auroc"] == 1.0


def test_a_field_is_accepted_when_its_confidence_reaches_the_cut_off():
    fields = [field("a", 0.5, True), field("b", 0.49, True), field("c", None, False)]
    assert [item.accepted for item in accept_above(fields, 0.5)] == [True, False, False]  # no confidence counts as 0


def test_the_threshold_table_counts_reviews_and_silent_errors():
    scores = [card((0.95, True), (0.9, True), (0.6, False), (0.4, True))]
    low, high = sweep(scores, (0.5, 0.7))
    assert low["review_rate"] == 0.25 and low["wrong_accepted"] == 1  # only the 0.4 field goes to a human
    assert low["silent_error_rate"] == pytest.approx(1 / 3, abs=1e-4) and low["wrong_caught"] == 0.0
    assert high["review_rate"] == 0.5 and high["wrong_accepted"] == 0  # the wrong 0.6 field now goes to a human too
    assert high["silent_error_rate"] == 0.0 and high["wrong_caught"] == 1.0


def test_pairs_are_collected_from_every_card():
    assert pairs_of([card((0.9, True)), card((0.2, False), (0.7, True))]) == [(0.9, True), (0.2, False), (0.7, True)]
