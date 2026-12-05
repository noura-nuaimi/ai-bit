from datetime import date

from aibit import game


def test_xp_values_match_the_design():
    assert game.xp_for_read("trends") == 3 and game.xp_for_read("arabworld") == 3
    assert game.xp_for_read("research") == 5
    assert game.xp_for_quiz(1, True) == 5 and game.xp_for_quiz(2, True) == 3
    assert game.xp_for_quiz(1, False) == 0 and game.xp_for_quiz(3, True) == 0


def test_levels_and_stages_follow_the_xp_table():
    assert (game.bit_state(0).level, game.bit_state(0).stage) == (1, "Baby")
    assert (game.bit_state(999).level, game.bit_state(999).stage) == (4, "Baby")
    assert (game.bit_state(1000).level, game.bit_state(1000).stage) == (5, "Toddler")
    assert (game.bit_state(2500).level, game.bit_state(2500).stage) == (10, "Child")
    assert (game.bit_state(5000).level, game.bit_state(5000).stage) == (20, "Teen")
    assert (game.bit_state(9000).level, game.bit_state(9000).stage) == (35, "Adult")
    assert (game.bit_state(15000).level, game.bit_state(15000).stage) == (50, "Master")
    assert game.bit_state(99999).next_level_xp is None


def test_level_thresholds_always_increase():
    thresholds = game.level_thresholds()
    assert len(thresholds) == 50 and thresholds == sorted(set(thresholds))
    assert game.bit_state(0).next_level_xp == thresholds[1]


def test_first_visit_and_same_day_visit():
    first = game.apply_visit(None, 0, 0, date(2026, 12, 4))
    assert (first.xp_change, first.streak, first.first_visit_today) == (5, 1, True)
    again = game.apply_visit(date(2026, 12, 4), 1, 25, date(2026, 12, 4))
    assert (again.xp_change, again.streak, again.first_visit_today) == (0, 1, False)


def test_consecutive_day_extends_the_streak():
    visit = game.apply_visit(date(2026, 12, 3), 4, 200, date(2026, 12, 4))
    assert (visit.streak, visit.missed_days, visit.xp_change) == (5, 0, 5)


def test_missed_days_cost_xp_and_reset_the_streak():
    visit = game.apply_visit(date(2026, 12, 1), 9, 200, date(2026, 12, 4))
    assert (visit.missed_days, visit.streak) == (2, 1)
    assert visit.xp_change == 5 - 2 * game.XP_MISSED_DAY


def test_missed_days_can_lower_the_level_but_never_below_zero_xp():
    assert game.bit_state(1010).stage == "Toddler"
    visit = game.apply_visit(date(2026, 12, 1), 3, 1010, date(2026, 12, 4))
    assert game.bit_state(1010 + visit.xp_change).stage == "Baby"          # two missed days: the Bit shrinks
    long_gap = game.apply_visit(date(2026, 1, 1), 3, 110, date(2026, 12, 4))
    assert long_gap.xp_change == 5 - 110                    # the deduction stops at the XP the reader has


def test_rewards_unlock_from_the_readers_totals():
    from aibit.game import rewards
    new = {"reads": 0, "streak": 0, "quizzes": 0, "first_try": 0, "categories": set(), "arab_reads": 0,
           "research_reads": 0, "likes": 0, "level": 1, "stage_number": 1}
    assert not any(r["unlocked"] for r in rewards(new))
    keen = {**new, "reads": 30, "streak": 3, "quizzes": 6, "first_try": 4, "level": 5, "stage_number": 2}
    won = {r["id"] for r in rewards(keen) if r["unlocked"]}
    assert won == {"first_read", "read_25", "streak_3", "quiz_5", "stage2"}
    assert len(rewards(new)) == 20


def test_the_daily_cap_limits_gains_but_not_deductions():
    assert game.within_daily_cap(0, 5) == 5
    cap = game.XP_DAILY_CAP
    assert game.within_daily_cap(cap - 2, 5) == 2 and game.within_daily_cap(cap, 5) == 0
    assert game.within_daily_cap(cap, -10) == -10
