"""Employee Welfare & Complaint Management System - college prototype (sample data only)."""
import csv
import io
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta
from functools import wraps

import click
from flask import (Flask, Response, abort, flash, redirect, render_template, request,
                   send_from_directory, session, url_for)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

import mailer
from database import BASE_DIR, close_db, get_db, init_db

app = Flask(__name__)
# Secret key comes from an environment variable. If missing, a random one is used
# (sessions then reset every time the server restarts - fine for development).
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # 2 MB upload limit
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=60)  # auto logout after 60 minutes
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.teardown_appcontext(close_db)

CATEGORIES = {"workplace": "Workplace", "residential": "Residential Area"}
STATUSES = ["Pending", "In Progress", "Resolved"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]
# A complaint still Pending after 3 days is marked Overdue for the admin
OVERDUE = ("(c.status = 'Pending' AND c.created_at < datetime('now','localtime','-3 days')) AS overdue, "
           "1 + (SELECT COUNT(*) FROM complaint_supporters s WHERE s.complaint_id = c.id) AS affected")  # affected = reporter + 'Me too' neighbours
RANK = "CASE c.priority WHEN 'Urgent' THEN 1 WHEN 'High' THEN 2 WHEN 'Medium' THEN 3 ELSE 4 END"


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------- security helpers ----------
@app.context_processor
def inject_csrf():
    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        return session["csrf_token"]
    return {"csrf_token": csrf_token}


@app.context_processor
def inject_badge():
    """Number of Pending complaints, shown as a badge in the admin sidebar."""
    n = 0
    if session.get("role") == "admin":
        n = get_db().execute("SELECT COUNT(*) FROM complaints WHERE status = 'Pending'").fetchone()[0]
    return {"pending_badge": n}


@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf_token", "")):
            abort(400)


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


def login_required(view):
    """Employee-only pages."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        role = session.get("role")
        if role == "employee":
            return view(*args, **kwargs)
        if role == "admin":
            abort(403)
        flash("Please log in to continue.", "error")
        return redirect(url_for("login"))
    return wrapped


def admin_required(view):
    """Admin-only pages. Role is checked on every request."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        role = session.get("role")
        if role == "admin":
            return view(*args, **kwargs)
        if role == "employee":
            abort(403)
        flash("Administrator login required.", "error")
        return redirect(url_for("admin_login"))
    return wrapped


def valid_image(stream):
    """Check the real file signature (not just the extension). Returns extension or None."""
    head = stream.read(12)
    stream.seek(0)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    return None


def counts(user_id=None):
    sql, args = "SELECT status, COUNT(*) AS n FROM complaints", ()
    if user_id:
        sql, args = sql + " WHERE user_id = ?", (user_id,)
    c = {s: 0 for s in STATUSES}
    for r in get_db().execute(sql + " GROUP BY status", args):
        c[r["status"]] = r["n"]
    c["Total"] = sum(c.values())
    return c


def estimate_text(category, priority):
    """NEW: estimated resolution time, worked out from our own resolved complaints."""
    base = ("SELECT COUNT(*) AS n, AVG(julianday(r.done) - julianday(c.created_at)) AS d FROM complaints c "
            "JOIN (SELECT complaint_id, MIN(created_at) AS done FROM complaint_updates "
            "WHERE status = 'Resolved' GROUP BY complaint_id) r ON r.complaint_id = c.id WHERE c.category = ?")
    db = get_db()
    for extra, args, label in ((" AND c.priority = ?", (category, priority), f"{priority} priority {category}"),
                               ("", (category,), category)):
        row = db.execute(base + extra, args).fetchone()
        if row["n"] >= 2 and row["d"] is not None:
            hours = row["d"] * 24
            if hours < 1:
                t = "less than an hour"
            elif hours < 48:
                t = f"about {round(hours)} hours"
            else:
                t = f"about {round(row['d'])} days"
            return f"Estimated time: {t} (based on {row['n']} resolved {label} complaints)."
    return "Estimated time: not enough resolved complaints yet to predict."


LATEST_REMARK = ("(SELECT remark FROM complaint_updates WHERE complaint_id = c.id "
                 "AND remark <> '' ORDER BY id DESC LIMIT 1) AS latest_remark")


