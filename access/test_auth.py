from django.contrib.auth import get_user_model
from django.test import TestCase

from .test_attendance_api import bearer

TOKEN = "/api/auth/token"
REFRESH = "/api/auth/token/refresh"
PASSWORD = "parol-12345"


class TokenTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user("admin", password=PASSWORD, is_staff=True)

    def post(self, url, body):
        return self.client.post(url, body, content_type="application/json")

    def test_obtain_and_refresh(self):
        r = self.post(TOKEN, {"username": "admin", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)
        tokens = r.json()
        self.assertIn("access", tokens)
        self.assertIn("refresh", tokens)

        r = self.post(REFRESH, {"refresh": tokens["refresh"]})
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.json())

    def test_wrong_password_is_401(self):
        r = self.post(TOKEN, {"username": "admin", "password": "noto'g'ri"})
        self.assertEqual(r.status_code, 401)


class AdminOnlyTests(TestCase):
    """Hisobotlar va bekor qilish: tokensiz 401, oddiy foydalanuvchiga 403."""

    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user("admin", password=PASSWORD, is_staff=True)
        self.user = User.objects.create_user("user", password=PASSWORD)

    def call(self, name, **headers):
        if name == "daily":
            return self.client.get(
                "/api/attendance/daily", {"date": "2026-12-04"}, **headers
            )
        if name == "monthly":
            return self.client.get(
                "/api/attendance/monthly", {"month": "2026-12"}, **headers
            )
        return self.client.post(
            "/api/events/1/cancel",
            {"reason": "sabab"},
            content_type="application/json",
            **headers,
        )

    def test_no_token_is_401(self):
        for name in ["daily", "monthly", "cancel"]:
            with self.subTest(endpoint=name):
                self.assertEqual(self.call(name).status_code, 401)

    def test_non_staff_is_403(self):
        header = {"HTTP_AUTHORIZATION": bearer(self.user)}
        for name in ["daily", "monthly", "cancel"]:
            with self.subTest(endpoint=name):
                self.assertEqual(self.call(name, **header).status_code, 403)

    def test_admin_is_allowed(self):
        header = {"HTTP_AUTHORIZATION": bearer(self.admin)}
        # Bazada hodisa yo'q, shuning uchun bekor qilishda 404 kutiladi:
        # ruxsat bor, lekin hodisa topilmadi.
        expected = {"daily": 200, "monthly": 200, "cancel": 404}
        for name, status in expected.items():
            with self.subTest(endpoint=name):
                self.assertEqual(self.call(name, **header).status_code, status)

    def test_garbage_token_is_401(self):
        header = {"HTTP_AUTHORIZATION": "Bearer bu-token-emas"}
        self.assertEqual(self.call("daily", **header).status_code, 401)