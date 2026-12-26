from django.contrib import admin
from .models import Habit, CheckIn, CircleMembership


@admin.register(Habit)
class HabitAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "goal_amount", "unit", "is_active", "reminder_enabled", "reminder_time")
    list_filter = ("is_active", "reminder_enabled", "unit")


@admin.register(CheckIn)
class CheckInAdmin(admin.ModelAdmin):
    list_display = ("habit", "date", "amount_completed", "completed_at")
    list_filter = ("date",)


@admin.register(CircleMembership)
class CircleMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "friend", "created_at")
