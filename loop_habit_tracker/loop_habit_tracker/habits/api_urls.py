from rest_framework.routers import DefaultRouter
from django.urls import path

from .api_views import (
    CheckInViewSet,
    CircleMembershipViewSet,
    DashboardAPIView,
    HabitViewSet,
    LeaderboardAPIView,
    ProgressAPIView,
)

router = DefaultRouter()
router.register("habits", HabitViewSet, basename="habit")
router.register("check-ins", CheckInViewSet, basename="check-in")
router.register("circle", CircleMembershipViewSet, basename="circle")

urlpatterns = router.urls + [
    path("dashboard/", DashboardAPIView.as_view(), name="dashboard"),
    path("progress/", ProgressAPIView.as_view(), name="progress"),
    path("leaderboard/", LeaderboardAPIView.as_view(), name="leaderboard"),
]
