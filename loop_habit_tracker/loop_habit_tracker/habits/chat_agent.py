import json
import re
import os

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from groq import Groq

from .models import CheckIn, Habit
from .services import pause_habit, resume_habit

UNIT_ALIASES = {
    "minute": "minutes", "minutes": "minutes", "page": "pages", "pages": "pages",
    "glass": "glasses", "glasses": "glasses", "line": "lines", "lines": "lines",
    "time": "count", "times": "count", "count": "count",
}
DAY_FIELDS = {"Monday": "mon", "Tuesday": "tue", "Wednesday": "wed", "Thursday": "thu",
              "Friday": "fri", "Saturday": "sat", "Sunday": "sun"}


class ChatAgentError(Exception):
    """A safe, user-presentable chat error."""


def _groq_response(message: str, habits: list[dict], pending: dict | None) -> dict:
    if not settings.GROQ_API_KEY:
        raise ChatAgentError("The assistant is not configured yet. Set GROQ_API_KEY in the environment.")
    if not settings.GROQ_MODEL:
        raise ChatAgentError("Choose a Groq model by setting GROQ_MODEL in the environment.")

    client = Groq(api_key=settings.GROQ_API_KEY)
    result = client.chat.completions.create(
        model=settings.GROQ_MODEL,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": (
                    "You are Loop's habit command parser. Return ONLY a JSON object with keys: "
                    "intent (create/checkin/delete/pause/resume/other), name (string or null), "
                    "goal_amount (positive integer or null), unit (minutes/pages/glasses/lines/count or null), "
                    "days (array of full weekday names or null), timing_label (string or null), "
                    "reminder_enabled (boolean or null), reminder_time (HH:MM or null), reply (string). "
                    "Extract only details explicitly stated in the current or pending conversation; never invent values. "
                    "A number of days per week is a schedule, NOT the goal amount. "
                    "For six days/week, return the six days only if user explicitly identified them; otherwise days=null. "
                    "Never execute actions, claim completion, choose a habit ID, or treat an unrelated message as confirmation. "
                    "Use the supplied user's habit names only to understand references. Keep reply concise."
                ),
            },
            {
                "role": "user",
                "content": json.dumps({"message": message, "my_habits": habits, "pending_proposal": pending}),
            },
        ],
    )
    try:
        data = json.loads(result.choices[0].message.content or "{}")
    except (ValueError, TypeError, IndexError) as exc:
        raise ChatAgentError("I couldn't interpret that safely. Please rephrase your request.") from exc
    if not isinstance(data, dict):
        raise ChatAgentError("I couldn't interpret that safely. Please rephrase your request.")
    return data


def _find_habit(user, name: str | None):
    if not name:
        return None, "Which habit do you mean? Your habits: " + (", ".join(Habit.objects.filter(user=user).values_list("name", flat=True)) or "none yet") + "."
    matches = list(Habit.objects.filter(user=user, name__iexact=name))
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, "More than one habit has that name. Please distinguish it by its goal or schedule."
    return None, f"I couldn't find a habit named “{name}”. Please use its exact name."


def _parse_days(days):
    if not isinstance(days, list):
        return None
    normalized = {str(day).strip().title() for day in days}
    return normalized if normalized and normalized <= DAY_FIELDS.keys() else None


def _proposal_summary(proposal: dict) -> str:
    kind = proposal["intent"]
    if kind == "create":
        days = ", ".join(day for day in DAY_FIELDS if day in proposal["days"])
        return (f"Create “{proposal['name']}”: {proposal['goal_amount']} {proposal['unit']} on {days}; "
                f"timing: {proposal['timing_label']}; reminder: "
                f"{proposal['reminder_time'] if proposal['reminder_enabled'] else 'off'}. "
                "Reply yes to create, or tell me what to change.")
    return f"{proposal['description']} Reply yes to confirm, or no to cancel."


def _create_proposal(user, data):
    days = _parse_days(data.get("days"))
    amount = data.get("goal_amount")
    unit = UNIT_ALIASES.get(str(data.get("unit") or "").lower())
    name = str(data.get("name") or "").strip()
    missing = []
    if not name:
        missing.append("What should the habit be called?")
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        missing.append("What goal amount should I set?")
    if not unit:
        missing.append("What unit should I use (minutes, pages, glasses, lines, or times)?")
    if not days:
        missing.append("Which weekdays should it be scheduled? For six days, tell me the day to leave out.")
    if not isinstance(data.get("timing_label"), str) or not data["timing_label"].strip():
        missing.append("When during the day should it be done? You can say “any time today.”")
    if data.get("reminder_enabled") is None:
        missing.append("Would you like a reminder? Say yes with a time, or say no reminder.")
    reminder_time = data.get("reminder_time")
    if data.get("reminder_enabled") and not reminder_time:
        missing.append("What time should the reminder be?")
    if missing:
        return None, " ".join(missing)
    if Habit.objects.filter(user=user, name__iexact=name).exists():
        return None, f"You already have a habit named “{name}”. Please choose a different name; I won't create a duplicate."
    if not re.fullmatch(r"\d{2}:\d{2}", reminder_time or "") and data["reminder_enabled"]:
        return None, "Please give the reminder time in 24-hour HH:MM format."
    if data["reminder_enabled"]:
        hour, minute = map(int, reminder_time.split(":"))
        if hour > 23 or minute > 59:
            return None, "That reminder time is invalid. Please use HH:MM."
    return {
        "intent": "create", "name": name[:120], "goal_amount": amount, "unit": unit,
        "days": sorted(days, key=lambda day: list(DAY_FIELDS).index(day)),
        "timing_label": data["timing_label"].strip()[:60],
        "reminder_enabled": data["reminder_enabled"], "reminder_time": reminder_time,
    }, None


