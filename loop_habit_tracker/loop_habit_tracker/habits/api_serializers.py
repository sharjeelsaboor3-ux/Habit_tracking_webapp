from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import CheckIn, CircleMembership, Habit

User = get_user_model()


class HabitSerializer(serializers.ModelSerializer):
    schedule_summary = serializers.CharField(read_only=True)
    reminder_summary = serializers.CharField(read_only=True)

    class Meta:
        model = Habit
        fields = [
            "id",
            "name",
            "goal_amount",
            "unit",
            "timing_label",
            "mon",
            "tue",
            "wed",
            "thu",
            "fri",
            "sat",
            "sun",
            "schedule_summary",
            "reminder_enabled",
            "reminder_time",
            "reminder_summary",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]
        extra_kwargs = {
            "name": {"required": True},
            "reminder_time": {"required": False, "allow_null": True},
        }

    def validate_goal_amount(self, value):
        if value < 1:
            raise serializers.ValidationError("Goal amount must be at least 1.")
        return value


class CheckInSerializer(serializers.ModelSerializer):
    habit_name = serializers.CharField(source="habit.name", read_only=True)

    class Meta:
        model = CheckIn
        fields = ["id", "habit", "habit_name", "date", "amount_completed", "completed_at"]
        read_only_fields = fields


class CheckInCreateSerializer(serializers.Serializer):
    amount_completed = serializers.IntegerField(min_value=1, required=False)


class CircleMembershipSerializer(serializers.ModelSerializer):
    friend = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(), write_only=True
    )
    friend_id = serializers.IntegerField(source="friend.id", read_only=True)
    friend_name = serializers.SerializerMethodField()

    class Meta:
        model = CircleMembership
        fields = ["id", "friend", "friend_id", "friend_name", "created_at"]
        read_only_fields = ["id", "friend_id", "friend_name", "created_at"]

    def get_friend_name(self, membership):
        return membership.friend.first_name or membership.friend.username

    def validate_friend(self, friend):
        request = self.context.get("request")
        if request and friend.pk == request.user.pk:
            raise serializers.ValidationError("You cannot add yourself to your circle.")
        return friend
