import os, sqlite3, csv, io, calendar
from datetime import datetime, date
from zoneinfo import ZoneInfo
from functools import wraps
from flask import (Flask, request, session, redirect, url_for,
                   render_template_string, flash, g, Response)
from werkzeug.security import generate_password_hash, check_password_hash

TZ = ZoneInfo("Asia/Kolkata")
CUTOFF_HOUR = 20  # 8:00 PM IST
DB = os.environ.get("DB_PATH", "hostel.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")


def now():
    return datetime.now(TZ)


DATABASE_URL = os.environ.get("DATABASE_URL")
if DATABASE_URL:
    import psycopg2, psycopg2.extras
    INTEGRITY = (sqlite3.IntegrityError, psycopg2.IntegrityError)
    PK = "SERIAL PRIMARY KEY"
else:
    INTEGRITY = (sqlite3.IntegrityError,)
    PK = "INTEGER PRIMARY KEY"


class DBConn:
    """Small wrapper so the same code runs on SQLite (local) and Postgres (Vercel)."""

    def __init__(self):
        if DATABASE_URL:
            self.conn = psycopg2.connect(DATABASE_URL, cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            self.conn = sqlite3.connect(DB)
            self.conn.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        if DATABASE_URL:
            sql = sql.replace("?", "%s")
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def get_db():
    if "db" not in g:
        g.db = DBConn()
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    db = DBConn()
    db.execute(f"""CREATE TABLE IF NOT EXISTS users(
        id {PK}, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
        room TEXT DEFAULT '', password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student')""")
    db.execute(f"""CREATE TABLE IF NOT EXISTS attendance(
        id {PK}, user_id INTEGER NOT NULL, day TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT DEFAULT '', return_time TEXT DEFAULT '',
        marked_at TEXT NOT NULL, UNIQUE(user_id, day))""")
    if not db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        db.execute("INSERT INTO users(username,name,password_hash,role) VALUES(?,?,?,'admin')",
                   (os.environ.get("ADMIN_USER", "warden"), "Warden",
                    generate_password_hash(os.environ.get("ADMIN_PASSWORD", "admin123"))))
    db.commit()
    db.close()


init_db()


def login_required(role):
    def deco(f):
        @wraps(f)
        def inner(*a, **kw):
            if session.get("role") != role:
                return redirect(url_for("login"))
            return f(*a, **kw)
        return inner
    return deco


BASE = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Hostel Attendance</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;background:#f4f6f8;color:#222}
header{background:#1f4e79;color:#fff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center}
header a{color:#fff;margin-left:14px}main{max-width:1000px;margin:18px auto;padding:0 14px}
.card{background:#fff;border-radius:10px;padding:16px;margin-bottom:16px;box-shadow:0 1px 4px #0002}
input,select,button{padding:9px;margin:4px 0;font-size:15px;border:1px solid #bbb;border-radius:6px}
button{background:#1f4e79;color:#fff;border:0;cursor:pointer}button.g{background:#2e7d32}button.o{background:#ef6c00}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{border:1px solid #ddd;padding:6px;text-align:center}
td.l,th.l{text-align:left}.P{background:#c8e6c9}.O{background:#ffe0b2}.A{background:#ffcdd2}
.msg{padding:10px;border-radius:6px;background:#e3f2fd;margin-bottom:10px}.scroll{overflow-x:auto}
</style></head><body>
<header><b>🏠 Hostel Attendance</b><span>{% if session.get('role') %}{{ session.get('name') }}
<a href="{{ url_for('logout') }}">Logout</a>{% endif %}</span></header>
<main>{% for m in get_flashed_messages() %}<div class="msg">{{ m }}</div>{% endfor %}
%%BODY%%</main></body></html>"""


def page(body, **ctx):
    return render_template_string(BASE.replace("%%BODY%%", body), **ctx)


@app.route("/")
def index():
    r = session.get("role")
    return redirect(url_for("admin" if r == "admin" else "student" if r == "student" else "login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = get_db().execute("SELECT * FROM users WHERE username=?",
                             (request.form["username"].strip(),)).fetchone()
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear()
            session.update(uid=u["id"], role=u["role"], name=u["name"])
            return redirect(url_for("index"))
        flash("Wrong username or password")
    return page("""<div class="card" style="max-width:340px;margin:40px auto"><h3>Login</h3>
    <form method="post"><input name="username" placeholder="Username" required style="width:94%"><br>
    <input name="password" type="password" placeholder="Password" required style="width:94%"><br>
    <button style="width:100%">Login</button></form></div>""")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------- Student ----------------
@app.route("/student")
@login_required("student")
def student():
    db, n = get_db(), now()
    today = n.strftime("%Y-%m-%d")
    rec = db.execute("SELECT * FROM attendance WHERE user_id=? AND day=?",
                     (session["uid"], today)).fetchone()
    hist = db.execute("SELECT * FROM attendance WHERE user_id=? AND day LIKE ? ORDER BY day DESC",
                      (session["uid"], today[:7] + "%")).fetchall()
    return page("""
    <div class="card"><h3>Today: {{ today }} — {{ time }} IST</h3>
    {% if rec %}<p>Marked: <b>{{ 'Present in hostel' if rec.status=='present' else 'Going out' }}</b>
      {% if rec.status=='outing' %}({{ rec.reason }}, return: {{ rec.return_time }}){% endif %}</p>{% endif %}
    {% if open %}
      <form method="post" action="{{ url_for('mark') }}">
        <button class="g" name="status" value="present">✅ I am in the hostel</button></form>
      <form method="post" action="{{ url_for('mark') }}"><p><b>Going out (outing)?</b></p>
        <input name="reason" placeholder="Reason / place" required>
        <input name="return_time" placeholder="Return time (e.g. 9 PM / tomorrow)" required>
        <button class="o" name="status" value="outing">🚶 Mark outing</button></form>
      <small>Attendance closes at 8:00 PM. You can change it until then.</small>
    {% else %}<p><b>Attendance window is closed (closes 8:00 PM).</b>
      {% if not rec %}You are marked <span style="color:red">Absent</span> today.{% endif %}</p>{% endif %}</div>
    <div class="card"><h3>This month</h3><table><tr><th>Date</th><th>Status</th><th>Details</th></tr>
    {% for h in hist %}<tr><td>{{ h.day }}</td><td class="{{ 'P' if h.status=='present' else 'O' }}">
    {{ 'Present' if h.status=='present' else 'Outing' }}</td>
    <td>{{ h.reason }} {{ h.return_time }}</td></tr>{% endfor %}</table></div>""",
                today=today, time=n.strftime("%I:%M %p"), rec=rec, hist=hist, open=n.hour < CUTOFF_HOUR)


@app.route("/mark", methods=["POST"])
@login_required("student")
def mark():
    n = now()
    if n.hour >= CUTOFF_HOUR:
        flash("Attendance is closed (after 8:00 PM).")
        return redirect(url_for("student"))
    status = request.form.get("status")
    if status not in ("present", "outing"):
        return redirect(url_for("student"))
    reason = request.form.get("reason", "")[:200] if status == "outing" else ""
    rt = request.form.get("return_time", "")[:100] if status == "outing" else ""
    get_db().execute("""INSERT INTO attendance(user_id,day,status,reason,return_time,marked_at)
        VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,day) DO UPDATE SET status=excluded.status,
        reason=excluded.reason,return_time=excluded.return_time,marked_at=excluded.marked_at""",
                     (session["uid"], n.strftime("%Y-%m-%d"), status, reason, rt, n.isoformat()))
    get_db().commit()
    flash("Attendance saved.")
    return redirect(url_for("student"))


# ---------------- Admin ----------------
@app.route("/admin")
@login_required("admin")
def admin():
    n = now()
    today = n.strftime("%Y-%m-%d")
    rows = get_db().execute("""SELECT u.id,u.username,u.name,u.room,a.status,a.reason,a.return_time
        FROM users u LEFT JOIN attendance a ON a.user_id=u.id AND a.day=?
        WHERE u.role='student' ORDER BY u.room,u.name""", (today,)).fetchall()
    closed = n.hour >= CUTOFF_HOUR
    return page("""
    <div class="card"><h3>Today ({{ today }}) <a href="{{ url_for('report') }}">Monthly report →</a></h3>
    <div class="scroll"><table><tr><th class="l">Name</th><th>Room</th><th>Username</th><th>Status</th><th>Details</th><th>Reset password</th></tr>
    {% for r in rows %}{% set s = r.status or ('absent' if closed else 'pending') %}
    <tr><td class="l">{{ r.name }}</td><td>{{ r.room }}</td><td>{{ r.username }}</td>
    <td class="{{ 'P' if s=='present' else 'O' if s=='outing' else 'A' if s=='absent' else '' }}">{{ s|capitalize }}</td>
    <td>{{ r.reason or '' }} {{ r.return_time or '' }}</td>
    <td><form method="post" action="{{ url_for('reset') }}" style="display:flex;gap:4px">
    <input type="hidden" name="id" value="{{ r.id }}"><input name="password" placeholder="new password" required>
    <button>Set</button></form></td></tr>{% endfor %}</table></div></div>
    <div class="card"><h3>Add student</h3><form method="post" action="{{ url_for('add') }}">
    <input name="name" placeholder="Full name" required> <input name="room" placeholder="Room no.">
    <input name="username" placeholder="Username" required> <input name="password" placeholder="Password" required>
    <button>Add</button></form></div>""", today=today, rows=rows, closed=closed)


@app.route("/admin/add", methods=["POST"])
@login_required("admin")
def add():
    f = request.form
    try:
        get_db().execute("INSERT INTO users(username,name,room,password_hash) VALUES(?,?,?,?)",
                         (f["username"].strip(), f["name"].strip(), f.get("room", "").strip(),
                          generate_password_hash(f["password"])))
        get_db().commit()
        flash("Student added.")
    except INTEGRITY:
        get_db().rollback()
        flash("Username already exists.")
    return redirect(url_for("admin"))


@app.route("/admin/reset", methods=["POST"])
@login_required("admin")
def reset():
    get_db().execute("UPDATE users SET password_hash=? WHERE id=? AND role='student'",
                     (generate_password_hash(request.form["password"]), request.form["id"]))
    get_db().commit()
    flash("Password updated.")
    return redirect(url_for("admin"))


def month_matrix(month):
    y, m = map(int, month.split("-"))
    nd = calendar.monthrange(y, m)[1]
    n = now()
    db = get_db()
    studs = db.execute("SELECT * FROM users WHERE role='student' ORDER BY room,name").fetchall()
    recs = {(r["user_id"], r["day"]): r["status"] for r in
            db.execute("SELECT user_id,day,status FROM attendance WHERE day LIKE ?", (month + "-%",))}
    rows = []
    for s in studs:
        cells, p, o, a = [], 0, 0, 0
        for d in range(1, nd + 1):
            dt = date(y, m, d)
            st = recs.get((s["id"], dt.isoformat()))
            if st == "present": cells.append("P"); p += 1
            elif st == "outing": cells.append("O"); o += 1
            elif dt < n.date() or (dt == n.date() and n.hour >= CUTOFF_HOUR): cells.append("A"); a += 1
            else: cells.append("-")
        rows.append((s, cells, p, o, a))
    return nd, rows


def valid_month():
    m = request.args.get("month", now().strftime("%Y-%m"))
    try:
        datetime.strptime(m, "%Y-%m")
        return m
    except ValueError:
        return now().strftime("%Y-%m")


@app.route("/admin/report")
@login_required("admin")
def report():
    month = valid_month()
    nd, rows = month_matrix(month)
    return page("""<div class="card"><h3>Monthly report</h3>
    <form method="get"><input type="month" name="month" value="{{ month }}"><button>Show</button>
    <a href="{{ url_for('report_csv', month=month) }}">Download CSV</a> · <a href="{{ url_for('admin') }}">← Today</a></form>
    <p>P = Present, O = Outing, A = Absent/not marked</p><div class="scroll"><table>
    <tr><th class="l">Name</th><th>Room</th>{% for d in range(1, nd+1) %}<th>{{ d }}</th>{% endfor %}<th>P</th><th>O</th><th>A</th></tr>
    {% for s,cells,p,o,a in rows %}<tr><td class="l">{{ s.name }}</td><td>{{ s.room }}</td>
    {% for c in cells %}<td class="{{ c if c!='-' else '' }}">{{ c }}</td>{% endfor %}<td>{{ p }}</td><td>{{ o }}</td><td>{{ a }}</td></tr>
    {% endfor %}</table></div></div>""", month=month, nd=nd, rows=rows)


@app.route("/admin/report.csv")
@login_required("admin")
def report_csv():
    month = valid_month()
    nd, rows = month_matrix(month)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Name", "Room", "Username"] + list(range(1, nd + 1)) + ["Present", "Outing", "Absent"])
    for s, cells, p, o, a in rows:
        w.writerow([s["name"], s["room"], s["username"]] + cells + [p, o, a])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=attendance-{month}.csv"})


if __name__ == "__main__":
    app.run(debug=True)