# ---------- public pages ----------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    f = {}
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip() for k in ("name", "employee_id", "username", "contact", "email")}
        f["username"] = f["username"].lower()
        pw, pw2 = request.form.get("password", ""), request.form.get("confirm", "")
        errors = []
        if not 2 <= len(f["name"]) <= 60:
            errors.append("Name must be 2 to 60 characters.")
        if not re.fullmatch(r"[A-Za-z0-9-]{3,20}", f["employee_id"]):
            errors.append("Employee ID must be 3-20 letters, numbers or hyphens (sample prototype field).")
        if not re.fullmatch(r"[a-z0-9_]{4,20}", f["username"]):
            errors.append("Username must be 4-20 characters: letters, numbers or underscore.")
        if len(pw) < 8:
            errors.append("Password must be at least 8 characters.")
        if pw != pw2:
            errors.append("Passwords do not match.")
        if f["email"] and (len(f["email"]) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", f["email"])):
            errors.append("Enter a valid email address (or leave it empty).")
        if f["contact"] and not re.fullmatch(r"\d{10}", f["contact"]):
            errors.append("Contact number must be 10 digits (or leave it empty).")
        if not errors:
            try:
                # The role is always 'employee' - it can never come from the form.
                get_db().execute(
                    "INSERT INTO users (name, employee_id, username, password_hash, contact, email, role, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'employee', ?)",
                    (f["name"], f["employee_id"], f["username"], generate_password_hash(pw),
                     f["contact"] or None, f["email"] or None, now()))
                get_db().commit()
                if f["email"]:
                    mailer.send_email(f["email"], "Welcome to the Employee Welfare Portal",
                                      f"Hello {f['name']},\n\nYour account ({f['username']}) is ready. "
                                      f"You will get emails here when your complaints are updated.")
                flash("Account created. Please log in.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                errors.append("That username is already taken.")
        for e in errors:
            flash(e, "error")
    return render_template("register.html", f=f)


FAILS = {}  # failed login times, kept in memory (a real system would use a shared store)


def too_many_attempts(key):
    t = time.time()
    FAILS[key] = [x for x in FAILS.get(key, []) if t - x < 600]
    return len(FAILS[key]) >= 5


def do_login(template, expected_role, target):
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        key = (username, request.remote_addr)
        if too_many_attempts(key):
            flash("Too many failed attempts. Please wait 10 minutes and try again.", "error")
            return render_template(template)
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and user["role"] == expected_role and check_password_hash(user["password_hash"], password):
            FAILS.pop(key, None)
            session.clear()
            session.permanent = True
            session.update(user_id=user["id"], name=user["name"], role=user["role"])
            return redirect(url_for(target))
        FAILS.setdefault(key, []).append(time.time())
        flash("Incorrect username or password.", "error")
    return render_template(template)


@app.route("/login", methods=["GET", "POST"])
def login():
    return do_login("login.html", "employee", "dashboard")


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    return do_login("admin_login.html", "admin", "admin_dashboard")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


# ---------- employee pages ----------
@app.route("/dashboard")
@login_required
def dashboard():
    recent = get_db().execute(
        "SELECT * FROM complaints WHERE user_id = ? ORDER BY id DESC LIMIT 5", (session["user_id"],)).fetchall()
    return render_template("employee_dashboard.html", counts=counts(session["user_id"]), recent=recent)


@app.route("/complaint/new")
@login_required
def complaint_type():
    return render_template("complaint_type.html")


def next_complaint_id(db):
    year = datetime.now().year
    last = db.execute("SELECT complaint_id FROM complaints WHERE complaint_id LIKE ? ORDER BY id DESC LIMIT 1",
                      (f"CMP-{year}-%",)).fetchone()
    n = int(last["complaint_id"].split("-")[-1]) + 1 if last else 1
    return f"CMP-{year}-{n:04d}"


@app.route("/complaint/new/<slug>", methods=["GET", "POST"])
@login_required
def complaint_form(slug):
    category = CATEGORIES.get(slug)
    if not category:
        abort(404)
    f = {}
    if request.method == "POST":
        f = {k: request.form.get(k, "").strip() for k in ("title", "description", "location")}
        errors = []
        if not 5 <= len(f["title"]) <= 100:
            errors.append("Title must be 5 to 100 characters.")
        if not 10 <= len(f["description"]) <= 2000:
            errors.append("Description must be 10 to 2000 characters.")
        if len(f["location"]) > 100:
            errors.append("Location must be under 100 characters.")
        f["priority"] = request.form.get("priority", "Medium")
        if f["priority"] not in PRIORITIES:
            errors.append("Choose a valid priority.")
        upload, filename = request.files.get("image"), None
        if upload and upload.filename:
            ext = valid_image(upload.stream)
            if not ext:
                errors.append("Attachment must be a real PNG or JPG image (max 2 MB).")
            else:
                filename = f"{secrets.token_hex(16)}.{ext}"  # random name, original name is never used
        if not errors and request.form.get("confirm_new") != "1":
            similar = find_similar(session["user_id"], category, f["title"])
            if similar:
                return render_template("complaint_form.html", category=category, slug=slug, f=f, similar=similar)
        if not errors:
            db = get_db()
            for _ in range(3):  # retry if two people submit at the same moment
                cid = next_complaint_id(db)
                try:
                    cur = db.execute(
                        "INSERT INTO complaints (complaint_id, user_id, category, title, description, location, "
                        "image, priority, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?)",
                        (cid, session["user_id"], category, f["title"], f["description"],
                         f["location"] or None, filename, f["priority"], now(), now()))
                    db.execute("INSERT INTO complaint_updates (complaint_id, status, remark, updated_by, created_at) "
                               "VALUES (?, 'Pending', 'Complaint submitted.', ?, ?)",
                               (cur.lastrowid, session["user_id"], now()))
                    db.commit()
                    if filename:
                        upload.save(os.path.join(UPLOAD_DIR, filename))
                    notify_new_complaint(cid)
                    return redirect(url_for("success", cid=cid))
                except sqlite3.IntegrityError:
                    db.rollback()
            errors.append("Could not save the complaint. Please try again.")
        for e in errors:
            flash(e, "error")
    return render_template("complaint_form.html", category=category, slug=slug, f=f)


def own_complaint(cid):
    c = get_db().execute("SELECT * FROM complaints WHERE complaint_id = ? AND user_id = ?",
                         (cid, session["user_id"])).fetchone()
    if not c:
        abort(404)  # other people's complaints look like they do not exist
    return c


@app.route("/complaint/success/<cid>")
@login_required
def success(cid):
    c = own_complaint(cid)
    return render_template("success.html", c=c, eta=estimate_text(c["category"], c["priority"]))


@app.route("/track")
@login_required
def track():
    q = request.args.get("q", "").strip().upper()
    sql = f"SELECT c.*, {LATEST_REMARK} FROM complaints c WHERE c.user_id = ?"
    args = [session["user_id"]]
    if q:
        sql += " AND c.complaint_id LIKE ?"
        args.append(f"%{q}%")
    rows = get_db().execute(sql + " ORDER BY c.id DESC", args).fetchall()
    joined = get_db().execute(
        f"SELECT c.complaint_id, c.category, c.title, c.status, c.updated_at, {LATEST_REMARK} "
        "FROM complaint_supporters s JOIN complaints c ON c.id = s.complaint_id "
        "WHERE s.user_id = ? ORDER BY c.id DESC", (session["user_id"],)).fetchall()
    return render_template("track.html", rows=rows, q=q, joined=joined)


@app.route("/history")
@login_required
def history():
    rows = get_db().execute("SELECT * FROM complaints WHERE user_id = ? ORDER BY id DESC",
                            (session["user_id"],)).fetchall()
    return render_template("complaint_history.html", rows=rows)


@app.route("/complaint/<cid>")
@login_required
def complaint_details(cid):
    c = own_complaint(cid)
    updates = get_db().execute(
        "SELECT u.*, us.name AS by_name FROM complaint_updates u JOIN users us ON us.id = u.updated_by "
        "WHERE u.complaint_id = ? ORDER BY u.id DESC", (c["id"],)).fetchall()
    affected = 1 + get_db().execute("SELECT COUNT(*) FROM complaint_supporters WHERE complaint_id = ?",
                                    (c["id"],)).fetchone()[0]
    eta = estimate_text(c["category"], c["priority"]) if c["status"] != "Resolved" else None
    can_reopen = c["status"] == "Resolved" and get_db().execute(
        "SELECT 1 FROM complaints WHERE id = ? AND updated_at >= datetime('now','localtime','-7 days')",
        (c["id"],)).fetchone() is not None
    return render_template("complaint_details.html", c=c, updates=updates, affected=affected, eta=eta,
                           can_reopen=can_reopen)


@app.route("/uploads/<filename>")
def uploaded_file(filename):
    """Attachments are only shown to the owner or an admin."""
    row = get_db().execute("SELECT user_id FROM complaints WHERE image = ?", (filename,)).fetchone()
    if not row or session.get("role") not in ("employee", "admin"):
        abort(404)
    if session["role"] == "employee" and row["user_id"] != session["user_id"]:
        abort(403)
    return send_from_directory(UPLOAD_DIR, filename)


# ---------- NEW: community "Me too" ----------
@app.route("/community")
@login_required
def community():
    """Open complaints of neighbours (no names, no descriptions). Employees can tap 'Me too'."""
    q = request.args.get("q", "").strip()
    sql = ("SELECT c.complaint_id, c.category, c.title, c.location, c.status, c.priority, c.created_at, "
           "1 + (SELECT COUNT(*) FROM complaint_supporters s WHERE s.complaint_id = c.id) AS affected, "
           "EXISTS(SELECT 1 FROM complaint_supporters s WHERE s.complaint_id = c.id AND s.user_id = ?) AS joined "
           "FROM complaints c WHERE c.user_id <> ? AND c.status <> 'Resolved'")
    args = [session["user_id"], session["user_id"]]
    if q:
        sql += " AND (c.title LIKE ? OR c.location LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    rows = get_db().execute(sql + " ORDER BY affected DESC, c.id DESC LIMIT 50", args).fetchall()
    return render_template("community.html", rows=rows, q=q)


def joinable(cid):
    c = get_db().execute("SELECT id, user_id, status FROM complaints WHERE complaint_id = ?", (cid,)).fetchone()
    if not c or c["user_id"] == session["user_id"] or c["status"] == "Resolved":
        abort(404)
    return c


@app.route("/community/<cid>/join", methods=["POST"])
@login_required
def community_join(cid):
    c = joinable(cid)
    get_db().execute("INSERT OR IGNORE INTO complaint_supporters (complaint_id, user_id, created_at) VALUES (?, ?, ?)",
                     (c["id"], session["user_id"], now()))
    get_db().commit()
    flash("Added. The admin will see that more families are affected, and you can follow it under Track.", "success")
    return redirect(url_for("community"))


@app.route("/community/<cid>/leave", methods=["POST"])
@login_required
def community_leave(cid):
    c = joinable(cid)
    get_db().execute("DELETE FROM complaint_supporters WHERE complaint_id = ? AND user_id = ?",
                     (c["id"], session["user_id"]))
    get_db().commit()
    flash("Removed.", "success")
    return redirect(url_for("community"))


# ---------- feedback (employee rates a Resolved complaint) ----------
@app.route("/complaint/<cid>/feedback", methods=["POST"])
@login_required
def feedback(cid):
    c = own_complaint(cid)
    try:
        rating = int(request.form.get("rating", "0"))
    except ValueError:
        rating = 0
    comment = request.form.get("comment", "").strip()
    if c["status"] != "Resolved":
        flash("You can rate a complaint only after it is Resolved.", "error")
    elif c["rating"] is not None:
        flash("You have already given feedback.", "error")
    elif not 1 <= rating <= 5 or len(comment) > 300:
        flash("Choose a rating from 1 to 5 (comment up to 300 characters).", "error")
    else:
        get_db().execute("UPDATE complaints SET rating = ?, feedback = ? WHERE id = ?",
                         (rating, comment or None, c["id"]))
        get_db().commit()
        flash("Thank you for your feedback.", "success")
    return redirect(url_for("complaint_details", cid=cid))


# ---------- admin pages ----------
@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    recent = db.execute(f"SELECT c.*, u.name AS emp_name, {OVERDUE} FROM complaints c "
                        "JOIN users u ON u.id = c.user_id ORDER BY c.id DESC LIMIT 6").fetchall()
    cats = db.execute("SELECT category, COUNT(*) AS total, "
                      "SUM(status='Pending') AS pending, SUM(status='In Progress') AS progress, "
                      "SUM(status='Resolved') AS resolved FROM complaints GROUP BY category").fetchall()
    wide = db.execute(f"SELECT c.complaint_id, c.title, c.category, {OVERDUE} FROM complaints c "
                      "WHERE c.status <> 'Resolved' ORDER BY affected DESC, c.id DESC LIMIT 5").fetchall()
    wide = [w for w in wide if w["affected"] > 1]
    extra = db.execute("SELECT SUM(status <> 'Resolved' AND priority = 'Urgent') AS urgent, "
                       "SUM(status = 'Pending' AND created_at < datetime('now','localtime','-3 days')) AS overdue, "
                       "ROUND(AVG(rating), 1) AS avg_rating, COUNT(rating) AS rated FROM complaints").fetchone()
    return render_template("admin_dashboard.html", counts=counts(), recent=recent, cats=cats, extra=extra, wide=wide)


@app.route("/admin/complaints")
@admin_required
def admin_complaints():
    q = request.args.get("q", "").strip()
    cat = request.args.get("category", "")
    status = request.args.get("status", "")
    pr = request.args.get("priority", "")
    sql = (f"SELECT c.*, u.name AS emp_name, {OVERDUE} FROM complaints c "
           "JOIN users u ON u.id = c.user_id WHERE 1=1")
    args = []
    if q:
        sql += " AND (c.complaint_id LIKE ? OR c.title LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if cat in CATEGORIES.values():
        sql += " AND c.category = ?"
        args.append(cat)
    if status in STATUSES:
        sql += " AND c.status = ?"
        args.append(status)
    if pr in PRIORITIES:
        sql += " AND c.priority = ?"
        args.append(pr)
    # Open complaints first, most urgent first
    rows = get_db().execute(sql + f" ORDER BY (c.status = 'Resolved'), {RANK}, affected DESC, c.id DESC", args).fetchall()
    return render_template("admin_complaints.html", rows=rows, q=q, cat=cat, status=status, pr=pr,
                           categories=list(CATEGORIES.values()), statuses=STATUSES, priorities=PRIORITIES)


@app.route("/admin/export.csv")
@admin_required
def admin_export():
    """Download all complaints as a CSV file (opens in Excel)."""
    rows = get_db().execute(
        "SELECT c.complaint_id, u.name, u.employee_id, c.category, c.priority, c.title, c.status, "
        "c.created_at, c.updated_at, c.rating FROM complaints c JOIN users u ON u.id = c.user_id "
        "ORDER BY c.id").fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Complaint ID", "Employee", "Employee ID", "Category", "Priority", "Title", "Status",
                "Submitted", "Last update", "Rating"])
    for r in rows:
        # A leading = + - @ could run as a formula in Excel, so we add a quote in front
        w.writerow(["" if v is None else ("'" + v if isinstance(v, str) and v and v[0] in "=+-@" else v) for v in r])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=complaints.csv"})


