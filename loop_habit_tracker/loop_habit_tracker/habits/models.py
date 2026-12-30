from django.conf import settings
from django.db import models
from django.utils import timezone


class Habit(models.Model):
    UNIT_CHOICES = [
        ("minutes", "Minutes"),
        ("pages", "Pages"),
        ("glasses", "Glasses"),
        ("lines", "Lines"),
        ("count", "Times"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="habits")
    name = models.CharField(max_length=120)
    goal_amount = models.PositiveIntegerField(default=1)
    unit = models.CharField(max_length=20, choices=UNIT_CHOICES, default="minutes")
    timing_label = models.CharField(max_length=60, blank=True, default="Any time today")

    # Schedule days (0=Mon .. 6=Sun)
    mon = models.BooleanField(default=True)
    tue = models.BooleanField(default=True)
    wed = models.BooleanField(default=True)
    thu = models.BooleanField(default=True)
    fri = models.BooleanField(default=True)
    sat = models.BooleanField(default=True)
    sun = models.BooleanField(default=True)

    reminder_enabled = models.BooleanField(default=False)
    reminder_time = models.TimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.name} ({self.user})"

    def schedule_days_list(self):
        mapping = [
            (self.mon, "Mon"),
            (self.tue, "Tue"),
            (self.wed, "Wed"),
            (self.thu, "Thu"),
            (self.fri, "Fri"),
            (self.sat, "Sat"),
            (self.sun, "Sun"),
        ]
        return [label for flag, label in mapping if flag]

    def schedule_summary(self):
        days = self.schedule_days_list()
        if len(days) == 7:
            return "Every day"
        if days == ["Mon", "Tue", "Wed", "Thu", "Fri"]:
            return "Every weekday"
        if not days:
            return "No days scheduled"
        return ", ".join(
            {
                "Mon": "Monday",
                "Tue": "Tuesday",
                "Wed": "Wednesday",
                "Thu": "Thursday",
                "Fri": "Friday",
                "Sat": "Saturday",
                "Sun": "Sunday",
            }[d]
            for d in days
        )

    def reminder_summary(self):
        if self.reminder_enabled and self.reminder_time:
            formatted = self.reminder_time.strftime("%I:%M %p").lstrip("0").lower()
            return f"{formatted} reminder"
        return "No reminder"

    def is_scheduled_on_weekday(self, weekday_idx: int) -> bool:
        return [self.mon, self.tue, self.wed, self.thu, self.fri, self.sat, self.sun][weekday_idx]


class CheckIn(models.Model):
    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name="checkins")
    date = models.DateField(default=timezone.localdate)
    amount_completed = models.PositiveIntegerField(default=1)
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("habit", "date")
        ordering = ["-date", "-completed_at"]

    def __str__(self):
        return f"{self.habit.name} - {self.date}"


class HabitPause(models.Model):
    """A half-open interval [started_on, ended_on) when a habit was paused."""

    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name="pause_periods")
    started_on = models.DateField(default=timezone.localdate)
    ended_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["started_on"]


class CircleMembership(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="circle_following")
    friend = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="circle_followers")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "friend")
