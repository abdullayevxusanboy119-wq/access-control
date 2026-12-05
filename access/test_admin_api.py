import uuid

from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext

from .models import AccessGrant, Department, Employee, PassEvent, Terminal
from .test_attendance_api import ReportBase
from .tz_helpers import T


class AdminApiBase(ReportBase):
    def post_json(self, url, body):
        return self.client.post(url, body, content_type="application/json")

    def patch_json(self, url, body):
        return self.client.patch(url, body, content_type="application/json")


class AuthRequiredTests(AdminApiBase):
    def test_all_admin_endpoints_need_a_token(self):
        anonymous = Client()
        for url in [
            "/api/departments", "/api/employees", "/api/terminals",
            "/api/access-grants", "/api/events",
        ]:
            with self.subTest(url=url):
                self.assertEqual(anonymous.get(url).status_code, 401)


class DepartmentTests(AdminApiBase):
    def test_create_and_list(self):
        r = self.post_json("/api/departments", {"name": "Ombor", "work_start": "08:30:00"})
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.get("/api/departments")
        self.assertEqual(r.status_code, 200)
        names = {d["name"] for d in r.json()["results"]}
        self.assertEqual(names, {"IT", "HR", "Ombor"})

    def test_delete_with_employees_is_409_without_is_204(self):
        r = self.client.delete(f"/api/departments/{self.dep.id}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json(), {"error": "has_related_records"})
        self.assertTrue(Department.objects.filter(pk=self.dep.id).exists())

        r = self.client.delete(f"/api/departments/{self.dep2.id}")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Department.objects.filter(pk=self.dep2.id).exists())


class EmployeeTests(AdminApiBase):
    def test_create_and_duplicate_number(self):
        body = {"employee_no": "5001", "full_name": "Ali Karimov", "department": self.dep.id}
        r = self.post_json("/api/employees", body)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()["is_active"])
        r = self.post_json("/api/employees", body)
        self.assertEqual(r.status_code, 400)

    def test_deactivate_with_patch(self):
        r = self.patch_json(f"/api/employees/{self.emp.id}", {"is_active": False})
        self.assertEqual(r.status_code, 200)
        self.emp.refresh_from_db()
        self.assertFalse(self.emp.is_active)

    def test_filters(self):
        inactive = self.make_employee("2002", self.dep2, active=False)

        def numbers(**params):
            r = self.client.get("/api/employees", params)
            self.assertEqual(r.status_code, 200, r.content)
            return [e["employee_no"] for e in r.json()["results"]]

        self.assertEqual(numbers(employee_no="2002"), ["2002"])
        self.assertEqual(numbers(is_active="false"), ["2002"])
        self.assertEqual(numbers(is_active="true"), ["1001"])
        self.assertEqual(numbers(department=self.dep2.id), ["2002"])
        self.assertEqual(numbers(), ["1001", "2002"])
        self.assertEqual(
            self.client.get("/api/employees", {"is_active": "maybe"}).status_code, 400
        )
        self.assertEqual(
            self.client.get("/api/employees", {"department": "x"}).status_code, 400
        )
        self.assertTrue(inactive.pk)

    def test_delete_with_events_is_409_without_is_204(self):
        self.add(self.emp, "12-04 09:00", "in")
        r = self.client.delete(f"/api/employees/{self.emp.id}")
        self.assertEqual(r.status_code, 409)

        free = self.make_employee("3003", self.dep)
        r = self.client.delete(f"/api/employees/{free.id}")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Employee.objects.filter(pk=free.id).exists())


class TerminalTests(AdminApiBase):
    def test_secret_is_shown_only_once_on_create(self):
        r = self.post_json("/api/terminals", {"serial": "T2", "name": "Side", "direction": "in"})
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(len(body["secret"]), 64)
        self.assertEqual(Terminal.objects.get(pk=body["id"]).secret, body["secret"])

        detail = self.client.get(f"/api/terminals/{body['id']}").json()
        self.assertNotIn("secret", detail)
        for item in self.client.get("/api/terminals").json()["results"]:
            self.assertNotIn("secret", item)

    def test_secret_cannot_be_changed_with_patch(self):
        r = self.patch_json(f"/api/terminals/{self.term.id}", {"secret": "hacked", "name": "Yangi"})
        self.assertEqual(r.status_code, 200)
        self.term.refresh_from_db()
        self.assertEqual(self.term.secret, "s")
        self.assertEqual(self.term.name, "Yangi")

    def test_rotate_secret(self):
        url = f"/api/terminals/{self.term.id}/rotate-secret"
        r = self.client.post(url)
        self.assertEqual(r.status_code, 200, r.content)
        first = r.json()["secret"]
        self.assertEqual(len(first), 64)
        self.assertNotEqual(first, "s")
        self.term.refresh_from_db()
        self.assertEqual(self.term.secret, first)

        second = self.client.post(url).json()["secret"]
        self.assertNotEqual(second, first)

    def test_invalid_direction_is_400(self):
        r = self.post_json("/api/terminals", {"serial": "T3", "name": "X", "direction": "sideways"})
        self.assertEqual(r.status_code, 400)

    def test_delete_with_events_is_409(self):
        self.add(self.emp, "12-04 09:00", "in")
        r = self.client.delete(f"/api/terminals/{self.term.id}")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(Terminal.objects.filter(pk=self.term.id).exists())


