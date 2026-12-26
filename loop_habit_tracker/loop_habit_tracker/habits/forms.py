from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from .models import Habit

User = get_user_model()


class SignInForm(AuthenticationForm):
    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"placeholder": "maya.chen@example.com", "autocomplete": "email"}),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"placeholder": "••••••••", "autocomplete": "current-password"}),
    )


class RegisterForm(forms.Form):
    name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Maya Chen"}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"placeholder": "you@example.com"}),
    )
    password = forms.CharField(
        min_length=8,
        widget=forms.PasswordInput(attrs={"placeholder": "At least 8 characters"}),
    )
    agree_terms = forms.BooleanField(required=True)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class HabitForm(forms.ModelForm):
    REMINDER_TIME_CHOICES = [
        ("", "Select time"),
        ("07:15", "7:15 am"),
        ("08:00", "8:00 am"),
        ("12:00", "12:00 pm"),
        ("18:00", "6:00 pm"),
        ("20:30", "8:30 pm"),
        ("20:45", "8:45 pm"),
        ("21:00", "9:00 pm"),
    ]

    reminder_time = forms.ChoiceField(
        choices=REMINDER_TIME_CHOICES,
        required=False,
    )

    class Meta:
        model = Habit
        fields = [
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
            "reminder_enabled",
            "reminder_time",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "Evening stretch"}),
            "goal_amount": forms.NumberInput(attrs={"min": 1}),
            "timing_label": forms.TextInput(attrs={"placeholder": "Before 9:00 am / Evening"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.reminder_time:
            self.initial["reminder_time"] = self.instance.reminder_time.strftime("%H:%M")

    def clean_reminder_time(self):
        val = self.cleaned_data.get("reminder_time")
        if not val:
            return None
        hour, minute = map(int, val.split(":"))
        from datetime import time
        return time(hour=hour, minute=minute)
