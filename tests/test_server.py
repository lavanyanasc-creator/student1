import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from pathlib import Path

import server


class HomeworkApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_database = server.DATABASE
        server.DATABASE = Path(self.temp_dir.name) / "test.sqlite3"
        server.initialize_database()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.HomeworkHandler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = "http://127.0.0.1:%s" % self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()
        server.DATABASE = self.original_database
        self.temp_dir.cleanup()

    def client(self):
        return urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar())
        )

    def request(self, client, path, payload=None, method=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            headers={"Content-Type": "application/json"} if body is not None else {},
            method=method,
        )
        try:
            response = client.open(request)
        except urllib.error.HTTPError as error:
            response = error
        return response.code, json.loads(response.read().decode("utf-8"))

    def register(self, client, display_name, email, role, family_code=""):
        return self.request(
            client,
            "/api/register",
            {
                "display_name": display_name,
                "email": email,
                "password": "a-secure-test-password",
                "role": role,
                "family_code": family_code,
            },
        )

    def test_student_homework_is_shared_with_read_only_parent(self):
        parent = self.client()
        status, parent_result = self.register(parent, "Parent", "parent@example.test", "parent")
        self.assertEqual(status, 201)
        student = self.client()
        status, _ = self.register(
            student, "Student", "student@example.test", "student", parent_result["invite_code"]
        )
        self.assertEqual(status, 201)

        status, created = self.request(
            student,
            "/api/assignments",
            {"title": "Read chapter 2", "subject": "Reading", "due": "2026-12-24", "notes": ""},
        )
        self.assertEqual(status, 201)
        another_student = self.client()
        status, _ = self.register(
            another_student,
            "Sibling",
            "sibling@example.test",
            "student",
            parent_result["invite_code"],
        )
        self.assertEqual(status, 201)
        status, sibling_assignment = self.request(
            another_student,
            "/api/assignments",
            {"title": "Science project", "subject": "Science", "due": "2026-12-25", "notes": ""},
        )
        self.assertEqual(status, 201)

        status, result = self.request(student, "/api/assignments")
        self.assertEqual(status, 200)
        self.assertEqual([item["title"] for item in result["assignments"]], ["Read chapter 2"])
        status, _ = self.request(
            student,
            "/api/assignments/" + sibling_assignment["id"],
            {"completed": True},
            method="PATCH",
        )
        self.assertEqual(status, 404)

        status, result = self.request(parent, "/api/assignments")
        self.assertEqual(status, 200)
        self.assertEqual(
            [item["title"] for item in result["assignments"]],
            ["Read chapter 2", "Science project"],
        )
        self.assertEqual(result["assignments"][0]["student_name"], "Student")
        self.assertEqual(result["assignments"][1]["student_name"], "Sibling")

        status, _ = self.request(
            parent,
            "/api/assignments/" + created["id"],
            {"completed": True},
            method="PATCH",
        )
        self.assertEqual(status, 403)
        status, result = self.request(parent, "/api/assignments")
        self.assertFalse(result["assignments"][0]["completed"])

    def test_families_cannot_read_each_others_homework(self):
        first_family = self.client()
        status, _ = self.register(first_family, "First Parent", "first@example.test", "parent")
        self.assertEqual(status, 201)
        second_family = self.client()
        status, _ = self.register(second_family, "Second Parent", "second@example.test", "parent")
        self.assertEqual(status, 201)
        status, result = self.request(first_family, "/api/assignments")
        self.assertEqual(status, 200)
        self.assertEqual(result["assignments"], [])

    def test_students_must_join_a_family(self):
        client = self.client()
        status, result = self.register(client, "Student", "solo@example.test", "student")
        self.assertEqual(status, 400)
        self.assertIn("family invite code", result["error"].lower())

        status, result = self.register(
            client, "Student", "solo@example.test", "student", "555"
        )
        self.assertEqual(status, 400)
        self.assertIn("invite code", result["error"].lower())


if __name__ == "__main__":
    unittest.main()
