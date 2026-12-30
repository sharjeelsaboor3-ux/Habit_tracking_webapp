from datetime import timedelta
from datetime import time

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from unittest.mock import patch
from rest_framework.test import APIClient

from .models import CheckIn, CircleMembership, Habit
from .services import compute_habit_streak, pause_habit, resume_habit

User = get_user_model()


class HabitAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username="owner", email="owner@example.com", password="test-password-123"
        )
        self.other_user = User.objects.create_user(
            username="other", email="other@example.com", password="test-password-123"
        )
        self.habit = Habit.objects.create(user=self.user, name="Read", goal_amount=10)
        self.other_habit = Habit.objects.create(user=self.other_user, name="Walk")

    def test_api_requires_authentication(self):
        response = self.client.get(reverse("api:habit-list"))
        self.assertIn(response.status_code, (401, 403))

    def test_habit_list_and_create_are_scoped_to_authenticated_user(self):
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("api:habit-list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data], [self.habit.pk])

        response = self.client.post(
            reverse("api:habit-list"),
            {"name": "Stretch", "goal_amount": 5, "user": self.other_user.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        created = Habit.objects.get(pk=response.data["id"])
        self.assertEqual(created.user, self.user)

    def test_user_cannot_read_or_update_another_users_habit(self):
        self.client.force_authenticate(self.user)
        url = reverse("api:habit-detail", args=[self.other_habit.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.patch(url, {"name": "Stolen"}, format="json").status_code, 404)
        self.other_habit.refresh_from_db()
        self.assertEqual(self.other_habit.name, "Walk")

    def test_habit_validation_rejects_zero_goal(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            reverse("api:habit-list"), {"name": "Read", "goal_amount": 0}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("goal_amount", response.data)

    def test_checkin_post_is_idempotent_and_delete_clears_it(self):
        self.client.force_authenticate(self.user)
        url = reverse("api:habit-check-in", args=[self.habit.pk])
        first = self.client.post(url, {}, format="json")
        second = self.client.post(url, {}, format="json")
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(CheckIn.objects.filter(habit=self.habit, date=timezone.localdate()).count(), 1)
        self.assertTrue(second.data["completed"])

        deleted = self.client.delete(url)
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(deleted.data["completed"])
        self.assertFalse(CheckIn.objects.filter(habit=self.habit, date=timezone.localdate()).exists())

    def test_checkins_only_include_owned_habits(self):
        today = timezone.localdate()
        CheckIn.objects.create(habit=self.habit, date=today)
        CheckIn.objects.create(habit=self.other_habit, date=today)
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("api:check-in-list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["habit"], self.habit.pk)

    def test_circle_membership_is_owned_and_rejects_self_or_duplicate(self):
        self.client.force_authenticate(self.user)
        url = reverse("api:circle-list")
        self.assertEqual(self.client.post(url, {"friend": self.user.pk}, format="json").status_code, 400)
        created = self.client.post(url, {"friend": self.other_user.pk}, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.post(url, {"friend": self.other_user.pk}, format="json").status_code, 400)
        self.assertTrue(CircleMembership.objects.filter(user=self.user, friend=self.other_user).exists())

    def test_dashboard_progress_and_leaderboard_are_available(self):
        self.client.force_authenticate(self.user)
        CheckIn.objects.create(habit=self.habit, date=timezone.localdate() - timedelta(days=1))
        for name in ("dashboard", "progress", "leaderboard"):
            with self.subTest(endpoint=name):
                response = self.client.get(reverse(f"api:{name}"))
                self.assertEqual(response.status_code, 200)
                self.assertIsInstance(response.data, dict)

    def test_leaderboard_only_contains_user_and_circle(self):
        CircleMembership.objects.create(user=self.user, friend=self.other_user)
        outsider = User.objects.create_user(username="outsider", password="test-password-123")
        Habit.objects.create(user=outsider, name="Private habit")
        self.client.force_authenticate(self.user)
        response = self.client.get(reverse("api:leaderboard"))
        names = {entry["name"] for entry in response.data["entries"]}
        self.assertEqual(names, {"owner", "other"})

    def test_anonymous_leaderboard_page_redirects_to_login(self):
        response = self.client.get(reverse("leaderboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_habit_edit_page_preserves_existing_reminder_time(self):
        self.habit.reminder_enabled = True
        self.habit.reminder_time = time(8, 0)
        self.habit.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("habit_edit", args=[self.habit.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<option value="08:00" selected')

    def test_chat_checkin_requires_confirmation_and_is_user_scoped(self):
        self.client.force_login(self.user)
        url = reverse("chat_message")
        with patch("habits.chat_agent._groq_response", return_value={"intent": "checkin", "name": "Read"}):
            proposed = self.client.post(url, {"message": "I have done Read today"}, format="json")
        self.assertEqual(proposed.status_code, 200)
        self.assertTrue(proposed.json()["pending"])
        self.assertFalse(CheckIn.objects.filter(habit=self.habit, date=timezone.localdate()).exists())

        confirmed = self.client.post(url, {"message": "yes"}, format="json")
        self.assertEqual(confirmed.status_code, 200)
        self.assertFalse(confirmed.json()["pending"])
        self.assertTrue(CheckIn.objects.filter(habit=self.habit, date=timezone.localdate()).exists())

    def test_chat_cancel_does_not_mutate_habit(self):
        self.client.force_login(self.user)
        url = reverse("chat_message")
        with patch("habits.chat_agent._groq_response", return_value={"intent": "delete", "name": "Read"}):
            self.client.post(url, {"message": "remove Read"}, format="json")
        cancelled = self.client.post(url, {"message": "no"}, format="json")
        self.assertEqual(cancelled.status_code, 200)
        self.assertTrue(Habit.objects.filter(pk=self.habit.pk, user=self.user).exists())

    def test_chat_create_asks_for_missing_details_without_creating(self):
        self.client.force_login(self.user)
        with patch("habits.chat_agent._groq_response", return_value={"intent": "create", "name": "Read books"}):
            response = self.client.post(
                reverse("chat_message"), {"message": "Create a reading habit six days a week"}, format="json"
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("goal amount", response.json()["reply"])
        self.assertIn("leave out", response.json()["reply"])
        self.assertFalse(Habit.objects.filter(user=self.user, name="Read books").exists())

    def test_paused_days_do_not_break_per_habit_streak(self):
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        before_yesterday = today - timedelta(days=2)
        CheckIn.objects.create(habit=self.habit, date=before_yesterday)
        CheckIn.objects.create(habit=self.habit, date=yesterday)
        pause_habit(self.habit, today)
        current, longest = compute_habit_streak(self.habit, today)
        self.assertEqual((current, longest), (2, 2))
        resume_habit(self.habit, today)
        self.habit.refresh_from_db()
        self.assertTrue(self.habit.is_active)
