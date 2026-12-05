"""The rules of the Bit: XP, levels, evolution stages, streaks and missed days.

Every function here is pure (no database, no clock), so the rules are easy to
test and the local and hosted versions cannot disagree.
"""
from dataclasses import dataclass
from datetime import date

XP_DAILY_VISIT = 5
XP_READ = 3
XP_READ_BONUS = 5                   # Research & Papers: longer, harder reads
BONUS_CATEGORIES = {"research"}
XP_QUIZ_FIRST_TRY = 5
XP_QUIZ_SECOND_TRY = 3
MAX_QUIZ_ATTEMPTS = 2
XP_MISSED_DAY = 10                  # deducted for each full day without a visit
XP_DAILY_CAP = 250                  # about one full edition read and solved; stops unlimited catch-up

# (stage name, first level, last level, XP at the first level, XP where the next stage starts)
STAGES = [
    ("Baby", 1, 4, 0, 1000),
    ("Toddler", 5, 9, 1000, 2500),
    ("Child", 10, 19, 2500, 5000),
    ("Teen", 20, 34, 5000, 9000),
    ("Adult", 35, 49, 9000, 15000),
    ("Master", 50, 50, 15000, None),
]


@dataclass
class BitState:
    level: int
    stage: str
    stage_number: int
    xp: int
    next_level_xp: int | None      # None at the top level


def xp_for_read(category: str) -> int:
    return XP_READ_BONUS if category in BONUS_CATEGORIES else XP_READ


def xp_for_quiz(attempt: int, correct: bool) -> int:
    """XP for a quiz answer. `attempt` is 1 for the first try, 2 for the second."""
    if not correct:
        return 0
    return {1: XP_QUIZ_FIRST_TRY, 2: XP_QUIZ_SECOND_TRY}.get(attempt, 0)


def within_daily_cap(earned_today: int, amount: int) -> int:
    """How much of `amount` may still be given today. Deductions are never capped."""
    if amount <= 0:
        return amount
    return max(0, min(amount, XP_DAILY_CAP - earned_today))


def level_thresholds() -> list[int]:
    """XP needed to reach each level, index 0 = level 1. Levels are evenly spaced inside a stage."""
    thresholds = []
    for _, first, last, start_xp, end_xp in STAGES:
        count = last - first + 1
        step = (end_xp - start_xp) / count if end_xp is not None else 0
        thresholds += [round(start_xp + step * i) for i in range(count)]
    return thresholds


def bit_state(xp: int) -> BitState:
    """The Bit's level and stage for a given XP total."""
    xp = max(0, xp)
    thresholds = level_thresholds()
    level = max(i + 1 for i, needed in enumerate(thresholds) if xp >= needed)
    for number, (name, first, last, _, _) in enumerate(STAGES, start=1):
        if first <= level <= last:
            next_xp = thresholds[level] if level < len(thresholds) else None
            return BitState(level, name, number, xp, next_xp)
    raise AssertionError("every level belongs to a stage")


@dataclass
class VisitResult:
    xp_change: int          # visit bonus minus the missed-day penalty
    missed_days: int
    penalty: int            # XP deducted for missed days (never more than the reader has)
    streak: int
    first_visit_today: bool


def apply_visit(last_visit: date | None, streak: int, xp: int, today: date) -> VisitResult:
    """What changes when the reader opens the app on `today`.

    * First visit of the day earns the daily bonus.
    * A visit on the day after the last one extends the streak.
    * Each full day missed in between costs XP_MISSED_DAY (XP never drops below 0)
      and the streak starts again at 1.
    """
    if last_visit == today:
        return VisitResult(0, 0, 0, streak, False)
    if last_visit is None:
        return VisitResult(XP_DAILY_VISIT, 0, 0, 1, True)
    missed = max(0, (today - last_visit).days - 1)
    penalty = min(xp, missed * XP_MISSED_DAY)
    new_streak = streak + 1 if missed == 0 else 1
    return VisitResult(XP_DAILY_VISIT - penalty, missed, penalty, new_streak, True)


# ---- rewards ---------------------------------------------------------------------------
# Badges from the original AIbit design. They are worked out from the reader's
# totals each time, so nothing extra is stored and they can never be lost.
# (id, section, name, description, test on the reader's totals)
REWARDS = [
    ("first_read", "Reading", "First Read 📖", "Read your first story", lambda s: s["reads"] >= 1),
    ("read_25", "Reading", "News Nibbler 🗞", "Read 25 stories", lambda s: s["reads"] >= 25),
    ("read_100", "Reading", "The Briefed 📋", "Read 100 stories", lambda s: s["reads"] >= 100),
    ("read_300", "Reading", "Walking Archive 🗄", "Read 300 stories", lambda s: s["reads"] >= 300),
    ("streak_3", "Streaks", "First Flame 🔥", "Visit 3 days in a row", lambda s: s["streak"] >= 3),
    ("streak_7", "Streaks", "Week Warrior 📆", "Keep a 7-day streak", lambda s: s["streak"] >= 7),
    ("streak_14", "Streaks", "Fortnight Focus 🗓", "Keep a 14-day streak", lambda s: s["streak"] >= 14),
    ("streak_30", "Streaks", "Unbreakable 💎", "Keep a 30-day streak", lambda s: s["streak"] >= 30),
    ("quiz_5", "Quizzes", "First Answers ✅", "Solve 5 quizzes", lambda s: s["quizzes"] >= 5),
    ("quiz_25", "Quizzes", "Quick Thinker ⚡", "Solve 25 quizzes", lambda s: s["quizzes"] >= 25),
    ("quiz_100", "Quizzes", "Sharp Mind 🎯", "Solve 100 quizzes", lambda s: s["quizzes"] >= 100),
    ("first_try_10", "Quizzes", "Right First Time 🥇", "Solve 10 quizzes on the first try", lambda s: s["first_try"] >= 10),
    ("cat_explorer", "Explorer", "Full Spectrum 🌈", "Read in all 7 categories", lambda s: len(s["categories"]) >= 7),
    ("arab_pioneer", "Explorer", "Arab AI Pioneer 🌙", "Read 15 Arab World stories", lambda s: s["arab_reads"] >= 15),
    ("researcher", "Explorer", "Paper Trail 📄", "Read 25 Research stories", lambda s: s["research_reads"] >= 25),
    ("liker", "Explorer", "Good Taste ♥", "Like 20 stories", lambda s: s["likes"] >= 20),
    ("stage2", "Evolution", "Growing Up 🌱", "Reach Toddler", lambda s: s["stage_number"] >= 2),
    ("stage3", "Evolution", "Finding Myself 🧒", "Reach Child", lambda s: s["stage_number"] >= 3),
    ("stage4", "Evolution", "Coming of Age 🧑", "Reach Teen", lambda s: s["stage_number"] >= 4),
    ("master", "Evolution", "The Master 👑", "Reach Master", lambda s: s["stage_number"] >= 6),
]


def rewards(totals: dict) -> list[dict]:
    """Every reward with whether this reader has unlocked it."""
    return [{"id": rid, "section": section, "name": name, "description": text, "unlocked": bool(test(totals))}
            for rid, section, name, text, test in REWARDS]
