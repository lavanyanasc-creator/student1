# Homework Hub

Homework Hub is a small Python + SQLite web app. Student accounts manage their own homework; parent accounts can see assignments and progress for the whole family without changing them. Accounts in the same family share data between devices through the server.

## Run locally

Install Python 3.9 or newer, then double-click `start-homework-hub.bat`. It starts the local server and opens the app in your browser.

Or, open PowerShell in this folder and run:

```powershell
python server.py
```

Open <http://127.0.0.1:8000>. The first **parent** account creates a family and receives an invite code. Share the full 10-character code with students when they create their accounts. Students cannot create the first family account or use a short code such as `555`. Parents who already have a family code can also join an existing family.

The server creates `homework.sqlite3` in this folder. Keep that file private and include it in backups; it contains account and homework data.

Run the API tests with:

```powershell
python -m unittest discover -s tests -v
```

Assignments saved by the earlier browser-only version remain in that browser and are not automatically imported into a family account.

## Hosting for access across the internet

The built-in server uses plain HTTP and is intended for local development. Do not expose it directly to the internet. Put it behind a trusted HTTPS reverse proxy, keep the Python server bound to localhost, and enable secure session cookies:

```powershell
$env:HOMEWORK_HOST = "127.0.0.1"
$env:HOMEWORK_PORT = "8000"
$env:HOMEWORK_COOKIE_SECURE = "1"
python server.py
```

Configure the proxy to forward the HTTPS site to `127.0.0.1:8000`. This starter does not include login rate limiting, email verification, password recovery, or automated database backups. Arrange account support and backups before relying on it for important data.

To store the database elsewhere, set `HOMEWORK_DB` to its full path before starting the server.
