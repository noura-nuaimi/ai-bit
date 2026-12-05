"""The evaluation's arithmetic, checked against values worked out by hand."""
import pytest

from evaluation.stats import cohen_kappa, rate, wilson_interval


def test_wilson_interval_matches_known_values():
    low, high = wilson_interval(38, 40)
    assert round(low, 3) == 0.835 and round(high, 3) == 0.986       # 95% observed, but 90% is not certain
    assert wilson_interval(0, 0) == (0.0, 0.0)
    low, high = wilson_interval(5, 5)
    assert high == 1.0 and round(low, 2) == 0.57                    # five out of five still leaves a wide range


def test_cohen_kappa():
    assert cohen_kappa([True, True, False, False], [True, True, False, False]) == 1.0
    assert cohen_kappa([True, False, True, False], [True, True, False, False]) == 0.0
    assert cohen_kappa([True, True, True], [True, True, True]) == 1.0
    with pytest.raises(AssertionError):
        cohen_kappa([True], [True, False])


def test_rate_reports_count_share_and_interval():
    result = rate(9, 10)
    assert result["count"] == 9 and result["total"] == 10 and result["rate"] == 0.9
    assert result["ci95"][0] < 0.9 < result["ci95"][1]


def test_pilot_scores_time_the_three_story_task_and_compare_the_lists():
    from evaluation.score import pilot_scores
    stamp = lambda second: f"2026-12-05T10:00:{second:02d}+00:00"
    reader = {"reader": "P1",
              "activity": {"reads": [{"story_id": "a", "at": stamp(0)}, {"story_id": "b", "at": stamp(20)},
                                     {"story_id": "c", "at": stamp(40)}],
                           "quiz": [{"story_id": "a", "attempt": 1, "correct": True, "at": stamp(15)},
                                    {"story_id": "c", "attempt": 1, "correct": True, "at": stamp(55)}]},
              "pilot": {"useful_for_you": 5, "useful_newest": 3, "answers": {"easy": 4}}}
    scores = pilot_scores({"readers": [reader, {"reader": "P2", "activity": {"reads": [], "quiz": []}, "pilot": None}]})
    assert scores["readers"][0]["task_seconds"] == 55 and scores["readers"][0]["difference"] == 2
    assert scores["task"]["within_5_minutes"]["count"] == 1 and scores["for_you"]["mean_difference"] == 2


def test_the_guided_task_time_is_used_when_the_app_measured_it():
    from evaluation.score import pilot_scores
    reader = {"reader": "P1", "activity": {"reads": [], "quiz": []},
              "pilot": {"useful_for_you": 4, "useful_newest": 4, "answers": {}, "task_seconds": 142, "task_categories": ["a", "b", "c"]}}
    scores = pilot_scores({"readers": [reader]})
    assert scores["readers"][0]["task_seconds"] == 142 and scores["task"]["within_5_minutes"]["count"] == 1