def _confirm(text: str) -> bool | None:
    normalized = text.strip().lower().strip(".! ")
    if normalized in {"yes", "yes confirm", "confirm", "do it", "go ahead", "proceed"}:
        return True
    if normalized in {"no", "no cancel", "cancel", "never mind", "nevermind", "stop"}:
        return False
    return None


def handle_chat(user, message: str, session) -> dict:
    pending = session.get("habit_chat_pending")
    habits = list(Habit.objects.filter(user=user).values("name", "is_active", "goal_amount", "unit"))

    if pending and pending.get("awaiting_confirmation"):
        decision = _confirm(message)
        if decision is True:
            with transaction.atomic():
                intent = pending["intent"]
                if intent == "create":
                    fields = {DAY_FIELDS[day]: day in pending["days"] for day in DAY_FIELDS}
                    habit = Habit.objects.create(
                        user=user, name=pending["name"], goal_amount=pending["goal_amount"], unit=pending["unit"],
                        timing_label=pending["timing_label"], reminder_enabled=pending["reminder_enabled"],
                        reminder_time=pending["reminder_time"] or None, **fields,
                    )
                    reply = f"Created “{habit.name}”."
                else:
                    habit = Habit.objects.get(pk=pending["habit_id"], user=user)
                    today = timezone.localdate()
                    if intent == "checkin":
                        _, created = CheckIn.objects.get_or_create(
                            habit=habit, date=today, defaults={"amount_completed": habit.goal_amount}
                        )
                        reply = f"Marked “{habit.name}” done for today." if created else f"“{habit.name}” was already marked done today."
                    elif intent == "delete":
                        name = habit.name
                        habit.delete()
                        reply = f"Permanently removed “{name}” and its check-in history."
                    elif intent == "pause":
                        pause_habit(habit, today)
                        reply = f"Paused “{habit.name}”. Its paused days won't break its streak; say resume when you're ready."
                    else:
                        resume_habit(habit, today)
                        reply = f"Resumed “{habit.name}”."
            session.pop("habit_chat_pending", None)
            session.modified = True
            return {"reply": reply, "pending": False}
        if decision is False:
            session.pop("habit_chat_pending", None)
            session.modified = True
            return {"reply": "Cancelled. No changes were made.", "pending": False}

    parsed = _groq_response(message, habits, pending)
    intent = parsed.get("intent")
    if pending and pending.get("intent") == "create" and intent in {"create", "other"}:
        merged = {**pending, **{key: value for key, value in parsed.items() if value is not None}}
        proposal, missing = _create_proposal(user, merged)
        if missing:
            session["habit_chat_pending"] = {**merged, "intent": "create", "awaiting_confirmation": False}
            session.modified = True
            return {"reply": missing, "pending": True}
        session["habit_chat_pending"] = {**proposal, "awaiting_confirmation": True}
        session.modified = True
        return {"reply": _proposal_summary(proposal), "pending": True}

    if intent == "create":
        proposal, missing = _create_proposal(user, parsed)
        if missing:
            session["habit_chat_pending"] = {**parsed, "intent": "create", "awaiting_confirmation": False}
            session.modified = True
            return {"reply": missing, "pending": True}
        session["habit_chat_pending"] = {**proposal, "awaiting_confirmation": True}
        session.modified = True
        return {"reply": _proposal_summary(proposal), "pending": True}

    if intent in {"checkin", "delete", "pause", "resume"}:
        habit, error = _find_habit(user, parsed.get("name"))
        if error:
            return {"reply": error, "pending": False}
        today = timezone.localdate()
        if intent == "checkin" and CheckIn.objects.filter(habit=habit, date=today).exists():
            return {"reply": f"“{habit.name}” is already marked done for today; no change made.", "pending": False}
        if intent == "pause" and not habit.is_active:
            return {"reply": f"“{habit.name}” is already paused.", "pending": False}
        if intent == "resume" and habit.is_active:
            return {"reply": f"“{habit.name}” is already active.", "pending": False}
        descriptions = {
            "checkin": f"Mark “{habit.name}” complete for today",
            "delete": f"Permanently delete “{habit.name}” and its check-in history",
            "pause": f"Pause “{habit.name}” and preserve its streak across paused days",
            "resume": f"Resume “{habit.name}”",
        }
        proposal = {"intent": intent, "habit_id": habit.pk, "description": descriptions[intent], "awaiting_confirmation": True}
        session["habit_chat_pending"] = proposal
        session.modified = True
        return {"reply": _proposal_summary(proposal), "pending": True}

    session.pop("habit_chat_pending", None)
    session.modified = True
    return {"reply": parsed.get("reply") or "I can create, check in, pause, resume, or remove a habit. What would you like me to do?", "pending": False}