@app.route("/admin/complaints/<cid>", methods=["GET", "POST"])
@admin_required
def admin_complaint(cid):
    db = get_db()
    c = db.execute(f"SELECT c.*, u.name AS emp_name, u.employee_id, u.contact, {OVERDUE} FROM complaints c "
                   "JOIN users u ON u.id = c.user_id WHERE c.complaint_id = ?", (cid,)).fetchone()
    if not c:
        abort(404)
    if request.method == "POST":
        status = request.form.get("status", "")
        remark = request.form.get("remark", "").strip()
        if status not in STATUSES:
            flash("Choose a valid status.", "error")
        elif len(remark) > 500:
            flash("Remark must be under 500 characters.", "error")
        else:
            db.execute("UPDATE complaints SET status = ?, updated_at = ? WHERE id = ?", (status, now(), c["id"]))
            db.execute("INSERT INTO complaint_updates (complaint_id, status, remark, updated_by, created_at) "
                       "VALUES (?, ?, ?, ?, ?)", (c["id"], status, remark, session["user_id"], now()))
            db.commit()
            notify_status(c["id"], cid, status, remark)
            flash(f"{cid} updated to {status}.", "success")
            return redirect(url_for("admin_complaint", cid=cid))
    updates = db.execute("SELECT u.*, us.name AS by_name FROM complaint_updates u JOIN users us ON us.id = u.updated_by "
                         "WHERE u.complaint_id = ? ORDER BY u.id DESC", (c["id"],)).fetchall()
    return render_template("admin_complaint.html", c=c, updates=updates, statuses=STATUSES)


