from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone
from habits.models import CheckIn, CircleMembership, Habit

User = get_user_model()


class Command(BaseCommand):
    help = "Seed demo Loop users, habits, circle memberships, and check-ins"

    def handle(self, *args, **options):
        today = timezone.localdate()

        maya, created = User.objects.get_or_create(
            username="maya_chen",
            defaults={"email": "maya.chen@example.com", "first_name": "Maya Chen"},
        )
        if created:
            maya.set_password("LoopDemo123!")
            maya.save()

        ava, _ = User.objects.get_or_create(
            username="ava_patel",
            defaults={"email": "ava.patel@example.com", "first_name": "Ava Patel"},
        )
        noah, _ = User.objects.get_or_create(
            username="noah_kim",
            defaults={"email": "noah.kim@example.com", "first_name": "Noah Kim"},
        )

        CircleMembership.objects.get_or_create(user=maya, friend=ava)
        CircleMembership.objects.get_or_create(user=maya, friend=noah)

        walk, _ = Habit.objects.get_or_create(
            user=maya,
            name="Morning walk",
            defaults={"goal_amount": 20, "unit": "minutes", "timing_label": "7:15 am", "is_active": True},
        )
        read, _ = Habit.objects.get_or_create(
            user=maya,
            name="Read a few pages",
            defaults={"goal_amount": 10, "unit": "pages", "timing_label": "Evening", "is_active": True},
        )
        water, _ = Habit.objects.get_or_create(
            user=maya,
            name="Drink water",
            defaults={"goal_amount": 8, "unit": "glasses", "timing_label": "6 of 8", "is_active": True},
        )
        Habit.objects.get_or_create(
            user=maya,
            name="Stretch",
            defaults={
                "goal_amount": 5,
                "unit": "minutes",
                "tue": False,
                "thu": False,
                "sat": False,
                "sun": False,
                "is_active": False,
            },
        )

        for offset in range(0, 8):
            d = today - timedelta(days=offset)
            CheckIn.objects.get_or_create(habit=walk, date=d, defaults={"amount_completed": 20})
            if offset % 2 == 0:
                CheckIn.objects.get_or_create(habit=read, date=d, defaults={"amount_completed": 10})
            if offset % 3 == 0:
                CheckIn.objects.get_or_create(habit=water, date=d, defaults={"amount_completed": 8})

        self.stdout.write(self.style.SUCCESS("Seeded Loop demo data (maya.chen@example.com / LoopDemo123!)."))
