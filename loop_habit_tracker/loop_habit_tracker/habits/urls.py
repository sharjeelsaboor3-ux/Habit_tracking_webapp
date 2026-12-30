from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path("logout/", views.logout_view, name="logout"),
    path("habits/", views.habits_list_view, name="habits_list"),
    path("habits/add/", views.habit_create_view, name="habit_create"),
    path("habits/<int:habit_id>/edit/", views.habit_edit_view, name="habit_edit"),
    path("habits/<int:habit_id>/toggle/", views.habit_toggle_view, name="habit_toggle"),
    path("habits/<int:habit_id>/checkin/", views.checkin_toggle_view, name="checkin_toggle"),
    path("chat/", views.chat_view, name="chat"),
    path("chat/message/", views.chat_message_view, name="chat_message"),
    path("progress/", views.progress_view, name="progress"),
    path("leaderboard/", views.leaderboard_view, name="leaderboard"),
]
