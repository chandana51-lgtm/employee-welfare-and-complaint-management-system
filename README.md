# Employee Welfare & Complaint Management System

College Academic Entrepreneurship prototype for UltraTech Cement Limited, Rajashree Cement Works, Malkhed, Kalaburagi (client: Srikant S).
**Uses sample data only. Not connected to, deployed by, or approved by UltraTech's HR, maintenance or internal systems.**

## Folder structure
```
employee_welfare_system/
  app.py            routes, login, roles, validation, admin command
  database.py       SQLite connection + table definitions
  requirements.txt  (Flask)
  .env.example      example secret/admin settings
  complaints.db     created automatically on first run
  uploads/          complaint images (served only to owner/admin)
  static/css/style.css, static/js/script.js
  templates/        base, _macros, index, register, login, employee_dashboard,
                    complaint_type, complaint_form, success, track, complaint_history,
                    complaint_details, admin_login, admin_dashboard, admin_complaints,
                    admin_complaint (details + status update), error
```
Differences from your suggested structure: uploads live in `uploads/` (not `static/`) so images cannot be opened by guessing a URL; `admin_complaint.html` and `_macros.html` were added.

## 1. Install (Windows, VS Code)
Open the folder in VS Code, then Terminal > New Terminal (PowerShell):
```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
If activation is blocked: `Set-ExecutionPolicy -Scope Process Bypass` then activate again.

## 2. Create the first administrator (no public admin signup exists)
```
$env:ADMIN_USERNAME="admin"
$env:ADMIN_PASSWORD="ChooseA-Strong-Password1"
flask --app app create-admin
```
Or run `flask --app app create-admin` alone and type them when asked. Password needs 8+ characters and is stored hashed.

## 3. Run
Optional but recommended: `$env:SECRET_KEY="any-long-random-text"` (otherwise a random key is made each run and logins reset on restart).
```
python app.py
```
Open http://127.0.0.1:5000

## 4. Test: employee
1. Register: name `Ravi Kumar`, employee ID `EMP101`, username `ravi_k`, password `Sample@123`, contact `9876543210` (or blank).
2. Try registering `ravi_k` again: you get "username already taken".
3. Log in at /login; your name shows at the top; dashboard counts are 0.

## 5. Test: complaints
1. New complaint > Workplace. Title `Broken light near Gate 2`, description `The light has not worked for three days.`, optional PNG/JPG.
2. You see the success page with an ID like `CMP-2026-0001`; status is Pending.
3. Add a Residential Area complaint: `Water leakage in quarter`.
4. Track page: search `0001`. History page: open Details.
5. Register a second employee and confirm they cannot see these (opening the URL gives 404).

## 6. Test: admin
1. Log in at /admin/login with the admin account.
2. Dashboard shows totals and category summary. All complaints: search `light`, filter by category/status.
3. Open a complaint, set status `In Progress`, remark `Electrician assigned`, Save.
4. Log in as the employee again: Track shows the new status, remark and update time. Repeat with `Resolved`.
5. While logged in as an employee, open /admin: Access denied (403).

## 7. Sample data
Employees: `ravi_k` / `Sample@123`, `meena_s` / `Sample@123` (IDs `EMP101`, `EMP102`). Images: any small PNG/JPG under 2 MB.

## 8. Troubleshooting
| Problem | Fix |
|---|---|
| `python` not recognised | Reinstall Python and tick "Add to PATH", or use `py` |
| `No module named flask` | Activate the venv, then `pip install -r requirements.txt` |
| `flask` not recognised | Use `python -m flask --app app create-admin` |
| Activation script blocked | `Set-ExecutionPolicy -Scope Process Bypass` |
| "Request not accepted" (400) | Page expired; refresh and resubmit (CSRF protection) |
| Logged out after restart | Set a fixed `SECRET_KEY` |
| Image rejected | Must be a real PNG/JPG up to 2 MB |
| Port 5000 in use | Edit last line of app.py: `app.run(debug=True, port=5001)` |
| Reset all data | Stop the server, delete `complaints.db` and `uploads/*` images, recreate admin |

## 9. How it works
- **Frontend**: Jinja2 templates in `templates/` extend `base.html` (navbar, sidebar, flash messages). `style.css` holds the navy/teal design; `script.js` does the mobile menu, character counter, upload check and confirm dialog.
- **Backend**: `app.py` (Flask). Each `@app.route` is a page. `login_required` / `admin_required` check the role stored in the session on every protected route. Passwords use `generate_password_hash`; every SQL query uses `?` placeholders; forms carry a CSRF token.
- **Database**: SQLite file with `users` (role: employee/admin), `complaints` (linked to users by `user_id`, unique `complaint_id`) and `complaint_updates` (every status change/remark, linked to the complaint and the admin).

## 10. Review 2 demo and later improvements
**Demo**: register, login, dashboard, submit both categories, ID and Pending status, track/search, history and details, admin login, filters, status + remark update, employee sees the update, access-denied page, hashed passwords in the database.
**Before the final review**: email/SMS notifications, pagination, password change/reset, complaint priority, CSV export, admin user management, automated tests, user-guide and screenshots in the report.

## Protections needed before any real company deployment
HTTPS and secure cookies (`SESSION_COOKIE_SECURE`), a production server (Gunicorn/IIS) instead of `debug=True`, a production database (PostgreSQL/MySQL) with backups, login rate limiting and lockout, password reset and company SSO, audit logs, antivirus scanning of uploads, privacy/data-protection review, and formal security testing and approval by the company's IT team. None of these are implemented in this prototype.

## New features added after Review 2 (to explain to your teacher)
1. **Complaint priority** (Low, Medium, High, Urgent): the employee chooses it; the admin list shows open and urgent complaints first.
2. **Overdue warning**: a complaint still Pending after 3 days gets a red "Overdue" tag for the admin.
3. **New-complaint badge**: the admin sidebar shows how many complaints are Pending.
4. **Employee feedback**: after a complaint is Resolved, the employee gives a 1-5 rating and a comment (once only). The admin sees it, and the dashboard shows the average rating.
5. **Download as CSV**: the admin can export all complaints and open them in Excel.
6. **Admin dashboard** also shows Urgent-open, Overdue and Average rating.

Your old `complaints.db` upgrades automatically when you start the app, so no data is lost.

## Unique features (designed for families living in company quarters)
1. **Community "Me too"**: many families share the same water line or power supply, so one fault often affects many. Employees can open the **Community** page, see neighbours' open complaints (no names, no descriptions) and tap **Me too** instead of filing a duplicate. The admin sees "Families affected: N", the list is sorted so widespread problems come first, and the dashboard has a **Most widespread open problems** panel. People who joined can follow the status under **Track**.
2. **Estimated resolution time**: after submitting, the employee sees how long similar complaints usually took (calculated from our own resolved complaints, same category and priority). If there is not enough data it says so.
Privacy note: the Community page shows only title, category, location, status and priority. It never shows names or descriptions.

## FINAL VERSION: email alerts and more
**Email alerts** (admin gets a mail for every new or reopened complaint; the employee gets a mail when the complaint is received and every time its status changes; neighbours who tapped "Me too" are told too).
- **Without any setup (Demo mode):** emails are saved and shown on the admin page **Email outbox**. Use this for your demo.
- **To send real emails** (Gmail example). In the terminal, before `python app.py`:
```
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="yourname@gmail.com"
$env:SMTP_PASSWORD="your-16-letter-app-password"
python app.py
```
(Create the app password in your Google account under Security > 2-Step Verification > App passwords.)
- Admin email: set it on the **Account** page, or use `$env:ADMIN_EMAIL="..."` before `create-admin`. Employees add their email while registering or on the Account page.

**Other final features**
1. **Duplicate-complaint detection**: before saving, the system checks for similar open complaints from neighbours and suggests "Me too".
2. **Reopen a complaint** within 7 days if the problem is not really solved (admin is emailed).
3. **Forgot password by email** (reset link valid for 1 hour, works only once) and **Change password** on the Account page.
4. **Admin Analytics**: resolution rate, average rating, times reopened, complaints by category, priority and month, **problem hotspots** by location, and average time to resolve.
5. **Security**: login lockout after 5 wrong attempts (10 minutes) and automatic logout after 60 minutes.
Before real use you would still need HTTPS, a production database and a security review.