# ---------- NEW: email notifications ----------
def admin_addresses():
    rows = get_db().execute("SELECT email FROM users WHERE role = 'admin' AND email IS NOT NULL AND email <> ''").fetchall()
    found = [r["email"] for r in rows]
    if not found and not mailer.smtp_ready():
        found = ["admin@portal.local"]  # demo mode only, so the Email outbox page still shows admin emails
    return found


def notify_new_complaint(cid):
    db = get_db()
    c = db.execute("SELECT c.*, u.name AS emp_name, u.employee_id, u.email AS emp_email FROM complaints c "
                   "JOIN users u ON u.id = c.user_id WHERE c.complaint_id = ?", (cid,)).fetchone()
    body = (f"A new complaint was submitted.\n\nID: {cid}\nPriority: {c['priority']}\nCategory: {c['category']}\n"
            f"Title: {c['title']}\nLocation: {c['location'] or '-'}\nBy: {c['emp_name']} ({c['employee_id']})\n\n"
            f"Open: {url_for('admin_complaint', cid=cid, _external=True)}")
    for to in admin_addresses():
        mailer.send_email(to, f"[{c['priority']}] New complaint {cid}: {c['title']}", body)
    if c["emp_email"]:
        mailer.send_email(c["emp_email"], f"We received your complaint {cid}",
                          f"Hello {c['emp_name']},\n\nYour complaint \"{c['title']}\" is saved with ID {cid} (status: Pending).\n"
                          f"Track it: {url_for('complaint_details', cid=cid, _external=True)}")


