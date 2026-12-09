"""Email helper. Every email is saved in the 'outbox' table.
If SMTP settings exist (environment variables) the email is also really sent, in a background thread.
If not, the project runs in DEMO mode: emails are only saved (admin can read them on the Email outbox page)."""
import os
import smtplib
import sqlite3
import threading
from datetime import datetime
from email.message import EmailMessage

from database import DB_PATH


def smtp_ready():
    return all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


def _build(to_addr, subject, body):
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"]
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body + "\n\n-- Employee Welfare Portal (college prototype, sample data)")
    return msg


def _deliver(msg):
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=20) as s:
        s.starttls()
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)


def _send_and_log(row_id, to_addr, subject, body):
    status, error = "sent", None
    try:
        _deliver(_build(to_addr, subject, body))
    except Exception as e:  # network/login problems must never crash the website
        status, error = "failed", str(e)[:200]
    if row_id:
        con = sqlite3.connect(DB_PATH)
        con.execute("UPDATE outbox SET status = ?, error = ? WHERE id = ?", (status, error, row_id))
        con.commit()
        con.close()


def send_email(to_addr, subject, body, save=True):
    """save=False is used for password-reset links, which must not be stored in the outbox."""
    if not to_addr:
        return
    ready = smtp_ready()
    row_id = None
    if save:
        con = sqlite3.connect(DB_PATH)
        cur = con.execute("INSERT INTO outbox (to_addr, subject, body, status, created_at) VALUES (?, ?, ?, ?, ?)",
                          (to_addr, subject, body, "queued" if ready else "demo", datetime.now().strftime("%Y-%m-%d %H:%M")))
        con.commit()
        row_id = cur.lastrowid
        con.close()
    if ready:
        threading.Thread(target=_send_and_log, args=(row_id, to_addr, subject, body), daemon=True).start()
    else:
        print(f"[DEMO EMAIL] to={to_addr} | {subject}" + ("" if save else f"\n{body}"))
