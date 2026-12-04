from django.urls import path
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import views

urlpatterns = [
    path("auth/token", TokenObtainPairView.as_view(), name="token-obtain"),
    path("auth/token/refresh", TokenRefreshView.as_view(), name="token-refresh"),
    path("terminal/events", views.TerminalEventsView.as_view(), name="terminal-events"),
    path("attendance/daily", views.DailyAttendanceView.as_view(), name="attendance-daily"),
    path("attendance/monthly", views.MonthlyAttendanceView.as_view(), name="attendance-monthly"),
    path("events/<int:event_id>/cancel", views.CancelEventView.as_view(), name="event-cancel"),
]