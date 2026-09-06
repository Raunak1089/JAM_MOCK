# JAM_MOCK

JAM_MOCK is a Flask-based mock-test platform for administering and attempting
JAM-style exams. It supports student registration and login, email OTP flows,
one-time exam attempts, configurable question papers, scoring, and an admin
interface for managing students, papers, test types, and attempt reports.

## Features

- Student registration, email verification, login, password recovery, and profile management
- MCQ, MSQ, and NAT question types
- Configurable papers and marking schemes
- One-time student attempts with timed assessments
- Admin tools for student, paper, assignment, and attempt management
- JSON paper storage and MySQL persistence
- Optional Gmail API email delivery for OTPs and account credentials

## Project Structure

```text
.
├── app.py                         # Flask application
├── jam_mock/
│   ├── papers/                    # JSON question papers
│   └── *.html                     # Email templates
└── templates/jam_mock/            # Web page templates
```

## Requirements

- Python 3.10 or newer
- MySQL or MariaDB database
- Gmail API credentials if email delivery is enabled

Install the Python packages used by the application:

```bash
python -m venv .venv
source .venv/bin/activate
pip install Flask mysql-connector-python google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

## Configuration

Before running the application, configure the database connection and Flask
secret key for your environment. The current application reads its database
configuration directly from `app.py`; move those values to environment
variables or another secret manager before deployment.

For Gmail delivery, provide a Google OAuth client file at
`jam_mock/credentials.json`. The first authenticated run may create
`jam_mock/token.pickle`. These files are intentionally ignored by Git and must
never be committed.

The database schema must contain the tables used by the application, including
students, papers, test types, assignments, attempts, and responses. The app
expects the configured database to be available before requests are handled.

## Running Locally

```bash
source .venv/bin/activate
flask --app app run --debug
```

The primary pages are:

- `/jam_landing` - public landing page
- `/jam_student_register` - student registration
- `/jam_student_login` - student login
- `/jam_student_dashboard` - student dashboard
- `/jam_login` - admin login
- `/jam_admin` - admin dashboard

## Paper Data

Place paper definitions in `jam_mock/papers/` as JSON files. The admin paper
tools can also upload, edit, download, print, and delete papers after the
database and admin account are configured.

## Security Notes

Do not use production credentials from the source tree. Rotate any database
passwords, API credentials, and Flask session keys that have previously been
stored in `app.py` or local credential files. Use environment variables or a
secret manager for deployment, and keep `credentials.json` and `token.pickle`
out of version control.