def notify_status(row_id, cid, status, remark):
    db = get_db()
    c = db.execute("SELECT title FROM complaints WHERE id = ?", (row_id,)).fetchone()
    people = db.execute("SELECT u.name, u.email FROM complaints c JOIN users u ON u.id = c.user_id WHERE c.id = ? "
                        "UNION SELECT u.name, u.email FROM complaint_supporters s JOIN users u ON u.id = s.user_id "
                        "WHERE s.complaint_id = ?", (row_id, row_id)).fetchall()
    for p in people:
        if p["email"]:
            mailer.send_email(p["email"], f"Update on {cid}: {status}",
                              f"Hello {p['name']},\n\nComplaint {cid} (\"{c['title']}\") is now: {status}.\n"
                              f"Admin remark: {remark or '-'}")


STOP = {"problem", "issue", "complaint", "please", "there", "with", "from", "have", "this", "that", "near", "broken", "since"}


def find_similar(user_id, category, title):
    """NEW: before saving, look for open complaints from neighbours with a similar title."""
    words = set(re.findall(r"[a-z]{4,}", title.lower())) - STOP
    rows = get_db().execute(
        "SELECT c.complaint_id, c.title, c.location, "
        "1 + (SELECT COUNT(*) FROM complaint_supporters s WHERE s.complaint_id = c.id) AS affected "
        "FROM complaints c WHERE c.user_id <> ? AND c.category = ? AND c.status <> 'Resolved' "
        "AND NOT EXISTS (SELECT 1 FROM complaint_supporters s WHERE s.complaint_id = c.id AND s.user_id = ?) "
        "ORDER BY c.id DESC LIMIT 100", (user_id, category, user_id)).fetchall()
    return [r for r in rows if words & (set(re.findall(r"[a-z]{4,}", r["title"].lower())) - STOP)][:3]


