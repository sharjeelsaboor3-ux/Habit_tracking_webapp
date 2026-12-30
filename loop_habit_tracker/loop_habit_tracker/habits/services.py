from datetime import date, timedelta

from .models import CheckIn, Habit, HabitPause


def compute_streaks(user, today: date) -> tuple[int, int]:
    active_dates = set(CheckIn.objects.filter(habit__user=user).values_list("date", flat=True))
    if not active_dates:
        return 0, 0

    current = 0
    cursor = today if today in active_dates else today - timedelta(days=1)
    while cursor in active_dates:
        current += 1
        cursor -= timedelta(days=1)

    longest = 0
    run = 0
    previous = None
    for checkin_date in sorted(active_dates):
        run = run + 1 if previous and (checkin_date - previous).days == 1 else 1
        longest = max(longest, run)
        previous = checkin_date
    return current, longest


def compute_habit_streak(habit: Habit, today: date) -> tuple[int, int]:
    """Return a calendar-day streak with recorded pause dates excluded."""
    checkin_dates = set(habit.checkins.values_list("date", flat=True))
    if not checkin_dates:
        return 0, 0

    pause_periods = list(habit.pause_periods.values_list("started_on", "ended_on"))

    def is_paused(day: date) -> bool:
        return any(start <= day and (end is None or day < end) for start, end in pause_periods)

    def counts_for_streak(day: date) -> bool:
        return not is_paused(day) and habit.is_scheduled_on_weekday(day.weekday())

    first_day = min(checkin_dates)
    longest = 0
    run = 0
    cursor = first_day
    while cursor <= today:
        if not counts_for_streak(cursor):
            cursor += timedelta(days=1)
            continue
        if cursor in checkin_dates:
            run += 1
            longest = max(longest, run)
        else:
            run = 0
        cursor += timedelta(days=1)

    current = 0
    cursor = today if today in checkin_dates or not counts_for_streak(today) else today - timedelta(days=1)
    while cursor >= first_day:
        if not counts_for_streak(cursor):
            cursor -= timedelta(days=1)
            continue
        if cursor not in checkin_dates:
            break
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


def pause_habit(habit: Habit, today: date) -> None:
    if not habit.pause_periods.filter(ended_on__isnull=True).exists():
        HabitPause.objects.create(habit=habit, started_on=today)
    if habit.is_active:
        habit.is_active = False
        habit.save(update_fields=["is_active"])


def resume_habit(habit: Habit, today: date) -> None:
    pause = habit.pause_periods.filter(ended_on__isnull=True).order_by("-started_on").first()
    if pause:
        pause.ended_on = today
        pause.save(update_fields=["ended_on"])
    if not habit.is_active:
        habit.is_active = True
        habit.save(update_fields=["is_active"])
