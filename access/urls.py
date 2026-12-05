from django.urls import path
from rest_framework.routers import SimpleRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from . import admin_api, views

router = SimpleRouter(trailing_slash=False)
router.register("departments", admin_api.DepartmentViewSet, basename="department")
router.register("employees", admin_api.EmployeeViewSet, basename="employee")
router.register("terminals", admin_api.TerminalViewSet, basename="terminal")
router.register("access-grants", admin_api.AccessGrantViewSet, basename="access-grant")

urlpatterns = [
    path("auth/token", TokenObtainPairView.as_view(), name="token-obtain"),
    path("auth/token/refresh", TokenRefreshView.as_view(), name="token-refresh"),
    path("terminal/events", views.TerminalEventsView.as_view(), name="terminal-events"),
    path("terminal/batches/<uuid:batch_id>", views.TerminalBatchView.as_view(), name="terminal-batch"),
    path("attendance/daily", views.DailyAttendanceView.as_view(), name="attendance-daily"),
    path("attendance/monthly", views.MonthlyAttendanceView.as_view(), name="attendance-monthly"),
    path("events", admin_api.EventListView.as_view(), name="event-list"),
    path("events/<int:event_id>/cancel", views.CancelEventView.as_view(), name="event-cancel"),
] + router.urls