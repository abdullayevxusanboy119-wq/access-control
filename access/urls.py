from django.urls import path

from . import views

urlpatterns = [
    path("terminal/events", views.TerminalEventsView.as_view(), name="terminal-events"),
]