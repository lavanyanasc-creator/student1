import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent
DATABASE = Path(os.environ.get("HOMEWORK_DB", str(ROOT / "homework.sqlite3"))).resolve()
HOST = os.environ.get("HOMEWORK_HOST", "127.0.0.1")
PORT = int(os.environ.get("HOMEWORK_PORT", "8000"))
COOKIE_SECURE = os.environ.get("HOMEWORK_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
SESSION_DAYS = 30
PASSWORD_ITERATIONS = 310_000
SUBJECTS = {"Math", "Science", "Reading", "Writing", "History", "Art", "Other"}
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
INVITE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
STATIC_FILES = {
    "/": ROOT / "index.html",
    "/index.html": ROOT / "index.html",
    "/styles.css": ROOT / "styles.css",
    "/app.js": ROOT / "app.js",
}


class RequestError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def connect_db():
    connection = sqlite3.connect(DATABASE, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def db_connection():
    connection = connect_db()
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with db_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS families (
                id TEXT PRIMARY KEY,
                invite_code_hash TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                family_id TEXT NOT NULL REFERENCES families(id) ON DELETE CASCADE,
                display_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                role TEXT NOT NULL CHECK (role IN ('parent', 'student')),
                password_salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS assignments (
                id TEXT PRIMARY KEY,
                family_id TEXT NOT NULL REFERENCES families(id) ON DELETE CASCADE,
                student_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                subject TEXT NOT NULL,
                due TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS assignments_family_due
                ON assignments(family_id, due);
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires_at);
            """
        )


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )


def hash_invite(code):
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def new_invite_code():
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(10))


def new_session(connection, user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    expires_at = int((datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).timestamp())
    connection.execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
        (token_hash, user_id, expires_at),
    )
    return token, expires_at


class HomeworkHandler(BaseHTTPRequestHandler):
    server_version = "HomeworkHub"
    sys_version = ""

    def log_message(self, format_string, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), format_string % args))

    def send_json(self, status, payload, cookie=None, clear_cookie=False):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie:
            secure = "; Secure" if COOKIE_SECURE else ""
            self.send_header(
                "Set-Cookie",
                "homework_session=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%s%s"
                % (cookie[0], cookie[1], secure),
            )
        elif clear_cookie:
            secure = "; Secure" if COOKIE_SECURE else ""
            self.send_header(
                "Set-Cookie",
                "homework_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0%s"
                % secure,
            )
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        self.send_json(status, {"error": message})

    def read_json(self):
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise RequestError(415, "Send request data as JSON.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise RequestError(400, "Invalid request length.")
        if length < 1 or length > 65536:
            raise RequestError(400, "Request body must be between 1 byte and 64 KB.")
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise RequestError(400, "Request body must contain valid JSON.")
        if not isinstance(payload, dict):
            raise RequestError(400, "Request body must be a JSON object.")
        return payload

    def session_token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        morsel = cookie.get("homework_session")
        if not morsel or not re.fullmatch(r"[A-Za-z0-9_-]{20,128}", morsel.value):
            return None
        return morsel.value

    def current_user(self, required=True):
        token = self.session_token()
        if not token:
            if required:
                raise RequestError(401, "Please sign in.")
            return None
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        now = int(datetime.now(timezone.utc).timestamp())
        with db_connection() as connection:
            row = connection.execute(
                """
                SELECT users.id, users.family_id, users.display_name, users.email, users.role,
                       sessions.expires_at
                FROM sessions JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_hash = ?
                """,
                (token_hash,),
            ).fetchone()
            if row is not None and row["expires_at"] <= now:
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                row = None
        if row is None:
            if required:
                raise RequestError(401, "Your session has expired. Please sign in again.")
            return None
        return {key: row[key] for key in ("id", "family_id", "display_name", "email", "role")}

    def require_student(self, user):
        if user["role"] != "student":
            raise RequestError(403, "Only student accounts can change homework.")

    def require_parent(self, user):
        if user["role"] != "parent":
            raise RequestError(403, "Only parent accounts can manage family invites.")

    def api_request(self, operation):
        try:
            operation()
        except RequestError as error:
            self.send_error_json(error.status, error.message)
        except sqlite3.IntegrityError:
            self.send_error_json(409, "That email address is already registered.")
        except (OSError, sqlite3.Error):
            self.log_error("Database or request operation failed: %s", self.path)
            self.send_error_json(500, "The server could not complete that request.")
        except Exception as error:
            self.log_error("Unexpected %s while handling %s", type(error).__name__, self.path)
            self.send_error_json(500, "The server could not complete that request.")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in STATIC_FILES:
            self.serve_static(STATIC_FILES[path])
        elif path == "/api/me":
            self.api_request(self.get_me)
        elif path == "/api/assignments":
            self.api_request(self.get_assignments)
        else:
            self.send_error_json(404, "Not found.")

    def do_POST(self):
        path = urlsplit(self.path).path
        routes = {
            "/api/register": self.register,
            "/api/login": self.login,
            "/api/logout": self.logout,
            "/api/assignments": self.create_assignment,
            "/api/family/invite-code": self.rotate_invite_code,
        }
        operation = routes.get(path)
        if operation is None:
            self.send_error_json(404, "Not found.")
        else:
            self.api_request(operation)

    def do_PATCH(self):
        self.api_request(self.update_assignment)

    def do_DELETE(self):
        self.api_request(self.delete_assignment)

    def serve_static(self, file_path):
        try:
            body = file_path.read_bytes()
        except OSError:
            self.send_error_json(404, "Not found.")
            return
        content_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type + ("; charset=utf-8" if content_type.startswith("text/") or content_type == "application/javascript" else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def get_me(self):
        user = self.current_user(required=False)
        self.send_json(200, {"user": user})

    def register(self):
        payload = self.read_json()
        display_name = payload.get("display_name")
        email = payload.get("email")
        password = payload.get("password")
        role = payload.get("role")
        family_code = payload.get("family_code", "")
        if not all(isinstance(value, str) for value in (display_name, email, password, role, family_code)):
            raise RequestError(400, "Complete all required account fields.")
        display_name = display_name.strip()
        email = email.strip().lower()
        family_code = "".join(family_code.upper().split())
        if not display_name or len(display_name) > 60:
            raise RequestError(400, "Name must be between 1 and 60 characters.")
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            raise RequestError(400, "Enter a valid email address.")
        if len(password) < 10 or len(password) > 256:
            raise RequestError(400, "Password must be between 10 and 256 characters.")
        if role not in {"parent", "student"}:
            raise RequestError(400, "Choose a parent or student account.")
        if len(family_code) > 32:
            raise RequestError(400, "That family invite code is not valid.")
        if family_code and (
            len(family_code) != 10 or any(character not in INVITE_ALPHABET for character in family_code)
        ):
            raise RequestError(400, "That family invite code is not valid.")
        if role == "student" and not family_code:
            raise RequestError(400, "Students need a family invite code to join.")

        generated_code = None
        user_id = secrets.token_hex(16)
        salt = secrets.token_bytes(16)
        password_hash = hash_password(password, salt)
        with db_connection() as connection:
            if family_code:
                family = connection.execute(
                    "SELECT id FROM families WHERE invite_code_hash = ?",
                    (hash_invite(family_code),),
                ).fetchone()
                if family is None:
                    raise RequestError(400, "That family invite code is not valid.")
                family_id = family["id"]
            else:
                family_id = secrets.token_hex(16)
                generated_code = new_invite_code()
                connection.execute(
                    "INSERT INTO families (id, invite_code_hash) VALUES (?, ?)",
                    (family_id, hash_invite(generated_code)),
                )
            connection.execute(
                """
                INSERT INTO users (id, family_id, display_name, email, role, password_salt, password_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, family_id, display_name, email, role, salt, password_hash),
            )
            token, _ = new_session(connection, user_id)
        user = self.user_by_id(user_id)
        response = {"user": user}
        if generated_code:
            response["invite_code"] = generated_code
        self.send_json(201, response, cookie=(token, SESSION_DAYS * 86400))

    def user_by_id(self, user_id):
        with db_connection() as connection:
            row = connection.execute(
                "SELECT id, family_id, display_name, email, role FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return dict(row)

    def login(self):
        payload = self.read_json()
        email = payload.get("email")
        password = payload.get("password")
        if not isinstance(email, str) or not isinstance(password, str):
            raise RequestError(400, "Enter your email and password.")
        if not password or len(password) > 256:
            raise RequestError(400, "Email or password is incorrect.")
        with db_connection() as connection:
            row = connection.execute(
                "SELECT id, password_salt, password_hash FROM users WHERE email = ?",
                (email.strip().lower(),),
            ).fetchone()
            if row is None:
                raise RequestError(401, "Email or password is incorrect.")
            candidate = hash_password(password, row["password_salt"])
            if not hmac.compare_digest(candidate, row["password_hash"]):
                raise RequestError(401, "Email or password is incorrect.")
            token, _ = new_session(connection, row["id"])
        self.send_json(
            200,
            {"user": self.user_by_id(row["id"])},
            cookie=(token, SESSION_DAYS * 86400),
        )

    def logout(self):
        token = self.session_token()
        if token:
            token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
            with db_connection() as connection:
                connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        self.send_json(200, {"ok": True}, clear_cookie=True)

    def get_assignments(self):
        user = self.current_user()
        with db_connection() as connection:
            if user["role"] == "parent":
                rows = connection.execute(
                    """
                    SELECT assignments.id, assignments.title, assignments.subject,
                           assignments.due, assignments.notes, assignments.completed,
                           users.display_name AS student_name
                    FROM assignments
                    JOIN users ON users.id = assignments.student_id
                    WHERE assignments.family_id = ?
                    ORDER BY assignments.completed, assignments.due, assignments.created_at
                    """,
                    (user["family_id"],),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT id, title, subject, due, notes, completed, NULL AS student_name
                    FROM assignments
                    WHERE family_id = ? AND student_id = ?
                    ORDER BY completed, due, created_at
                    """,
                    (user["family_id"], user["id"]),
                ).fetchall()
        self.send_json(200, {"assignments": [dict(row) for row in rows]})

    def create_assignment(self):
        user = self.current_user()
        self.require_student(user)
        payload = self.read_json()
        title = payload.get("title")
        subject = payload.get("subject")
        due = payload.get("due")
        notes = payload.get("notes", "")
        if not isinstance(title, str) or not isinstance(subject, str) or not isinstance(due, str) or not isinstance(notes, str):
            raise RequestError(400, "Enter an assignment title, subject, and due date.")
        title = title.strip()
        notes = notes.strip()
        if not title or len(title) > 100:
            raise RequestError(400, "Assignment title must be between 1 and 100 characters.")
        if subject not in SUBJECTS:
            raise RequestError(400, "Choose a valid homework subject.")
        if len(notes) > 240:
            raise RequestError(400, "Notes must be 240 characters or fewer.")
        try:
            if date.fromisoformat(due).isoformat() != due:
                raise ValueError
        except ValueError:
            raise RequestError(400, "Enter a valid due date.")
        assignment_id = secrets.token_hex(16)
        with db_connection() as connection:
            connection.execute(
                """
                INSERT INTO assignments (id, family_id, student_id, title, subject, due, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (assignment_id, user["family_id"], user["id"], title, subject, due, notes),
            )
        self.send_json(201, {"id": assignment_id})

    def update_assignment(self):
        if urlsplit(self.path).path.count("/") != 3 or not urlsplit(self.path).path.startswith("/api/assignments/"):
            self.send_error_json(404, "Not found.")
            return
        user = self.current_user()
        self.require_student(user)
        assignment_id = urlsplit(self.path).path.rsplit("/", 1)[-1]
        payload = self.read_json()
        completed = payload.get("completed")
        if not isinstance(completed, bool):
            raise RequestError(400, "Completion status must be true or false.")
        with db_connection() as connection:
            cursor = connection.execute(
                "UPDATE assignments SET completed = ? WHERE id = ? AND family_id = ? AND student_id = ?",
                (int(completed), assignment_id, user["family_id"], user["id"]),
            )
        if cursor.rowcount == 0:
            raise RequestError(404, "Homework not found.")
        self.send_json(200, {"ok": True})

    def delete_assignment(self):
        path = urlsplit(self.path).path
        if path.count("/") != 3 or not path.startswith("/api/assignments/"):
            self.send_error_json(404, "Not found.")
            return
        user = self.current_user()
        self.require_student(user)
        assignment_id = path.rsplit("/", 1)[-1]
        with db_connection() as connection:
            cursor = connection.execute(
                "DELETE FROM assignments WHERE id = ? AND family_id = ? AND student_id = ?",
                (assignment_id, user["family_id"], user["id"]),
            )
        if cursor.rowcount == 0:
            raise RequestError(404, "Homework not found.")
        self.send_json(200, {"ok": True})

    def rotate_invite_code(self):
        user = self.current_user()
        self.require_parent(user)
        code = new_invite_code()
        with db_connection() as connection:
            connection.execute(
                "UPDATE families SET invite_code_hash = ? WHERE id = ?",
                (hash_invite(code), user["family_id"]),
            )
        self.send_json(200, {"invite_code": code})

    def log_error(self, message, *args):
        sys.stderr.write("ERROR: " + message % args + "\n")


def main():
    initialize_database()
    server = ThreadingHTTPServer((HOST, PORT), HomeworkHandler)
    print("Homework Hub is running at http://%s:%s" % (HOST, PORT), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Homework Hub.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