class AccessGrantTests(AdminApiBase):
    def grant_body(self, **extra):
        body = {
            "employee": self.emp.id,
            "terminal": self.term.id,
            "weekdays": [1, 2, 3],
            "time_from": "08:00:00",
            "time_to": "18:00:00",
        }
        body.update(extra)
        return body

    def test_create_valid_and_without_limits(self):
        r = self.post_json("/api/access-grants", self.grant_body())
        self.assertEqual(r.status_code, 201, r.content)
        r = self.post_json(
            "/api/access-grants",
            {"employee": self.emp.id, "terminal": self.term.id, "weekdays": None},
        )
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(AccessGrant.objects.count(), 2)

    def test_invalid_weekdays_is_400(self):
        for bad in [[0, 1], [8], "abc", [1.5], [True]]:
            with self.subTest(weekdays=bad):
                r = self.post_json("/api/access-grants", self.grant_body(weekdays=bad))
                self.assertEqual(r.status_code, 400)

    def test_filter_by_employee(self):
        other = self.make_employee("2002", self.dep)
        AccessGrant.objects.create(employee=self.emp, terminal=self.term)
        AccessGrant.objects.create(employee=other, terminal=self.term)
        r = self.client.get("/api/access-grants", {"employee": other.id})
        self.assertEqual(r.status_code, 200)
        self.assertEqual([g["employee"] for g in r.json()["results"]], [other.id])


class EventListTests(AdminApiBase):
    def setUp(self):
        super().setUp()
        self.other = self.make_employee("2002", self.dep2)
        self.term2 = Terminal.objects.create(
            serial="T2", name="Side", direction="both", secret="s2"
        )
        self.e1 = self.add(self.emp, "12-04 09:00", "in")
        self.e2 = self.add(self.emp, "12-04 18:00", "out")
        self.e3 = self.add(self.emp, "12-05 09:00", "in", result="denied")
        self.e4 = self.add(self.emp, "12-05 18:00", "out", cancelled_at=T("12-05 18:05"))
        self.e5 = self.add(self.other, "12-06 09:00", "in")
        self.e6 = PassEvent.objects.create(
            terminal=self.term2, employee=self.emp, employee_no="1001",
            event_id=uuid.uuid4(), occurred_at=T("12-06 10:00"),
            direction="in", result="allowed",
        )

    def ids(self, **params):
        r = self.client.get("/api/events", params)
        self.assertEqual(r.status_code, 200, r.content)
        return [e["id"] for e in r.json()["results"]]

    def test_cursor_pagination_walks_all_pages_newest_first(self):
        r = self.client.get("/api/events", {"limit": 2})
        collected, pages = [], 0
        for _ in range(20):  # cheksiz aylanishdan himoya
            self.assertEqual(r.status_code, 200, r.content)
            body = r.json()
            collected += [e["id"] for e in body["results"]]
            pages += 1
            if not body["next"]:
                break
            r = self.client.get(body["next"])
        expected = [e.id for e in (self.e6, self.e5, self.e4, self.e3, self.e2, self.e1)]
        self.assertEqual(collected, expected)
        self.assertEqual(pages, 3)

    def test_event_fields(self):
        [first] = self.client.get("/api/events", {"limit": 1}).json()["results"]
        self.assertEqual(first["id"], self.e6.id)
        self.assertEqual(first["terminal"], "T2")
        self.assertEqual(first["employee_no"], "1001")
        self.assertEqual(first["occurred_at"], "2026-12-06T10:00:00+05:00")
        self.assertIsNone(first["cancelled_at"])

    def test_filters(self):
        self.assertEqual(self.ids(result="denied"), [self.e3.id])
        self.assertEqual(self.ids(deny_reason="outside_schedule"), [self.e3.id])
        self.assertEqual(self.ids(employee_no="2002"), [self.e5.id])
        self.assertEqual(self.ids(employee=self.other.id), [self.e5.id])
        self.assertEqual(self.ids(terminal=self.term2.id), [self.e6.id])
        self.assertEqual(self.ids(direction="out"), [self.e4.id, self.e2.id])
        self.assertEqual(self.ids(cancelled="true"), [self.e4.id])
        self.assertEqual(
            self.ids(cancelled="false"),
            [self.e6.id, self.e5.id, self.e3.id, self.e2.id, self.e1.id],
        )

    def test_date_filters(self):
        self.assertEqual(
            self.ids(occurred_from="2026-12-05"),
            [self.e6.id, self.e5.id, self.e4.id, self.e3.id],
        )
        self.assertEqual(self.ids(occurred_to="2026-12-05"), [self.e2.id, self.e1.id])
        self.assertEqual(
            self.ids(occurred_from="2026-12-05", occurred_to="2026-12-06"),
            [self.e4.id, self.e3.id],
        )
        self.assertEqual(
            self.ids(occurred_from="2026-12-05T18:00:00+05:00", occurred_to="2026-12-05T18:01:00+05:00"),
            [self.e4.id],
        )

    def test_invalid_filters_are_400(self):
        for params in [
            {"result": "bad"}, {"direction": "up"}, {"employee": "x"},
            {"terminal": "x"}, {"cancelled": "maybe"},
            {"occurred_from": "bad"}, {"occurred_to": "2026-13-45"},
        ]:
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/events", params).status_code, 400)

    def test_query_count_does_not_grow_with_page_size(self):
        with CaptureQueriesContext(connection) as small:
            self.assertEqual(len(self.ids(limit=2)), 2)
        for i in range(10):
            self.add(self.emp, f"12-07 {9 + i:02d}:00", "in")
        with CaptureQueriesContext(connection) as large:
            self.assertEqual(len(self.ids(limit=50)), 16)
        self.assertEqual(len(small), len(large))