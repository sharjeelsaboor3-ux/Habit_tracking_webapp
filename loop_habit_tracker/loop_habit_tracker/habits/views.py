import json
from datetime import date, timedelta
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import HabitForm, RegisterForm, SignInForm
from .models import CheckIn, CircleMembership, Habit
from .services import compute_habit_streak, pause_habit, resume_habit
from .chat_agent import ChatAgentError, handle_chat

User = get_user_model()


def _compute_streaks(user, today: date):
    active_dates = set(
        CheckIn.objects.filter(habit__user=user).values_list("date", flat=True)
    )
    if not active_dates:
        return 0, 0

    # Current streak (allows missing today if yesterday was checked in)
    current = 0
    cursor = today if today in active_dates else (today - timedelta(days=1))
    while cursor in active_dates:
        current += 1
        cursor -= timedelta(days=1)

    # Longest streak
    ordered = sorted(active_dates)
    longest = 0
    run = 0
    prev = None
    for d in ordered:
        if prev is not None and (d - prev).days == 1:
            run += 1
        else:
            run = 1
        longest = max(longest, run)
        prev = d

    return current, longest


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = SignInForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["username"].strip().lower()
        password = form.cleaned_data["password"]
        user_obj = User.objects.filter(email__iexact=email).first()
        user = authenticate(
            request,
            username=user_obj.username if user_obj else email,
            password=password,
        )
        if user is not None:
            login(request, user)
            return redirect(request.GET.get("next") or "dashboard")
        form.add_error(None, "Invalid email or password.")

    return render(request, "auth/login.html", {"form": form})


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        name = form.cleaned_data["name"].strip()
        email = form.cleaned_data["email"].strip().lower()
        password = form.cleaned_data["password"]
        base_username = email.split("@")[0][:24] or "user"
        username = base_username
        counter = 1
        while User.objects.filter(username=username).exists():
            username = f"{base_username}{counter}"
            counter += 1

        user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=name,
        )
        login(request, user)
        messages.success(request, "Account created. Start with one small habit.")
        return redirect("dashboard")

    return render(request, "auth/register.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("login")


@login_required
def dashboard_view(request):
    today = timezone.localdate()
    habits = list(Habit.objects.filter(user=request.user, is_active=True))
    today_checkins = set(
        CheckIn.objects.filter(habit__in=habits, date=today).values_list("habit_id", flat=True)
    )

    habit_rows = []
    for h in habits:
        done = h.id in today_checkins
        meta_right = h.timing_label or (
            h.reminder_time.strftime("%I:%M %p").lstrip("0").lower()
            if h.reminder_time
            else "Today"
        )
        habit_rows.append(
            {
                "habit": h,
                "done": done,
                "meta_right": meta_right,
            }
        )

    done_count = len(today_checkins)
    total_count = len(habits)
    current_streak, longest_streak = _compute_streaks(request.user, today)

    # Current week Monday..Sunday
    week_start = today - timedelta(days=today.weekday())
    week_days = []
    week_checkins_total = 0
    for i in range(7):
        day_date = week_start + timedelta(days=i)
        count = CheckIn.objects.filter(habit__user=request.user, date=day_date).count()
        week_checkins_total += count
        week_days.append(
            {
                "label": ["M", "T", "W", "T", "F", "S", "S"][i],
                "date": day_date,
                "count": count,
                "is_today": day_date == today,
            }
        )

    # Best habit by total check-ins
    best_habit = None
    best_count = 0
    for h in Habit.objects.filter(user=request.user):
        c = h.checkins.count()
        if c > best_count:
            best_count = c
            best_habit = h

    # Circle comparison
    circle_ids = list(
        CircleMembership.objects.filter(user=request.user).values_list("friend_id", flat=True)
    )
    circle_msg = "Invite friends to compare weekly check-ins."
    if circle_ids:
        my_week = week_checkins_total
        top_friend_count = 0
        top_friend_name = ""
        for fid in circle_ids:
            fc = CheckIn.objects.filter(habit__user_id=fid, date__gte=week_start).count()
            if fc > top_friend_count:
                top_friend_count = fc
                friend_obj = User.objects.filter(id=fid).first()
                top_friend_name = friend_obj.first_name or friend_obj.username if friend_obj else "Friend"
        diff = top_friend_count - my_week
        if diff > 0:
            circle_msg = f"You're {diff} check-ins behind {top_friend_name}"
        else:
            circle_msg = f"You're leading your circle this week"

    context = {
        "today_formatted": today.strftime("%A, %B %d").replace(" 0", " "),
        "habit_rows": habit_rows,
        "done_count": done_count,
        "total_count": total_count,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "week_checkins_total": week_checkins_total,
        "week_target": max(total_count * 5, 1),
        "best_habit": best_habit,
        "best_habit_count": best_count,
        "week_days": week_days,
        "circle_msg": circle_msg,
    }
    return render(request, "habits/dashboard.html", context)


@login_required
def habits_list_view(request):
    habits = list(Habit.objects.filter(user=request.user))
    for habit in habits:
        habit.current_streak, habit.longest_streak = compute_habit_streak(habit, timezone.localdate())
    active_count = sum(1 for h in habits if h.is_active)
    return render(
        request,
        "habits/habits_list.html",
        {"habits": habits, "active_count": active_count},
    )


@login_required
def habit_create_view(request):
    form = HabitForm(request.POST or None, initial={"goal_amount": 5, "unit": "minutes"})
    if request.method == "POST" and form.is_valid():
        habit = form.save(commit=False)
        habit.user = request.user
        habit.save()
        messages.success(request, f"Added '{habit.name}'.")
        return redirect("habits_list")
    return render(request, "habits/habit_form.html", {"form": form})


@login_required
def habit_edit_view(request, habit_id):
    habit = get_object_or_404(Habit, id=habit_id, user=request.user)
    form = HabitForm(request.POST or None, instance=habit)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Updated '{habit.name}'.")
        return redirect("habits_list")
    return render(request, "habits/habit_form.html", {"form": form, "habit": habit})


@login_required
@require_POST
def habit_toggle_view(request, habit_id):
    habit = get_object_or_404(Habit, id=habit_id, user=request.user)
    if habit.is_active:
        pause_habit(habit, timezone.localdate())
    else:
        resume_habit(habit, timezone.localdate())
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"id": habit.id, "is_active": habit.is_active})
    return redirect("habits_list")