# ---------- NEW: account, password change, forgot/reset ----------
def any_login(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if session.get("role") not in ("employee", "admin"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


@app.route("/account", methods=["GET", "POST"])
@any_login
def account():
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    if request.method == "POST":
        if request.form.get("action") == "email":
            email = request.form.get("email", "").strip()
            if email and (len(email) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email)):
                flash("Enter a valid email address.", "error")
            else:
                db.execute("UPDATE users SET email = ? WHERE id = ?", (email or None, user["id"]))
                db.commit()
                flash("Email saved.", "success")
        else:
            cur, new, conf = (request.form.get(k, "") for k in ("current", "new", "confirm"))
            if not check_password_hash(user["password_hash"], cur):
                flash("Current password is wrong.", "error")
            elif len(new) < 8 or new != conf:
                flash("New password must be at least 8 characters and match the confirmation.", "error")
            else:
                db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user["id"]))
                db.commit()
                flash("Password changed.", "success")
        return redirect(url_for("account"))
    return render_template("account.html", user=user)


def serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="password-reset")


@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and user["email"]:
            # the token contains part of the old password hash, so it stops working after one use
            token = serializer().dumps({"id": user["id"], "h": user["password_hash"][-10:]})
            link = url_for("reset", token=token, _external=True)
            mailer.send_email(user["email"], "Reset your password",
                              f"Hello {user['name']},\n\nOpen this link within 1 hour to set a new password:\n{link}\n\n"
                              "If you did not ask for this, ignore this email.", save=False)
        flash("If that username has an email saved, a reset link has been sent.", "success")
        return redirect(url_for("login"))
    return render_template("forgot.html")


