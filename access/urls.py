from django.urls import path

from . import views

urlpatterns = [
    path("terminal/events", views.TerminalEventsView.as_view(), name="terminal-events"),
    path("attendance/daily", views.DailyAttendanceView.as_view(), name="attendance-daily"),
    path("attendance/monthly", views.MonthlyAttendanceView.as_view(), name="attendance-monthly"),
    path("events/<int:event_id>/cancel", views.CancelEventView.as_view(), name="event-cancel"),
]