from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.utils.dateparse import parse_date

from .api_serializers import (
    CheckInCreateSerializer,
    CheckInSerializer,
    CircleMembershipSerializer,
    HabitSerializer,
)
from .models import CheckIn, CircleMembership, Habit
from .services import compute_streaks, pause_habit, resume_habit

User = get_user_model()


class HabitViewSet(viewsets.ModelViewSet):
    serializer_class = HabitSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Habit.objects.filter(user=self.request.user).order_by("id")

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def perform_update(self, serializer):
        was_active = serializer.instance.is_active
        habit = serializer.save()
        if was_active and not habit.is_active:
            pause_habit(habit, timezone.localdate())
        elif not was_active and habit.is_active:
            resume_habit(habit, timezone.localdate())

    @action(detail=True, methods=["post", "delete"], url_path="check-in", url_name="check-in")
    def check_in(self, request, pk=None):
        habit = self.get_object()
        today = timezone.localdate()

        if request.method == "DELETE":
            CheckIn.objects.filter(habit=habit, date=today).delete()
            done_count = CheckIn.objects.filter(
                habit__user=request.user, date=today, habit__is_active=True
            ).count()
            total_count = Habit.objects.filter(user=request.user, is_active=True).count()
            return Response(
                {
                    "habit_id": habit.pk,
                    "completed": False,
                    "done_count": done_count,
                    "total_count": total_count,
                }
            )

        payload = CheckInCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        amount = payload.validated_data.get("amount_completed", habit.goal_amount)
        try:
            with transaction.atomic():
                checkin, created = CheckIn.objects.get_or_create(
                    habit=habit,
                    date=today,
                    defaults={"amount_completed": amount},
                )
        except IntegrityError:
            # A simultaneous retry can race on the unique (habit, date) constraint.
            checkin = CheckIn.objects.get(habit=habit, date=today)
            created = False

        done_count = CheckIn.objects.filter(
            habit__user=request.user, date=today, habit__is_active=True
        ).count()
        total_count = Habit.objects.filter(user=request.user, is_active=True).count()
        return Response(
            {
                "habit_id": habit.pk,
                "completed": True,
                "amount_completed": checkin.amount_completed,
                "done_count": done_count,
                "total_count": total_count,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CheckInViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CheckInSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = CheckIn.objects.filter(habit__user=self.request.user).select_related("habit")
        raw_date = self.request.query_params.get("date")
        if raw_date:
            selected_date = parse_date(raw_date)
            if selected_date is None:
                raise ValidationError({"date": "Use an ISO date such as 2026-12-26."})
            queryset = queryset.filter(date=selected_date)
        raw_habit_id = self.request.query_params.get("habit")
        if raw_habit_id:
            try:
                habit_id = int(raw_habit_id)
            except ValueError as exc:
                raise ValidationError({"habit": "Habit must be an integer ID."}) from exc
            queryset = queryset.filter(habit_id=habit_id)
        return queryset


class CircleMembershipViewSet(viewsets.ModelViewSet):
    serializer_class = CircleMembershipSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return CircleMembership.objects.filter(user=self.request.user).select_related("friend")

    def perform_create(self, serializer):
        friend = serializer.validated_data["friend"]
        if CircleMembership.objects.filter(user=self.request.user, friend=friend).exists():
            raise ValidationError({"friend": "This person is already in your circle."})
        serializer.save(user=self.request.user)


class DashboardAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        habits = list(Habit.objects.filter(user=request.user, is_active=True))
        today_checkins = set(
            CheckIn.objects.filter(habit__in=habits, date=today).values_list("habit_id", flat=True)
        )
        week_start = today - timedelta(days=today.weekday())
        counts_by_day = {
            row["date"]: row["total"]
            for row in CheckIn.objects.filter(
                habit__user=request.user, date__range=(week_start, week_start + timedelta(days=6))
            ).values("date").annotate(total=Count("id"))
        }
        week_days = [
            {
                "date": week_start + timedelta(days=offset),
                "label": ["M", "T", "W", "T", "F", "S", "S"][offset],
                "count": counts_by_day.get(week_start + timedelta(days=offset), 0),
            }
            for offset in range(7)
        ]
        current_streak, longest_streak = compute_streaks(request.user, today)
        return Response(
            {
                "date": today,
                "habits": [
                    {**HabitSerializer(habit).data, "completed": habit.pk in today_checkins}
                    for habit in habits
                ],
                "done_count": len(today_checkins),
                "total_count": len(habits),
                "current_streak": current_streak,
                "longest_streak": longest_streak,
                "week_checkins_total": sum(day["count"] for day in week_days),
                "week_days": week_days,
            }
        )


class ProgressAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        month_start = today.replace(day=1)
        checkins = CheckIn.objects.filter(habit__user=request.user)
        month_checkins = checkins.filter(date__gte=month_start).count()
        current_streak, longest_streak = compute_streaks(request.user, today)

        anchor = today - timedelta(days=today.weekday())
        starts = [anchor - timedelta(weeks=week) for week in range(5, -1, -1)]
        weekly_counts = {
            row["date"]: row["total"]
            for row in checkins.filter(date__gte=starts[0], date__lte=anchor + timedelta(days=6))
            .values("date")
            .annotate(total=Count("id"))
        }
        weekly_bars = []
        for start in starts:
            end = start + timedelta(days=6)
            count = sum(weekly_counts.get(start + timedelta(days=offset), 0) for offset in range(7))
            weekly_bars.append(
                {"label": f"{start.strftime('%b %d').replace(' 0', '')}–{end.day}", "count": count}
            )
        max_bar = max([16, *(bar["count"] for bar in weekly_bars)])
        for bar in weekly_bars:
            bar["height_pct"] = int(bar["count"] / max_bar * 100)

        habits = list(Habit.objects.filter(user=request.user))
        window_start = today - timedelta(days=15)
        completion_counts = {
            row["habit_id"]: row["total"]
            for row in checkins.filter(date__gte=window_start).values("habit_id").annotate(total=Count("id"))
        }
        by_habit = []
        planned_total = completed_total = 0
        for habit in habits:
            planned = sum(
                habit.is_scheduled_on_weekday((today - timedelta(days=offset)).weekday())
                for offset in range(16)
            )
            completed = completion_counts.get(habit.pk, 0)
            pct = min(int(completed / planned * 100), 100) if planned else 0
            planned_total += planned
            completed_total += completed
            by_habit.append(
                {"name": habit.name, "completed": completed, "planned": planned, "pct": pct}
            )
        completion_pct = int(completed_total / planned_total * 100) if planned_total else 0
        return Response(
            {
                "month_checkins": month_checkins,
                "completion_pct": completion_pct,
                "current_streak": current_streak,
                "longest_streak": longest_streak,
                "weekly_bars": weekly_bars,
                "by_habit": by_habit,
            }
        )


class LeaderboardAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        today = timezone.localdate()
        week_start = today - timedelta(days=today.weekday())
        week_end = week_start + timedelta(days=6)
        friend_ids = list(
            CircleMembership.objects.filter(user=request.user).values_list("friend_id", flat=True)
        )
        users = list(User.objects.filter(pk__in=[request.user.pk, *friend_ids]))
        user_ids = [user.pk for user in users]
        stats = {
            row["habit__user_id"]: row
            for row in CheckIn.objects.filter(
                habit__user_id__in=user_ids, date__range=(week_start, week_end)
            )
            .values("habit__user_id")
            .annotate(score=Count("id"), completed=Count("habit_id", distinct=True))
        }
        active_counts = dict(
            Habit.objects.filter(user_id__in=user_ids, is_active=True)
            .values_list("user_id")
            .annotate(total=Count("id"))
        )
        recent = {}
        for checkin in CheckIn.objects.filter(habit__user_id__in=user_ids).select_related("habit").order_by(
            "-date", "-completed_at"
        ):
            recent.setdefault(checkin.habit.user_id, f"{checkin.habit.name} - {checkin.date.strftime('%A')}")

        entries = []
        for user in users:
            stat = stats.get(user.pk, {})
            active_total = max(active_counts.get(user.pk, 0), 1)
            entries.append(
                {
                    "name": user.first_name or user.username,
                    "completed": min(stat.get("completed", 0), active_total),
                    "total": active_total,
                    "score": stat.get("score", 0),
                    "most_recent": recent.get(user.pk, "No check-ins yet"),
                }
            )
        entries.sort(key=lambda entry: entry["score"], reverse=True)
        for index, entry in enumerate(entries, start=1):
            entry["rank"] = f"{index:02d}"
        return Response({"week_ending": week_end, "entries": entries})
