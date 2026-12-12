# Hostel Attendance App

- Students log in, mark **Present** or **Outing** (reason + return time) daily **before 8:00 PM IST**.
- After 8 PM marking is closed; unmarked students count as **Absent**.
- Warden logs in to see today's status, add students, reset passwords, view monthly report, download CSV.

## Run locally
    pip install -r requirements.txt
    python app.py        # open http://127.0.0.1:5000  (login: warden / admin123)

## Environment variables
    SECRET_KEY      long random string (required in production)
    ADMIN_USER      warden username (default: warden)
    ADMIN_PASSWORD  warden password (default: admin123 - CHANGE IT, used on first run only)
    DATABASE_URL    Postgres connection string (required on Vercel). If unset, local SQLite file is used
    DB_PATH         SQLite file path for local use (default hostel.db)