@login_required
@require_POST
def checkin_toggle_view(request, habit_id):
    habit = get_object_or_404(Habit, id=habit_id, user=request.user)
    today = timezone.localdate()
    existing = CheckIn.objects.filter(habit=habit, date=today).first()
    if existing:
        existing.delete()
        completed = False
    else:
        CheckIn.objects.create(habit=habit, date=today, amount_completed=habit.goal_amount)
        completed = True

    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        done_count = CheckIn.objects.filter(habit__user=request.user, date=today).count()
        total_count = Habit.objects.filter(user=request.user, is_active=True).count()
        return JsonResponse(
            {"habit_id": habit.id, "completed": completed, "done_count": done_count, "total_count": total_count}
        )
    return redirect("dashboard")


@login_required
def chat_view(request):
    return render(request, "habits/chat.html")


@login_required
@require_POST
def chat_message_view(request):
    if request.content_type != "application/json":
        return JsonResponse({"error": "Send a JSON request."}, status=400)
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON."}, status=400)
    message = payload.get("message") if isinstance(payload, dict) else None
    if not isinstance(message, str) or not message.strip():
        return JsonResponse({"error": "Enter a message first."}, status=400)
    if len(message) > 1000:
        return JsonResponse({"error": "Messages must be 1,000 characters or fewer."}, status=400)
    try:
        result = handle_chat(request.user, message.strip(), request.session)
    except ChatAgentError as exc:
        return JsonResponse({"error": str(exc)}, status=503)
    except Exception:
        return JsonResponse({"error": "The assistant could not complete that safely. Please try again."}, status=502)
    return JsonResponse(result)


@login_required
def progress_view(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    month_checkins = CheckIn.objects.filter(habit__user=request.user, date__gte=month_start).count()
    current_streak, longest_streak = _compute_streaks(request.user, today)

    # 6 weekly buckets ending near today
    weekly_bars = []
    anchor = today - timedelta(days=today.weekday())
    buckets = [anchor - timedelta(weeks=w) for w in range(5, -1, -1)]
    max_bar = 16
    for start in buckets:
        end = start + timedelta(days=6)
        count = CheckIn.objects.filter(habit__user=request.user, date__range=(start, end)).count()
        max_bar = max(max_bar, count)
        label = f"{start.strftime('%b %d').replace(' 0', '')}–{end.day}"
        weekly_bars.append({"label": label, "count": count})

    for bar in weekly_bars:
        bar["height_pct"] = int((bar["count"] / max_bar) * 100) if max_bar else 0

    habits = list(Habit.objects.filter(user=request.user))
    by_habit = []
    planned_total = 0
    completed_total = 0
    window_days = 16
    for h in habits:
        planned = sum(
            1
            for offset in range(window_days)
            if h.is_scheduled_on_weekday((today - timedelta(days=offset)).weekday())
        )
        completed = CheckIn.objects.filter(
            habit=h, date__gte=today - timedelta(days=window_days - 1)
        ).count()
        pct = int((completed / planned) * 100) if planned else 0
        planned_total += planned
        completed_total += completed
        by_habit.append(
            {
                "name": h.name,
                "completed": completed,
                "planned": planned,
                "pct": min(pct, 100),
            }
        )

    completion_pct = int((completed_total / planned_total) * 100) if planned_total else 0

    context = {
        "range_label": f"{month_start.strftime('%B %d')}–{today.day}, {today.year}".replace(" 0", " "),
        "month_checkins": month_checkins,
        "completion_pct": completion_pct,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "weekly_bars": weekly_bars,
        "by_habit": by_habit,
    }
    return render(request, "habits/progress.html", context)


@login_required
def leaderboard_view(request):
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    friend_ids = list(
        CircleMembership.objects.filter(user=request.user).values_list("friend_id", flat=True)
    )
    users = list(User.objects.filter(id__in=[request.user.id] + friend_ids))

    entries = []
    for u in users:
        total_habits = max(Habit.objects.filter(user=u, is_active=True).count(), 1)
        week_checkins = (
            CheckIn.objects.filter(habit__user=u, date__range=(week_start, week_end))
            .values("habit_id")
            .distinct()
            .count()
        )
        latest = CheckIn.objects.filter(habit__user=u).select_related("habit").first()
        most_recent = (
            f"{latest.habit.name} - {latest.date.strftime('%A')}" if latest else "No check-ins yet"
        )
        display_name = u.first_name or u.username
        entries.append(
            {
                "name": display_name,
                "completed": min(week_checkins, total_habits),
                "total": total_habits,
                "score": CheckIn.objects.filter(habit__user=u, date__range=(week_start, week_end)).count(),
                "most_recent": most_recent,
            }
        )

    entries.sort(key=lambda x: x["score"], reverse=True)
    for idx, row in enumerate(entries, start=1):
        row["rank"] = f"{idx:02d}"

    context = {
        "entries": entries,
        "week_end_label": f"Ending {week_end.strftime('%A, %B %d')}".replace(" 0", " "),
        "is_demo": False,
    }
    return render(request, "habits/leaderboard.html", context)