@app.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    try:
        data = serializer().loads(token, max_age=3600)
    except BadSignature:
        flash("This reset link is invalid or has expired.", "error")
        return redirect(url_for("forgot"))
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (data["id"],)).fetchone()
    if not user or user["password_hash"][-10:] != data["h"]:
        flash("This reset link was already used or is invalid.", "error")
        return redirect(url_for("forgot"))
    if request.method == "POST":
        new, conf = request.form.get("new", ""), request.form.get("confirm", "")
        if len(new) < 8 or new != conf:
            flash("Password must be at least 8 characters and match the confirmation.", "error")
        else:
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user["id"]))
            db.commit()
            flash("Password changed. Please log in.", "success")
            return redirect(url_for("admin_login" if user["role"] == "admin" else "login"))
    return render_template("reset.html")


# ---------- NEW: reopen a complaint ----------
@app.route("/complaint/<cid>/reopen", methods=["POST"])
@login_required
def reopen(cid):
    c = own_complaint(cid)
    reason = request.form.get("reason", "").strip()
    db = get_db()
    recent = db.execute("SELECT 1 FROM complaints WHERE id = ? AND updated_at >= datetime('now','localtime','-7 days')",
                        (c["id"],)).fetchone()
    if c["status"] != "Resolved" or not recent:
        flash("A complaint can be reopened only within 7 days of being resolved.", "error")
    elif not 5 <= len(reason) <= 300:
        flash("Please explain what is still wrong (5 to 300 characters).", "error")
    else:
        db.execute("UPDATE complaints SET status = 'Pending', updated_at = ?, rating = NULL, feedback = NULL WHERE id = ?",
                   (now(), c["id"]))
        db.execute("INSERT INTO complaint_updates (complaint_id, status, remark, updated_by, created_at) "
                   "VALUES (?, 'Pending', ?, ?, ?)", (c["id"], "Reopened by employee: " + reason, session["user_id"], now()))
        db.commit()
        for to in admin_addresses():
            mailer.send_email(to, f"Complaint {cid} was REOPENED",
                              f"The employee says it is not solved: {reason}\n{url_for('admin_complaint', cid=cid, _external=True)}")
        flash("Complaint reopened. The admin has been told.", "success")
    return redirect(url_for("complaint_details", cid=cid))


# ---------- NEW: admin analytics and email outbox ----------
def bars(rows):
    top = max([r[1] for r in rows] or [1]) or 1
    return [{"label": r[0], "n": r[1], "pct": round(r[1] * 100 / top)} for r in rows]


