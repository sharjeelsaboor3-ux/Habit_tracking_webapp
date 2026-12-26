from datetime import date, timedelta

from .models import CheckIn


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