@app.route("/admin/analytics")
@admin_required
def admin_analytics():
    db = get_db()
    by_cat = bars([(r[0], r[1]) for r in db.execute("SELECT category, COUNT(*) FROM complaints GROUP BY category")])
    pri = dict(db.execute("SELECT priority, COUNT(*) FROM complaints GROUP BY priority").fetchall())
    by_pri = bars([(p, pri.get(p, 0)) for p in PRIORITIES])
    monthly = bars(list(reversed([(r[0], r[1]) for r in db.execute(
        "SELECT substr(created_at, 1, 7) AS m, COUNT(*) FROM complaints GROUP BY m ORDER BY m DESC LIMIT 6")])))
    hot = bars([(r[0], r[1]) for r in db.execute(
        "SELECT MIN(location), COUNT(*) AS n FROM complaints WHERE location IS NOT NULL AND location <> '' "
        "GROUP BY lower(location) ORDER BY n DESC LIMIT 5")])
    res = db.execute("SELECT c.category, COUNT(*) AS n, AVG(julianday(r.done) - julianday(c.created_at)) * 24 AS hrs "
                     "FROM complaints c JOIN (SELECT complaint_id, MIN(created_at) AS done FROM complaint_updates "
                     "WHERE status = 'Resolved' GROUP BY complaint_id) r ON r.complaint_id = c.id "
                     "GROUP BY c.category").fetchall()
    st = db.execute("SELECT COUNT(*) AS total, SUM(status = 'Resolved') AS solved, ROUND(AVG(rating), 1) AS avg, "
                    "COUNT(rating) AS rated FROM complaints").fetchone()
    reopened = db.execute("SELECT COUNT(*) FROM complaint_updates WHERE remark LIKE 'Reopened by employee%'").fetchone()[0]
    rate = round((st["solved"] or 0) * 100 / st["total"]) if st["total"] else 0
    return render_template("analytics.html", by_cat=by_cat, by_pri=by_pri, monthly=monthly, hot=hot, res=res,
                           st=st, reopened=reopened, rate=rate)


@app.route("/admin/outbox")
@admin_required
def admin_outbox():
    rows = get_db().execute("SELECT * FROM outbox ORDER BY id DESC LIMIT 50").fetchall()
    return render_template("outbox.html", rows=rows, live=mailer.smtp_ready())


# ---------- errors ----------
ERRORS = {400: ("Request not accepted", "The form expired or was invalid. Go back, refresh the page and try again."),
          403: ("Access denied", "Your account does not have permission to open this page."),
          404: ("Page not found", "We could not find what you were looking for."),
          413: ("File too large", "Attachments must be 2 MB or smaller."),
          500: ("Something went wrong", "An unexpected error occurred. Please try again.")}


def show_error(e):
    code = getattr(e, "code", 500)
    title, msg = ERRORS.get(code, ERRORS[500])
    return render_template("error.html", code=code, title=title, msg=msg), code


for _code in ERRORS:
    app.register_error_handler(_code, show_error)


# ---------- command: flask --app app create-admin ----------
@app.cli.command("create-admin")
def create_admin():
    """Create the first administrator (reads ADMIN_USERNAME / ADMIN_PASSWORD or asks)."""
    username = (os.environ.get("ADMIN_USERNAME") or click.prompt("Admin username")).strip().lower()
    password = os.environ.get("ADMIN_PASSWORD") or click.prompt("Admin password", hide_input=True,
                                                                  confirmation_prompt=True)
    if len(password) < 8:
        raise click.ClickException("Password must be at least 8 characters.")
    try:
        get_db().execute("INSERT INTO users (name, username, email, password_hash, role, created_at) "
                         "VALUES ('Administrator', ?, ?, ?, 'admin', ?)",
                         (username, os.environ.get("ADMIN_EMAIL") or None, generate_password_hash(password), now()))
        get_db().commit()
        click.echo(f"Administrator '{username}' created.")
    except sqlite3.IntegrityError:
        raise click.ClickException("That username already exists.")


init_db()

if __name__ == "__main__":
    app.run(debug=True)
