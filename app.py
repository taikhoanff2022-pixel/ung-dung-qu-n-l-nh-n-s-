# -*- coding: utf-8 -*-
from __future__ import annotations

import csv
import io
import math
import os
import random
import secrets
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "employee_manager.sqlite3")
APP_NAME = "Ứng Dụng Nhân Sự"
APP_TAGLINE = "Hệ thống quản lý nhân viên trực tuyến"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY", "employeehub-secret-2026")
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=14)


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def safe_int(value, default=0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def safe_float(value, default=0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def money(value) -> str:
    try:
        return f"{float(value):,.0f} VND".replace(",", ".")
    except Exception:
        return "0 VND"


def parse_date(date_text: str | None):
    if not date_text:
        return None
    try:
        return datetime.strptime(date_text, "%Y-%m-%d")
    except Exception:
        return None


def days_between(start_date: str, end_date: str) -> int:
    start = parse_date(start_date)
    end = parse_date(end_date)
    if not start or not end:
        return 0
    return max((end - start).days + 1, 0)


app.jinja_env.filters["money"] = money


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql: str, params=()):
    cur = get_db().execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    return rows


def query_one(sql: str, params=()):
    cur = get_db().execute(sql, params)
    row = cur.fetchone()
    cur.close()
    return row


def execute(sql: str, params=()):
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    rid = cur.lastrowid
    cur.close()
    return rid


def executemany(sql: str, rows):
    db = get_db()
    db.executemany(sql, rows)
    db.commit()


def init_db():
    get_db().executescript(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS departments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            code TEXT NOT NULL UNIQUE,
            description TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            department_id INTEGER,
            title TEXT NOT NULL,
            job_level TEXT,
            base_salary REAL NOT NULL DEFAULT 0,
            allowance REAL NOT NULL DEFAULT 0,
            description TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_code TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT,
            gender TEXT,
            birth_date TEXT,
            department_id INTEGER,
            position_id INTEGER,
            hire_date TEXT,
            basic_salary REAL NOT NULL DEFAULT 0,
            allowance REAL NOT NULL DEFAULT 0,
            bank_account TEXT,
            address TEXT,
            image_url TEXT,
            status TEXT NOT NULL DEFAULT 'Đang làm việc',
            notes TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (department_id) REFERENCES departments(id) ON DELETE SET NULL,
            FOREIGN KEY (position_id) REFERENCES positions(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            attendance_date TEXT NOT NULL,
            check_in TEXT,
            check_out TEXT,
            work_hours REAL NOT NULL DEFAULT 0,
            note TEXT,
            status TEXT NOT NULL DEFAULT 'Đi làm',
            created_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            leave_type TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            days INTEGER NOT NULL DEFAULT 0,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'Chờ duyệt',
            approved_by TEXT,
            approved_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS payroll (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            pay_month TEXT NOT NULL,
            basic_salary REAL NOT NULL DEFAULT 0,
            allowance REAL NOT NULL DEFAULT 0,
            bonus REAL NOT NULL DEFAULT 0,
            deduction REAL NOT NULL DEFAULT 0,
            overtime_amount REAL NOT NULL DEFAULT 0,
            net_salary REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Tạm tính',
            created_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE,
            UNIQUE(employee_id, pay_month)
        );
        CREATE TABLE IF NOT EXISTS contracts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            contract_code TEXT NOT NULL UNIQUE,
            contract_type TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            salary REAL NOT NULL DEFAULT 0,
            terms TEXT,
            status TEXT NOT NULL DEFAULT 'Hiệu lực',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            level TEXT NOT NULL DEFAULT 'info',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """
    )
    get_db().commit()


def seed_data():
    if query_one("SELECT id FROM admins LIMIT 1"):
        return
    random.seed(42)
    execute(
        "INSERT INTO admins (username, full_name, email, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("admin", "Quản trị hệ thống", "admin@nhansu.local", generate_password_hash("admin123"), now_str(), now_str()),
    )
    departments = [
        ("Nhân sự", "NS", "Quản lý nhân sự và văn hóa doanh nghiệp", now_str()),
        ("Công nghệ", "CN", "Phát triển sản phẩm và hệ thống", now_str()),
        ("Kinh doanh", "KD", "Phát triển doanh thu và khách hàng", now_str()),
        ("Tài chính", "TC", "Kế toán tài chính và ngân sách", now_str()),
        ("Truyền thông", "TT", "Thương hiệu và truyền thông", now_str()),
    ]
    executemany("INSERT INTO departments (name, code, description, created_at) VALUES (?, ?, ?, ?)", departments)
    dept_rows = query_all("SELECT * FROM departments ORDER BY id")
    dept_ids = [row["id"] for row in dept_rows]
    positions = [
        (dept_ids[0], "Chuyên viên nhân sự", "Nhân viên", 12000000, 1500000, "Tuyển dụng và hỗ trợ nhân sự", now_str()),
        (dept_ids[0], "Trưởng phòng nhân sự", "Quản lý", 22000000, 2500000, "Quản lý phòng nhân sự", now_str()),
        (dept_ids[1], "Chuyên viên phát triển máy chủ", "Chuyên viên", 22000000, 2500000, "Phát triển giao diện lập trình", now_str()),
        (dept_ids[1], "Chuyên viên giao diện", "Chuyên viên", 21000000, 2500000, "Phát triển giao diện", now_str()),
        (dept_ids[1], "Trưởng nhóm kỹ thuật", "Trưởng nhóm", 32000000, 5000000, "Điều phối kỹ thuật", now_str()),
        (dept_ids[2], "Chuyên viên kinh doanh", "Nhân viên", 14000000, 3000000, "Phát triển khách hàng", now_str()),
        (dept_ids[2], "Trưởng phòng kinh doanh", "Quản lý", 28000000, 6000000, "Quản lý doanh số", now_str()),
        (dept_ids[3], "Kế toán viên", "Chuyên viên", 18000000, 2000000, "Vận hành tài chính", now_str()),
        (dept_ids[4], "Chuyên viên truyền thông", "Chuyên viên", 17000000, 2000000, "Truyền thông thương hiệu", now_str()),
        (dept_ids[4], "Trưởng phòng truyền thông", "Quản lý", 26000000, 4500000, "Quản lý chiến dịch", now_str()),
    ]
    executemany(
        "INSERT INTO positions (department_id, title, job_level, base_salary, allowance, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        positions,
    )
    pos_rows = query_all("SELECT * FROM positions ORDER BY id")
    first_names = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Phan", "Vũ", "Đặng"]
    last_names = ["An", "Bình", "Chi", "Dũng", "Giang", "Hạnh", "Khánh", "Linh", "Minh", "Nam", "Phương", "Quỳnh", "Trang"]
    image_seeds = list(range(10, 80))
    employee_rows = []
    for i in range(1, 19):
        pos = pos_rows[(i - 1) % len(pos_rows)]
        name = f"{random.choice(first_names)} {random.choice(last_names)} {random.choice(last_names)}"
        employee_rows.append(
            (
                f"NV{i:04d}",
                name,
                f"nhanvien{i}@nhansu.local",
                f"09{random.randint(10000000, 99999999)}",
                random.choice(["Nam", "Nữ"]),
                f"199{random.randint(0,9)}-{random.randint(1,12):02d}-{random.randint(1,28):02d}",
                pos["department_id"],
                pos["id"],
                f"202{random.randint(1,4)}-{random.randint(1,12):02d}-{random.randint(1,28):02d}",
                float(pos["base_salary"]),
                float(pos["allowance"]),
                f"9704{random.randint(1000000000, 9999999999)}",
                f"Số {random.randint(1,150)} Nguyễn Huệ, Quận {random.randint(1, 12)}, TP.HCM",
                f"https://i.pravatar.cc/240?img={image_seeds[i]}",
                random.choice(["Đang làm việc", "Đang làm việc", "Đang làm việc", "Thử việc"]),
                "Nhân viên mẫu được tạo tự động",
                now_str(),
            )
        )
    executemany(
        """
        INSERT INTO employees (
            employee_code, full_name, email, phone, gender, birth_date, department_id, position_id,
            hire_date, basic_salary, allowance, bank_account, address, image_url, status, notes, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        employee_rows,
    )
    employees = query_all("SELECT * FROM employees ORDER BY id")
    month_prefix = datetime.now().strftime("%Y-%m")
    attendance_rows = []
    for employee in employees:
        for day in range(1, 11):
            date_text = f"{month_prefix}-{day:02d}"
            check_in = f"{date_text} 08:{random.randint(0,20):02d}:00"
            check_out = f"{date_text} 17:{random.randint(0,40):02d}:00"
            attendance_rows.append(
                (
                    employee["id"],
                    date_text,
                    check_in,
                    check_out,
                    round(8 + random.random(), 2),
                    "Dữ liệu mẫu",
                    "Đi làm",
                    now_str(),
                )
            )
    executemany(
        "INSERT INTO attendance (employee_id, attendance_date, check_in, check_out, work_hours, note, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        attendance_rows,
    )
    leave_rows = []
    for idx, employee in enumerate(employees[:8], start=1):
        start_date = f"{month_prefix}-{10 + idx:02d}"
        end_date = f"{month_prefix}-{11 + idx:02d}"
        status = random.choice(["Chờ duyệt", "Đã duyệt", "Từ chối"])
        leave_rows.append(
            (
                employee["id"],
                random.choice(["Nghỉ phép", "Nghỉ ốm", "Công tác"]),
                start_date,
                end_date,
                days_between(start_date, end_date),
                "Quản trị hệ thống" if status != "Chờ duyệt" else None,
                status,
                "Quản trị hệ thống" if status != "Chờ duyệt" else None,
                now_str() if status != "Chờ duyệt" else None,
                now_str(),
            )
        )
    executemany(
        "INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, status, approved_by, approved_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        leave_rows,
    )
    payroll_rows = []
    current_month = datetime.now().strftime("%Y-%m")
    for employee in employees:
        bonus = random.randint(300000, 2000000)
        deduction = random.randint(0, 1000000)
        overtime = random.randint(100000, 900000)
        net = float(employee["basic_salary"]) + float(employee["allowance"]) + bonus + overtime - deduction
        payroll_rows.append(
            (
                employee["id"],
                current_month,
                float(employee["basic_salary"]),
                float(employee["allowance"]),
                bonus,
                deduction,
                overtime,
                net,
                random.choice(["Tạm tính", "Đã thanh toán"]),
                now_str(),
            )
        )
    executemany(
        "INSERT INTO payroll (employee_id, pay_month, basic_salary, allowance, bonus, deduction, overtime_amount, net_salary, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        payroll_rows,
    )
    contract_rows = []
    for idx, employee in enumerate(employees, start=1):
        contract_rows.append(
            (
                employee["id"],
                f"HD-{idx:04d}",
                random.choice(["Thử việc", "Xác định thời hạn", "Không xác định thời hạn"]),
                f"{2024 if idx % 2 else 2025}-01-01",
                f"{2026 if idx % 3 else 2025}-12-31",
                float(employee["basic_salary"]),
                "Điều khoản hợp đồng lao động mẫu",
                "Hiệu lực",
                now_str(),
                now_str(),
            )
        )
    executemany(
        "INSERT INTO contracts (employee_id, contract_code, contract_type, start_date, end_date, salary, terms, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        contract_rows,
    )
    executemany(
        "INSERT INTO notifications (title, message, level, is_active, created_at) VALUES (?, ?, ?, ?, ?)",
        [
            ("Ký hợp đồng", "Kiểm tra các hợp đồng sắp hết hạn trong tháng này.", "warning", 1, now_str()),
            ("Thông báo hệ thống", "Hệ thống quản lý nhân viên đã được khởi tạo thành công.", "success", 1, now_str()),
            ("Bảng lương", "Bảng lương tháng này đã được tính toán tự động.", "info", 1, now_str()),
        ],
    )


def normalize_seeded_data():
    replacements = {
        "Ná»¯": "Nữ",
        "Dá»¯ liá»u máº«u": "Dữ liệu mẫu",
        "Äi lÃ m": "Đi làm",
        "Táº¡m tÃ­nh": "Tạm tính",
        "ÄÃ£ thanh toÃ¡n": "Đã thanh toán",
        "Quáº£n trá» há» thá»ng": "Quản trị hệ thống",
        "Ki?m tra c?c h?p ??ng s?p h?t h?n trong th?ng n?y.": "Kiểm tra các hợp đồng sắp hết hạn trong tháng này.",
        "KÃ½ há»£p Äá»ng": "Ký hợp đồng",
        "?? thanh to?n": "Đã thanh toán",
    }
    for table, columns in {
        "employees": ["gender", "address", "status", "notes"],
        "attendance": ["note", "status"],
        "leave_requests": ["approved_by", "status", "reason", "leave_type"],
        "payroll": ["status"],
        "notifications": ["title", "message"],
    }.items():
        for column in columns:
            for bad, good in replacements.items():
                execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (good, bad))


def ensure_csrf_token() -> str:
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def validate_csrf() -> bool:
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return True
    token = request.form.get("csrf_token") or request.headers.get("X-CSRFToken")
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        token = token or payload.get("csrf_token")
    return bool(token and token == session.get("csrf_token"))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.admin:
            flash(("danger", "Vui lòng đăng nhập để tiếp tục."))
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


@app.before_request
def load_state():
    ensure_csrf_token()
    admin_id = session.get("admin_id")
    g.admin = query_one("SELECT * FROM admins WHERE id = ?", (admin_id,)) if admin_id else None
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not validate_csrf():
        abort(400, description="Mã CSRF không hợp lệ")


def common_context():
    return {
        "app_name": APP_NAME,
        "app_tagline": APP_TAGLINE,
        "current_admin": g.admin,
        "csrf_token": ensure_csrf_token(),
        "current_path": request.path,
        "active_notifications": query_all("SELECT * FROM notifications WHERE is_active = 1 ORDER BY id DESC LIMIT 8"),
        "today": today_str(),
    }


def render_page(title: str, body_template: str, extra_js: str = "", **kwargs):
    context = common_context()
    context.update(kwargs)
    body_html = render_template_string(body_template, **context)
    base_template = """
<!doctype html>
<html lang="vi" data-bs-theme="dark">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{{ title }} - {{ app_name }}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.2/css/all.min.css" rel="stylesheet">
    <style>
        :root{--sidebar:#111827;--surface:#0f172a;--surface-2:#111827;--card:#1e293b;--text:#e5e7eb;--muted:#94a3b8;--border:rgba(255,255,255,.08);--shadow:0 12px 30px rgba(0,0,0,.22)}
        html[data-bs-theme='light']{--sidebar:#ffffff;--surface:#f1f5f9;--surface-2:#ffffff;--card:#ffffff;--text:#0f172a;--muted:#64748b;--border:rgba(15,23,42,.08);--shadow:0 12px 30px rgba(15,23,42,.08)}
        body{background:linear-gradient(180deg,var(--surface),color-mix(in srgb,var(--surface) 90%,#000 10%));color:var(--text);min-height:100vh}
        a{text-decoration:none}.layout{min-height:100vh}.sidebar{width:280px;background:color-mix(in srgb,var(--sidebar) 92%,transparent);border-right:1px solid var(--border);position:sticky;top:0;height:100vh;overflow:auto}
        .main-panel{min-width:0;flex:1}.brand-box{background:linear-gradient(135deg, rgba(14,165,233,.16), rgba(139,92,246,.16));border:1px solid var(--border)}.nav-link-side{display:flex;align-items:center;gap:.75rem;padding:.85rem 1rem;border-radius:1rem;color:var(--text);margin-bottom:.35rem}
        .nav-link-side:hover,.nav-link-side.active{background:rgba(14,165,233,.14);color:#fff}html[data-bs-theme='light'] .nav-link-side:hover,html[data-bs-theme='light'] .nav-link-side.active{color:#0f172a}
        .topbar{background:color-mix(in srgb,var(--surface-2) 94%,transparent);border-bottom:1px solid var(--border);position:sticky;top:0;z-index:1030;backdrop-filter:blur(12px)}
        .card-ui,.table-card,.form-card{background:color-mix(in srgb,var(--card) 96%,transparent);border:1px solid var(--border);border-radius:1.25rem;box-shadow:var(--shadow)}
        .metric-card{border-radius:1.25rem;padding:1.25rem;background:linear-gradient(135deg, rgba(14,165,233,.12), rgba(139,92,246,.12));border:1px solid var(--border);box-shadow:var(--shadow)}
        .employee-avatar{width:52px;height:52px;border-radius:50%;object-fit:cover;border:2px solid rgba(255,255,255,.1)}.employee-avatar-lg{width:120px;height:120px;border-radius:1rem;object-fit:cover;border:3px solid rgba(255,255,255,.12)}
        .text-muted-ui{color:var(--muted)}.badge-soft{background:rgba(14,165,233,.14);border:1px solid rgba(14,165,233,.24);color:#bae6fd}.quick-action{border:1px dashed var(--border);border-radius:1rem;padding:1rem;background:rgba(255,255,255,.02)}
        @media (max-width:991px){.sidebar{display:none}.sidebar.show-mobile{display:block;position:fixed;z-index:1045;left:0;top:0;bottom:0}.main-panel{width:100%}}
    </style>
</head>
<body>
<div class="layout d-flex">
    <aside class="sidebar p-3" id="appSidebar">
        <div class="brand-box rounded-4 p-3 mb-4"><div class="d-flex align-items-center justify-content-between gap-3"><div><div class="small text-muted-ui">{{ app_tagline }}</div><div class="h4 fw-bold mb-0">{{ app_name }}</div></div><div class="fs-2 text-info"><i class="fa-solid fa-users-gear"></i></div></div></div>
        <div class="small text-uppercase text-muted-ui mb-2">Điều hướng</div>
        <a class="nav-link-side {{ 'active' if current_path == url_for('dashboard') else '' }}" href="{{ url_for('dashboard') }}"><i class="fa-solid fa-chart-line"></i><span>Bảng điều khiển</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/employees') else '' }}" href="{{ url_for('employees') }}"><i class="fa-solid fa-id-card"></i><span>Nhân viên</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/departments') else '' }}" href="{{ url_for('departments') }}"><i class="fa-solid fa-building"></i><span>Phòng ban</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/positions') else '' }}" href="{{ url_for('positions') }}"><i class="fa-solid fa-briefcase"></i><span>Chức vụ</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/attendance') else '' }}" href="{{ url_for('attendance_page') }}"><i class="fa-solid fa-clock"></i><span>Chấm công</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/leaves') else '' }}" href="{{ url_for('leave_requests_page') }}"><i class="fa-solid fa-plane-departure"></i><span>Nghỉ phép</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/payroll') else '' }}" href="{{ url_for('payroll_page') }}"><i class="fa-solid fa-wallet"></i><span>Bảng lương</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/contracts') else '' }}" href="{{ url_for('contracts_page') }}"><i class="fa-solid fa-file-signature"></i><span>Hợp đồng</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/notifications') else '' }}" href="{{ url_for('notifications_page') }}"><i class="fa-solid fa-bell"></i><span>Thông báo</span></a>
        <a class="nav-link-side {{ 'active' if current_path.startswith('/reports') else '' }}" href="{{ url_for('reports_page') }}"><i class="fa-solid fa-file-export"></i><span>Báo cáo</span></a>
    </aside>
    <div class="main-panel d-flex flex-column">
        <nav class="topbar"><div class="container-fluid py-3 px-3 px-lg-4 d-flex align-items-center justify-content-between gap-3"><div class="d-flex align-items-center gap-2"><button class="btn btn-outline-secondary d-lg-none" id="sidebarToggle"><i class="fa-solid fa-bars"></i></button><div><div class="small text-muted-ui">Quản trị hệ thống</div><div class="fw-semibold">{{ title }}</div></div></div><div class="d-flex align-items-center gap-2 gap-lg-3"><button class="btn btn-outline-secondary" id="themeToggle" title="Đổi giao diện"><i class="fa-solid fa-moon"></i></button><button class="btn btn-outline-info position-relative" data-bs-toggle="modal" data-bs-target="#notificationModal"><i class="fa-solid fa-bell"></i>{% if active_notifications|length %}<span class="position-absolute top-0 start-100 translate-middle badge rounded-pill bg-danger">{{ active_notifications|length }}</span>{% endif %}</button>{% if current_admin %}<div class="dropdown"><button class="btn btn-outline-light dropdown-toggle" data-bs-toggle="dropdown"><i class="fa-solid fa-user-shield me-1"></i>{{ current_admin['full_name'] }}</button><ul class="dropdown-menu dropdown-menu-end"><li><a class="dropdown-item" href="{{ url_for('change_password') }}">Đổi mật khẩu</a></li><li><hr class="dropdown-divider"></li><li><a class="dropdown-item" href="{{ url_for('logout') }}">Đăng xuất</a></li></ul></div>{% endif %}</div></div></nav>
        <main class="container-fluid py-4 px-3 px-lg-4 flex-grow-1">{{ body|safe }}</main>
    </div>
</div>
<div class="modal fade" id="notificationModal" tabindex="-1"><div class="modal-dialog modal-lg modal-dialog-centered"><div class="modal-content card-ui border-0"><div class="modal-header border-secondary-subtle"><h5 class="modal-title">Thông báo nội bộ</h5><button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button></div><div class="modal-body">{% for item in active_notifications %}<div class="border rounded-4 p-3 mb-3"><div class="d-flex justify-content-between gap-3"><div><div class="fw-semibold">{{ item['title'] }}</div><div class="small text-muted-ui mb-2">{{ item['created_at'][:16] }}</div><div>{{ item['message'] }}</div></div><span class="badge text-bg-{{ item['level'] if item['level'] in ['success','warning','danger','info','secondary'] else 'secondary' }}">{{ {'info': 'Thông tin', 'success': 'Thành công', 'warning': 'Cảnh báo', 'danger': 'Khẩn cấp', 'secondary': 'Nội bộ'}.get(item['level'], item['level']) }}</span></div></div>{% else %}<div class="text-center text-muted-ui py-4">Không có thông báo nào.</div>{% endfor %}</div></div></div></div>
<div class="toast-container position-fixed top-0 end-0 p-3" id="toastContainer"></div>
<div id="flashData" class="d-none">{% with messages = get_flashed_messages() %}{% for item in messages %}<div class="flash-item" data-level="{{ item[0] }}" data-message="{{ item[1] }}"></div>{% endfor %}{% endwith %}</div>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
<script>
function showToast(message,level='info'){const map={success:'success',warning:'warning',danger:'danger',info:'info'};const toast=document.createElement('div');toast.className='toast align-items-center text-bg-'+(map[level]||'secondary')+' border-0';toast.innerHTML=`<div class="d-flex"><div class="toast-body">${message}</div><button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button></div>`;document.getElementById('toastContainer').appendChild(toast);const bsToast=new bootstrap.Toast(toast,{delay:2600});bsToast.show();toast.addEventListener('hidden.bs.toast',()=>toast.remove())}
function initTheme(){const saved=localStorage.getItem('employeehub-theme')||'dark';document.documentElement.setAttribute('data-bs-theme',saved);const icon=document.querySelector('#themeToggle i');if(icon)icon.className=saved==='dark'?'fa-solid fa-sun':'fa-solid fa-moon'}
document.addEventListener('DOMContentLoaded',()=>{initTheme();const toggle=document.getElementById('themeToggle');if(toggle){toggle.addEventListener('click',()=>{const next=document.documentElement.getAttribute('data-bs-theme')==='dark'?'light':'dark';document.documentElement.setAttribute('data-bs-theme',next);localStorage.setItem('employeehub-theme',next);initTheme()})}const sidebarToggle=document.getElementById('sidebarToggle');const sidebar=document.getElementById('appSidebar');if(sidebarToggle&&sidebar){sidebarToggle.addEventListener('click',()=>sidebar.classList.toggle('show-mobile'))}document.querySelectorAll('.table-search-input').forEach((input)=>{input.addEventListener('input',()=>{const target=document.querySelector(input.dataset.target);if(!target)return;const keyword=input.value.trim().toLowerCase();target.querySelectorAll('tbody tr').forEach((tr)=>{tr.style.display=tr.innerText.toLowerCase().includes(keyword)?'':'none'})})});document.querySelectorAll('#flashData .flash-item').forEach((item)=>showToast(item.dataset.message,item.dataset.level))})
</script>
{% if extra_js %}<script>{{ extra_js|safe }}</script>{% endif %}
</body>
</html>
    """
    return render_template_string(base_template, title=title, body=body_html, extra_js=extra_js, **context)


def employee_options():
    return query_all(
        """
        SELECT e.id, e.full_name, e.employee_code, d.name AS department_name, p.title AS position_title
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN positions p ON p.id = e.position_id
        ORDER BY e.full_name
        """
    )


def department_options():
    return query_all("SELECT * FROM departments ORDER BY name")


def position_options():
    return query_all("SELECT p.*, d.name AS department_name FROM positions p LEFT JOIN departments d ON d.id = p.department_id ORDER BY p.title")


def employee_detail_row(employee_id: int):
    return query_one(
        """
        SELECT e.*, d.name AS department_name, p.title AS position_title, p.job_level
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN positions p ON p.id = e.position_id
        WHERE e.id = ?
        """,
        (employee_id,),
    )


def dashboard_stats():
    today = today_str()
    current_month = datetime.now().strftime("%Y-%m")
    current_birth_month = datetime.now().strftime("%m")
    return {
        "total_employees": query_one("SELECT COUNT(*) AS c FROM employees")["c"],
        "total_departments": query_one("SELECT COUNT(*) AS c FROM departments")["c"],
        "total_salary": query_one("SELECT COALESCE(SUM(net_salary), 0) AS s FROM payroll WHERE pay_month = ?", (current_month,))["s"],
        "total_leaves": query_one("SELECT COUNT(*) AS c FROM leave_requests")["c"],
        "expiring_contracts": query_one("SELECT COUNT(*) AS c FROM contracts WHERE end_date <= ?", ((datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d"),))["c"],
        "birthdays_this_month": query_one(
            "SELECT COUNT(*) AS c FROM employees WHERE birth_date IS NOT NULL AND birth_date != '' AND substr(birth_date, 6, 2) = ?",
            (current_birth_month,),
        )["c"],
        "absent_today": query_one(
            """
            SELECT COUNT(*) AS c
            FROM employees e
            LEFT JOIN attendance a ON a.employee_id = e.id AND a.attendance_date = ?
            WHERE e.status IN ('Đang làm việc', 'Thử việc') AND a.id IS NULL
            """,
            (today,),
        )["c"],
    }


def pagination_meta(total_items: int, page: int, per_page: int):
    total_pages = max(1, math.ceil(total_items / per_page))
    return total_pages, max(1, min(page, total_pages))


def add_months(base: datetime, delta: int) -> datetime:
    month_index = (base.year * 12 + (base.month - 1)) + delta
    year = month_index // 12
    month = month_index % 12 + 1
    return datetime(year, month, 1)


def recent_month_labels(count: int = 6):
    start = datetime(datetime.now().year, datetime.now().month, 1)
    return [add_months(start, delta).strftime("%Y-%m") for delta in range(-(count - 1), 1)]


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = query_one("SELECT * FROM admins WHERE username = ?", (username,))
        if admin and check_password_hash(admin["password_hash"], password):
            session["admin_id"] = admin["id"]
            flash(("success", "Đăng nhập thành công."))
            return redirect(request.args.get("next") or url_for("dashboard"))
        flash(("danger", "Sai tên đăng nhập hoặc mật khẩu."))
    body = """
    <div class="row justify-content-center align-items-center" style="min-height:100vh">
        <div class="col-lg-5">
            <div class="form-card p-4 p-lg-5">
                <div class="text-center mb-4">
                    <div class="display-6 mb-3 text-info"><i class="fa-solid fa-users-gear"></i></div>
                    <h1 class="fw-bold mb-2">{{ app_name }}</h1>
                    <p class="text-muted-ui mb-0">Đăng nhập khu vực quản trị nhân sự</p>
                </div>
                <form method="post" class="row g-3">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                    <div class="col-12"><label class="form-label">Tên đăng nhập</label><input class="form-control form-control-lg rounded-4" name="username" value="admin" required></div>
                    <div class="col-12"><label class="form-label">Mật khẩu</label><input type="password" class="form-control form-control-lg rounded-4" name="password" value="admin123" required></div>
                    <div class="col-12 d-grid"><button class="btn btn-info btn-lg rounded-4">Đăng nhập</button></div>
                    <div class="col-12"><div class="alert alert-info border-0 rounded-4 mb-0">Tài khoản mặc định: <strong>admin</strong> / <strong>admin123</strong></div></div>
                </form>
            </div>
        </div>
    </div>
    """
    return render_page("Đăng nhập", body)


@app.route("/logout")
def logout():
    session.clear()
    flash(("success", "Đã đăng xuất khỏi hệ thống."))
    return redirect(url_for("login"))


@app.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        old_password = request.form.get("old_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        if not check_password_hash(g.admin["password_hash"], old_password):
            flash(("danger", "Mật khẩu hiện tại không đúng."))
        elif len(new_password) < 6:
            flash(("danger", "Mật khẩu mới phải có ít nhất 6 ký tự."))
        elif new_password != confirm_password:
            flash(("danger", "Xác nhận mật khẩu không khớp."))
        else:
            execute("UPDATE admins SET password_hash = ?, updated_at = ? WHERE id = ?", (generate_password_hash(new_password), now_str(), g.admin["id"]))
            flash(("success", "Đổi mật khẩu thành công."))
            return redirect(url_for("dashboard"))
    body = """
    <div class="row justify-content-center">
        <div class="col-lg-6">
            <div class="form-card p-4">
                <h2 class="fw-bold mb-4">Đổi mật khẩu quản trị</h2>
                <form method="post" class="row g-3">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                    <div class="col-12"><label class="form-label">Mật khẩu hiện tại</label><input type="password" class="form-control rounded-4" name="old_password" required></div>
                    <div class="col-md-6"><label class="form-label">Mật khẩu mới</label><input type="password" class="form-control rounded-4" name="new_password" required></div>
                    <div class="col-md-6"><label class="form-label">Xác nhận mật khẩu</label><input type="password" class="form-control rounded-4" name="confirm_password" required></div>
                    <div class="col-12 d-grid"><button class="btn btn-info rounded-4">Cập nhật mật khẩu</button></div>
                </form>
            </div>
        </div>
    </div>
    """
    return render_page("Đổi mật khẩu", body)


@app.route("/")
@login_required
def dashboard():
    stats = dashboard_stats()
    dept_chart = query_all("SELECT d.name, COUNT(e.id) AS c FROM departments d LEFT JOIN employees e ON e.department_id = d.id GROUP BY d.id ORDER BY d.name")
    leave_chart = query_all("SELECT status, COUNT(*) AS c FROM leave_requests GROUP BY status ORDER BY status")
    payroll_chart = query_all("SELECT pay_month, COALESCE(SUM(net_salary), 0) AS total FROM payroll GROUP BY pay_month ORDER BY pay_month DESC LIMIT 6")
    recent_employees = query_all("SELECT e.*, d.name AS department_name, p.title AS position_title FROM employees e LEFT JOIN departments d ON d.id = e.department_id LEFT JOIN positions p ON p.id = e.position_id ORDER BY e.id DESC LIMIT 5")
    expiring_contracts = query_all("SELECT c.*, e.full_name FROM contracts c JOIN employees e ON e.id = c.employee_id WHERE c.end_date <= ? ORDER BY c.end_date ASC LIMIT 5", ((datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d"),))
    birthdays_this_month = query_all(
        """
        SELECT e.full_name, e.employee_code, e.birth_date, d.name AS department_name
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        WHERE e.birth_date IS NOT NULL AND e.birth_date != '' AND substr(e.birth_date, 6, 2) = ?
        ORDER BY substr(e.birth_date, 9, 2), e.full_name
        LIMIT 8
        """,
        (datetime.now().strftime("%m"),),
    )
    body = """
    <div class="row g-4 mb-4">
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Tổng nhân viên</div><div class="h2 fw-bold mb-1">{{ stats['total_employees'] }}</div><div class="text-muted-ui">Đang được quản lý trong hệ thống</div></div></div>
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Tổng phòng ban</div><div class="h2 fw-bold mb-1">{{ stats['total_departments'] }}</div><div class="text-muted-ui">Cơ cấu tổ chức hiện tại</div></div></div>
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Tổng lương tháng</div><div class="h4 fw-bold mb-1">{{ stats['total_salary']|money }}</div><div class="text-muted-ui">Bảng lương tháng này</div></div></div>
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Đơn nghỉ phép</div><div class="h2 fw-bold mb-1">{{ stats['total_leaves'] }}</div><div class="text-muted-ui">Hợp đồng sắp hết hạn: {{ stats['expiring_contracts'] }}</div></div></div>
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Sinh nhật trong tháng</div><div class="h2 fw-bold mb-1">{{ stats['birthdays_this_month'] }}</div><div class="text-muted-ui">Nhân viên có ngày sinh trong tháng này</div></div></div>
        <div class="col-sm-6 col-xl-3"><div class="metric-card"><div class="small text-muted-ui mb-2">Vắng mặt hôm nay</div><div class="h2 fw-bold mb-1">{{ stats['absent_today'] }}</div><div class="text-muted-ui">Chưa có bản ghi chấm công trong ngày</div></div></div>
    </div>
    <div class="row g-4">
        <div class="col-xl-8"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h4 class="fw-bold mb-0">Biểu đồ nhân viên theo phòng ban</h4><span class="badge badge-soft">Bảng điều khiển</span></div><canvas id="deptChart" height="120"></canvas></div></div>
        <div class="col-xl-4"><div class="table-card p-4 h-100"><h4 class="fw-bold mb-3">Trạng thái nghỉ phép</h4><canvas id="leaveChart" height="220"></canvas></div></div>
        <div class="col-xl-7"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h4 class="fw-bold mb-0">Nhân viên mới</h4><a class="btn btn-sm btn-outline-info rounded-4" href="{{ url_for('employees') }}">Quản lý nhân viên</a></div><div class="table-responsive"><table class="table align-middle mb-0"><thead><tr><th>Nhân viên</th><th>Phòng ban</th><th>Chức vụ</th><th>Trạng thái</th></tr></thead><tbody>{% for item in recent_employees %}<tr><td><div class="d-flex align-items-center gap-3"><img src="{{ item['image_url'] }}" class="employee-avatar"><div><div class="fw-semibold">{{ item['full_name'] }}</div><div class="small text-muted-ui">{{ item['employee_code'] }}</div></div></div></td><td>{{ item['department_name'] or '-' }}</td><td>{{ item['position_title'] or '-' }}</td><td><span class="badge text-bg-secondary">{{ item['status'] }}</span></td></tr>{% endfor %}</tbody></table></div></div></div>
        <div class="col-xl-5"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h4 class="fw-bold mb-0">Hợp đồng sắp hết hạn</h4><a class="btn btn-sm btn-outline-warning rounded-4" href="{{ url_for('contracts_page') }}">Xem hợp đồng</a></div>{% for item in expiring_contracts %}<div class="quick-action mb-3"><div class="fw-semibold">{{ item['full_name'] }}</div><div class="small text-muted-ui">{{ item['contract_code'] }} - {{ item['contract_type'] }}</div><div class="small mt-2">Hết hạn: <strong>{{ item['end_date'] }}</strong></div></div>{% else %}<div class="text-muted-ui">Không có hợp đồng nào cần cảnh báo.</div>{% endfor %}</div></div>
        <div class="col-xl-5"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h4 class="fw-bold mb-0">Nhân viên sắp sinh nhật trong tháng</h4><span class="badge badge-soft">{{ stats['birthdays_this_month'] }} người</span></div>{% for item in birthdays_this_month %}<div class="quick-action mb-3"><div class="fw-semibold">{{ item['full_name'] }}</div><div class="small text-muted-ui">{{ item['employee_code'] }}{% if item['department_name'] %} - {{ item['department_name'] }}{% endif %}</div><div class="small mt-2">Ngày sinh: <strong>{{ item['birth_date'][8:10] }}/{{ item['birth_date'][5:7] }}</strong></div></div>{% else %}<div class="text-muted-ui">Không có sinh nhật nào trong tháng này.</div>{% endfor %}</div></div>
        <div class="col-12"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h4 class="fw-bold mb-0">Thống kê lương 6 tháng</h4><a class="btn btn-sm btn-outline-success rounded-4" href="{{ url_for('reports_page') }}">Báo cáo</a></div><canvas id="payrollChart" height="90"></canvas></div></div>
    </div>
    """
    extra_js = f"""
    new Chart(document.getElementById('deptChart'),{{type:'bar',data:{{labels:{[row['name'] for row in dept_chart]},datasets:[{{label:'Nhân viên',data:{[row['c'] for row in dept_chart]},backgroundColor:'#38bdf8'}}]}}}});
    new Chart(document.getElementById('leaveChart'),{{type:'doughnut',data:{{labels:{[row['status'] for row in leave_chart]},datasets:[{{data:{[row['c'] for row in leave_chart]},backgroundColor:['#38bdf8','#22c55e','#ef4444','#f59e0b']}}]}}}});
    new Chart(document.getElementById('payrollChart'),{{type:'line',data:{{labels:{[row['pay_month'] for row in payroll_chart][::-1]},datasets:[{{label:'Tổng lương',data:{[row['total'] for row in payroll_chart][::-1]},borderColor:'#8b5cf6',backgroundColor:'rgba(139,92,246,.18)',fill:true,tension:.35}}]}}}});
    """
    return render_page("Bảng điều khiển", body, extra_js=extra_js, stats=stats, recent_employees=recent_employees, expiring_contracts=expiring_contracts, birthdays_this_month=birthdays_this_month)


def employee_form_template(action_url: str, employee=None):
    body = """
    <div class="row justify-content-center">
        <div class="col-xl-10">
            <div class="form-card p-4">
                <div class="d-flex justify-content-between align-items-center mb-4">
                    <h2 class="fw-bold mb-0">{{ page_title }}</h2>
                    <a class="btn btn-outline-secondary rounded-4" href="{{ url_for('employees') }}">Quay lại</a>
                </div>
                <form method="post" class="row g-3">
                    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                    <div class="col-md-3"><label class="form-label">Mã nhân viên</label><input class="form-control rounded-4" name="employee_code" value="{{ employee['employee_code'] if employee else '' }}" required></div>
                    <div class="col-md-5"><label class="form-label">Họ và tên</label><input class="form-control rounded-4" name="full_name" value="{{ employee['full_name'] if employee else '' }}" required></div>
                    <div class="col-md-4"><label class="form-label">Thư điện tử</label><input type="email" class="form-control rounded-4" name="email" value="{{ employee['email'] if employee else '' }}" required></div>
                    <div class="col-md-3"><label class="form-label">Điện thoại</label><input class="form-control rounded-4" name="phone" value="{{ employee['phone'] if employee else '' }}"></div>
                    <div class="col-md-2"><label class="form-label">Giới tính</label><select class="form-select rounded-4" name="gender"><option value="Nam" {{ 'selected' if employee and employee['gender']=='Nam' else '' }}>Nam</option><option value="Nữ" {{ 'selected' if employee and employee['gender']=='Nữ' else '' }}>Nữ</option></select></div>
                    <div class="col-md-3"><label class="form-label">Ngày sinh</label><input type="date" class="form-control rounded-4" name="birth_date" value="{{ employee['birth_date'] if employee else '' }}"></div>
                    <div class="col-md-4"><label class="form-label">Ảnh URL</label><input class="form-control rounded-4" name="image_url" value="{{ employee['image_url'] if employee else '' }}"></div>
                    <div class="col-md-4"><label class="form-label">Phòng ban</label><select class="form-select rounded-4" name="department_id">{% for item in departments %}<option value="{{ item['id'] }}" {{ 'selected' if employee and employee['department_id']==item['id'] else '' }}>{{ item['name'] }}</option>{% endfor %}</select></div>
                    <div class="col-md-4"><label class="form-label">Chức vụ</label><select class="form-select rounded-4" name="position_id">{% for item in positions %}<option value="{{ item['id'] }}" {{ 'selected' if employee and employee['position_id']==item['id'] else '' }}>{{ item['title'] }}</option>{% endfor %}</select></div>
                    <div class="col-md-4"><label class="form-label">Ngày vào làm</label><input type="date" class="form-control rounded-4" name="hire_date" value="{{ employee['hire_date'] if employee else today }}"></div>
                    <div class="col-md-3"><label class="form-label">Lương cơ bản</label><input class="form-control rounded-4" name="basic_salary" value="{{ employee['basic_salary'] if employee else '' }}"></div>
                    <div class="col-md-3"><label class="form-label">Phụ cấp</label><input class="form-control rounded-4" name="allowance" value="{{ employee['allowance'] if employee else '' }}"></div>
                    <div class="col-md-3"><label class="form-label">Tài khoản ngân hàng</label><input class="form-control rounded-4" name="bank_account" value="{{ employee['bank_account'] if employee else '' }}"></div>
                    <div class="col-md-3"><label class="form-label">Trạng thái</label><select class="form-select rounded-4" name="status"><option value="Đang làm việc">Đang làm việc</option><option value="Thử việc">Thử việc</option><option value="Tạm nghỉ">Tạm nghỉ</option></select></div>
                    <div class="col-12"><label class="form-label">Địa chỉ</label><textarea class="form-control rounded-4" name="address" rows="2">{{ employee['address'] if employee else '' }}</textarea></div>
                    <div class="col-12"><label class="form-label">Ghi chú</label><textarea class="form-control rounded-4" name="notes" rows="3">{{ employee['notes'] if employee else '' }}</textarea></div>
                    <div class="col-12 d-grid"><button class="btn btn-info rounded-4">{{ submit_label }}</button></div>
                </form>
            </div>
        </div>
    </div>
    """
    return render_page(
        "Nhân viên",
        body,
        page_title="Cập nhật nhân viên" if employee else "Thêm nhân viên",
        submit_label="Lưu thay đổi" if employee else "Tạo nhân viên",
        employee=employee,
        departments=department_options(),
        positions=position_options(),
    )


@app.route("/employees")
@login_required
def employees():
    q = request.args.get("q", "").strip()
    page = max(safe_int(request.args.get("page", 1), 1), 1)
    per_page = 8
    where = ""
    params = []
    if q:
        where = "WHERE e.full_name LIKE ? OR e.employee_code LIKE ? OR e.email LIKE ?"
        keyword = f"%{q}%"
        params.extend([keyword, keyword, keyword])
    total_items = query_one(f"SELECT COUNT(*) AS c FROM employees e {where}", tuple(params))["c"]
    total_pages, page = pagination_meta(total_items, page, per_page)
    offset = (page - 1) * per_page
    items = query_all(
        f"""
        SELECT e.*, d.name AS department_name, p.title AS position_title
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN positions p ON p.id = e.position_id
        {where}
        ORDER BY e.id DESC
        LIMIT ? OFFSET ?
        """,
        tuple(params + [per_page, offset]),
    )
    body = """
    <div class="d-flex flex-column flex-lg-row justify-content-between align-items-lg-center gap-3 mb-4">
        <div><h2 class="fw-bold mb-1">Quản lý nhân viên</h2><div class="text-muted-ui">Thêm, sửa, xóa, tìm kiếm và xem chi tiết nhân viên</div></div>
        <div class="d-flex gap-2 flex-wrap"><a class="btn btn-info rounded-4" href="{{ url_for('employee_create') }}"><i class="fa-solid fa-plus me-2"></i>Thêm nhân viên</a><a class="btn btn-outline-success rounded-4" href="{{ url_for('export_employees_csv') }}"><i class="fa-solid fa-file-csv me-2"></i>Tệp CSV</a></div>
    </div>
    <div class="table-card p-4">
        <div class="row g-3 align-items-center mb-3">
            <div class="col-lg-5"><form method="get"><div class="input-group"><span class="input-group-text"><i class="fa-solid fa-magnifying-glass"></i></span><input class="form-control rounded-end-4" name="q" value="{{ request.args.get('q','') }}" placeholder="Tìm theo tên, mã nhân viên, thư điện tử"></div></form></div>
            <div class="col-lg-3 ms-lg-auto"><input class="form-control table-search-input" data-target="#employeeTable" placeholder="Lọc nhanh trên bảng"></div>
        </div>
        <div class="table-responsive">
            <table class="table align-middle" id="employeeTable">
                <thead><tr><th>Nhân viên</th><th>Phòng ban</th><th>Chức vụ</th><th>Lương</th><th>Trạng thái</th><th></th></tr></thead>
                <tbody>
                    {% for item in items %}
                    <tr>
                        <td><div class="d-flex align-items-center gap-3"><img src="{{ item['image_url'] }}" class="employee-avatar"><div><div class="fw-semibold">{{ item['full_name'] }}</div><div class="small text-muted-ui">{{ item['employee_code'] }} - {{ item['email'] }}</div></div></div></td>
                        <td>{{ item['department_name'] or '-' }}</td>
                        <td>{{ item['position_title'] or '-' }}</td>
                        <td>{{ item['basic_salary']|money }}</td>
                        <td><span class="badge text-bg-secondary">{{ item['status'] }}</span></td>
                        <td class="text-end"><div class="btn-group"><a class="btn btn-sm btn-outline-info" href="{{ url_for('employee_detail', employee_id=item['id']) }}">Chi tiết</a><a class="btn btn-sm btn-outline-warning" href="{{ url_for('employee_edit', employee_id=item['id']) }}">Sửa</a></div></td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
        <nav class="mt-3"><ul class="pagination justify-content-center mb-0">{% for p in range(1, total_pages + 1) %}<li class="page-item {{ 'active' if p == page else '' }}"><a class="page-link" href="{{ url_for('employees', q=request.args.get('q',''), page=p) }}">{{ p }}</a></li>{% endfor %}</ul></nav>
    </div>
    """
    return render_page("Nhân viên", body, items=items, total_pages=total_pages, page=page)


@app.route("/employees/create", methods=["GET", "POST"])
@login_required
def employee_create():
    if request.method == "POST":
        execute(
            """
            INSERT INTO employees (
                employee_code, full_name, email, phone, gender, birth_date, department_id, position_id,
                hire_date, basic_salary, allowance, bank_account, address, image_url, status, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request.form.get("employee_code", "").strip(),
                request.form.get("full_name", "").strip(),
                request.form.get("email", "").strip().lower(),
                request.form.get("phone", "").strip(),
                request.form.get("gender", "").strip(),
                request.form.get("birth_date", "").strip(),
                safe_int(request.form.get("department_id"), 0),
                safe_int(request.form.get("position_id"), 0),
                request.form.get("hire_date", "").strip(),
                safe_float(request.form.get("basic_salary"), 0),
                safe_float(request.form.get("allowance"), 0),
                request.form.get("bank_account", "").strip(),
                request.form.get("address", "").strip(),
                request.form.get("image_url", "").strip() or "https://i.pravatar.cc/240",
                request.form.get("status", "").strip() or "Đang làm việc",
                request.form.get("notes", "").strip(),
                now_str(),
            ),
        )
        flash(("success", "Đã thêm nhân viên mới."))
        return redirect(url_for("employees"))
    return employee_form_template(url_for("employee_create"))


@app.route("/employees/<int:employee_id>")
@login_required
def employee_detail(employee_id):
    employee = employee_detail_row(employee_id)
    if not employee:
        abort(404)
    contracts = query_all("SELECT * FROM contracts WHERE employee_id = ? ORDER BY id DESC LIMIT 5", (employee_id,))
    attendance_rows = query_all("SELECT * FROM attendance WHERE employee_id = ? ORDER BY attendance_date DESC, id DESC LIMIT 10", (employee_id,))
    payroll_rows = query_all("SELECT * FROM payroll WHERE employee_id = ? ORDER BY pay_month DESC LIMIT 6", (employee_id,))
    leave_rows = query_all("SELECT * FROM leave_requests WHERE employee_id = ? ORDER BY id DESC LIMIT 6", (employee_id,))
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="table-card p-4 text-center"><img src="{{ employee['image_url'] }}" class="employee-avatar-lg mb-3"><h2 class="fw-bold mb-1">{{ employee['full_name'] }}</h2><div class="text-muted-ui mb-3">{{ employee['employee_code'] }} - {{ employee['status'] }}</div><div class="text-start small"><div class="mb-2"><strong>Thư điện tử:</strong> {{ employee['email'] }}</div><div class="mb-2"><strong>Điện thoại:</strong> {{ employee['phone'] }}</div><div class="mb-2"><strong>Phòng ban:</strong> {{ employee['department_name'] or '-' }}</div><div class="mb-2"><strong>Chức vụ:</strong> {{ employee['position_title'] or '-' }}</div><div class="mb-2"><strong>Ngày vào làm:</strong> {{ employee['hire_date'] }}</div><div class="mb-2"><strong>Lương:</strong> {{ employee['basic_salary']|money }}</div><div class="mb-2"><strong>Phụ cấp:</strong> {{ employee['allowance']|money }}</div><div><strong>Địa chỉ:</strong> {{ employee['address'] }}</div></div><div class="d-grid gap-2 mt-4"><a class="btn btn-warning rounded-4" href="{{ url_for('employee_edit', employee_id=employee['id']) }}">Sửa nhân viên</a><form method="post" action="{{ url_for('employee_delete', employee_id=employee['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-outline-danger rounded-4 w-100">Xóa nhân viên</button></form></div></div></div>
        <div class="col-lg-8">
            <div class="table-card p-4 mb-4"><h4 class="fw-bold mb-3">Lịch sử chấm công</h4><div class="table-responsive"><table class="table mb-0"><thead><tr><th>Ngày</th><th>Vào ca</th><th>Ra ca</th><th>Giờ công</th></tr></thead><tbody>{% for item in attendance_rows %}<tr><td>{{ item['attendance_date'] }}</td><td>{{ item['check_in'] or '-' }}</td><td>{{ item['check_out'] or '-' }}</td><td>{{ item['work_hours'] }}</td></tr>{% else %}<tr><td colspan="4" class="text-center text-muted-ui">Không có dữ liệu</td></tr>{% endfor %}</tbody></table></div></div>
            <div class="row g-4">
                <div class="col-md-6"><div class="table-card p-4 h-100"><h4 class="fw-bold mb-3">Hợp đồng</h4>{% for item in contracts %}<div class="quick-action mb-3"><div class="fw-semibold">{{ item['contract_code'] }}</div><div class="small text-muted-ui">{{ item['contract_type'] }}</div><div class="small">Từ {{ item['start_date'] }} đến {{ item['end_date'] }}</div></div>{% else %}<div class="text-muted-ui">Chưa có hợp đồng.</div>{% endfor %}</div></div>
                <div class="col-md-6"><div class="table-card p-4 h-100"><h4 class="fw-bold mb-3">Nghỉ phép và lương</h4>{% for item in leave_rows %}<div class="quick-action mb-3"><div class="fw-semibold">{{ item['leave_type'] }}</div><div class="small text-muted-ui">{{ item['start_date'] }} - {{ item['end_date'] }}</div><div class="small">Trạng thái: {{ item['status'] }}</div></div>{% endfor %}{% for item in payroll_rows[:2] %}<div class="quick-action mb-3"><div class="fw-semibold">Lương {{ item['pay_month'] }}</div><div class="small">Thực lĩnh: {{ item['net_salary']|money }}</div></div>{% endfor %}</div></div>
            </div>
        </div>
    </div>
    """
    return render_page("Chi tiết nhân viên", body, employee=employee, contracts=contracts, attendance_rows=attendance_rows, payroll_rows=payroll_rows, leave_rows=leave_rows)


@app.route("/employees/<int:employee_id>/edit", methods=["GET", "POST"])
@login_required
def employee_edit(employee_id):
    employee = employee_detail_row(employee_id)
    if not employee:
        abort(404)
    if request.method == "POST":
        execute(
            """
            UPDATE employees
            SET employee_code = ?, full_name = ?, email = ?, phone = ?, gender = ?, birth_date = ?, department_id = ?,
                position_id = ?, hire_date = ?, basic_salary = ?, allowance = ?, bank_account = ?, address = ?,
                image_url = ?, status = ?, notes = ?
            WHERE id = ?
            """,
            (
                request.form.get("employee_code", "").strip(),
                request.form.get("full_name", "").strip(),
                request.form.get("email", "").strip().lower(),
                request.form.get("phone", "").strip(),
                request.form.get("gender", "").strip(),
                request.form.get("birth_date", "").strip(),
                safe_int(request.form.get("department_id"), 0),
                safe_int(request.form.get("position_id"), 0),
                request.form.get("hire_date", "").strip(),
                safe_float(request.form.get("basic_salary"), 0),
                safe_float(request.form.get("allowance"), 0),
                request.form.get("bank_account", "").strip(),
                request.form.get("address", "").strip(),
                request.form.get("image_url", "").strip() or "https://i.pravatar.cc/240",
                request.form.get("status", "").strip(),
                request.form.get("notes", "").strip(),
                employee_id,
            ),
        )
        flash(("success", "Đã cập nhật nhân viên."))
        return redirect(url_for("employee_detail", employee_id=employee_id))
    return employee_form_template(url_for("employee_edit", employee_id=employee_id), employee=employee)


@app.route("/employees/<int:employee_id>/delete", methods=["POST"])
@login_required
def employee_delete(employee_id):
    execute("DELETE FROM employees WHERE id = ?", (employee_id,))
    flash(("success", "Đã xóa nhân viên."))
    return redirect(url_for("employees"))


@app.route("/departments", methods=["GET", "POST"])
@login_required
def departments():
    if request.method == "POST":
        execute(
            "INSERT INTO departments (name, code, description, created_at) VALUES (?, ?, ?, ?)",
            (request.form.get("name", "").strip(), request.form.get("code", "").strip(), request.form.get("description", "").strip(), now_str()),
        )
        flash(("success", "Đã thêm phòng ban."))
        return redirect(url_for("departments"))
    rows = query_all("SELECT d.*, COUNT(e.id) AS employee_count FROM departments d LEFT JOIN employees e ON e.department_id = d.id GROUP BY d.id ORDER BY d.id DESC")
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Thêm phòng ban</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><input class="form-control rounded-4" name="name" placeholder="Tên phòng ban" required></div><div class="col-12"><input class="form-control rounded-4" name="code" placeholder="Mã phòng ban" required></div><div class="col-12"><textarea class="form-control rounded-4" name="description" rows="4" placeholder="Mô tả"></textarea></div><div class="col-12 d-grid"><button class="btn btn-info rounded-4">Thêm phòng ban</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><h3 class="fw-bold mb-3">Danh sách phòng ban</h3><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Tên phòng ban</th><th>Mã</th><th>Số nhân viên</th><th></th></tr></thead><tbody>{% for item in rows %}<tr><td>{{ item['name'] }}</td><td>{{ item['code'] }}</td><td>{{ item['employee_count'] }}</td><td class="text-end"><div class="btn-group"><a class="btn btn-sm btn-outline-warning" href="{{ url_for('department_edit', department_id=item['id']) }}">Sửa</a><form method="post" action="{{ url_for('department_delete', department_id=item['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-danger">Xóa</button></form></div></td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Phòng ban", body, rows=rows)


@app.route("/departments/<int:department_id>/edit", methods=["GET", "POST"])
@login_required
def department_edit(department_id):
    row = query_one("SELECT * FROM departments WHERE id = ?", (department_id,))
    if not row:
        abort(404)
    if request.method == "POST":
        execute("UPDATE departments SET name = ?, code = ?, description = ? WHERE id = ?", (request.form.get("name", "").strip(), request.form.get("code", "").strip(), request.form.get("description", "").strip(), department_id))
        flash(("success", "Đã cập nhật phòng ban."))
        return redirect(url_for("departments"))
    body = """
    <div class="row justify-content-center"><div class="col-lg-6"><div class="form-card p-4"><h3 class="fw-bold mb-3">Sửa phòng ban</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><input class="form-control rounded-4" name="name" value="{{ row['name'] }}" required></div><div class="col-12"><input class="form-control rounded-4" name="code" value="{{ row['code'] }}" required></div><div class="col-12"><textarea class="form-control rounded-4" name="description" rows="4">{{ row['description'] }}</textarea></div><div class="col-12 d-grid"><button class="btn btn-warning rounded-4">Lưu thay đổi</button></div></form></div></div></div>
    """
    return render_page("Sửa phòng ban", body, row=row)


@app.route("/departments/<int:department_id>/delete", methods=["POST"])
@login_required
def department_delete(department_id):
    execute("DELETE FROM departments WHERE id = ?", (department_id,))
    flash(("success", "Đã xóa phòng ban."))
    return redirect(url_for("departments"))


@app.route("/positions", methods=["GET", "POST"])
@login_required
def positions():
    if request.method == "POST":
        execute(
            "INSERT INTO positions (department_id, title, job_level, base_salary, allowance, description, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (safe_int(request.form.get("department_id"), 0), request.form.get("title", "").strip(), request.form.get("job_level", "").strip(), safe_float(request.form.get("base_salary"), 0), safe_float(request.form.get("allowance"), 0), request.form.get("description", "").strip(), now_str()),
        )
        flash(("success", "Đã thêm chức vụ."))
        return redirect(url_for("positions"))
    rows = position_options()
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Thêm chức vụ</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="department_id">{% for item in departments %}<option value="{{ item['id'] }}">{{ item['name'] }}</option>{% endfor %}</select></div><div class="col-12"><input class="form-control rounded-4" name="title" placeholder="Tên chức vụ" required></div><div class="col-12"><input class="form-control rounded-4" name="job_level" placeholder="Cấp độ"></div><div class="col-6"><input class="form-control rounded-4" name="base_salary" placeholder="Lương cơ bản"></div><div class="col-6"><input class="form-control rounded-4" name="allowance" placeholder="Phụ cấp"></div><div class="col-12"><textarea class="form-control rounded-4" name="description" rows="3" placeholder="Mô tả"></textarea></div><div class="col-12 d-grid"><button class="btn btn-info rounded-4">Thêm chức vụ</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><h3 class="fw-bold mb-3">Danh sách chức vụ</h3><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Chức vụ</th><th>Phòng ban</th><th>Lương cơ bản</th><th></th></tr></thead><tbody>{% for item in rows %}<tr><td><div class="fw-semibold">{{ item['title'] }}</div><div class="small text-muted-ui">{{ item['job_level'] }}</div></td><td>{{ item['department_name'] or '-' }}</td><td>{{ item['base_salary']|money }}</td><td class="text-end"><div class="btn-group"><a class="btn btn-sm btn-outline-warning" href="{{ url_for('position_edit', position_id=item['id']) }}">Sửa</a><form method="post" action="{{ url_for('position_delete', position_id=item['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-danger">Xóa</button></form></div></td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Chức vụ", body, rows=rows, departments=department_options())


@app.route("/positions/<int:position_id>/edit", methods=["GET", "POST"])
@login_required
def position_edit(position_id):
    row = query_one("SELECT * FROM positions WHERE id = ?", (position_id,))
    if not row:
        abort(404)
    if request.method == "POST":
        execute("UPDATE positions SET department_id = ?, title = ?, job_level = ?, base_salary = ?, allowance = ?, description = ? WHERE id = ?", (safe_int(request.form.get("department_id"), 0), request.form.get("title", "").strip(), request.form.get("job_level", "").strip(), safe_float(request.form.get("base_salary"), 0), safe_float(request.form.get("allowance"), 0), request.form.get("description", "").strip(), position_id))
        flash(("success", "Đã cập nhật chức vụ."))
        return redirect(url_for("positions"))
    body = """
    <div class="row justify-content-center"><div class="col-lg-7"><div class="form-card p-4"><h3 class="fw-bold mb-3">Sửa chức vụ</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="department_id">{% for item in departments %}<option value="{{ item['id'] }}" {{ 'selected' if row['department_id']==item['id'] else '' }}>{{ item['name'] }}</option>{% endfor %}</select></div><div class="col-12"><input class="form-control rounded-4" name="title" value="{{ row['title'] }}" required></div><div class="col-md-4"><input class="form-control rounded-4" name="job_level" value="{{ row['job_level'] }}"></div><div class="col-md-4"><input class="form-control rounded-4" name="base_salary" value="{{ row['base_salary'] }}"></div><div class="col-md-4"><input class="form-control rounded-4" name="allowance" value="{{ row['allowance'] }}"></div><div class="col-12"><textarea class="form-control rounded-4" name="description" rows="4">{{ row['description'] }}</textarea></div><div class="col-12 d-grid"><button class="btn btn-warning rounded-4">Lưu thay đổi</button></div></form></div></div></div>
    """
    return render_page("Sửa chức vụ", body, row=row, departments=department_options())


@app.route("/positions/<int:position_id>/delete", methods=["POST"])
@login_required
def position_delete(position_id):
    execute("DELETE FROM positions WHERE id = ?", (position_id,))
    flash(("success", "Đã xóa chức vụ."))
    return redirect(url_for("positions"))


@app.route("/attendance", methods=["GET", "POST"])
@login_required
def attendance_page():
    if request.method == "POST":
        employee_id = safe_int(request.form.get("employee_id"), 0)
        action = request.form.get("action_type", "checkin")
        attendance_date = request.form.get("attendance_date", today_str())
        note = request.form.get("note", "").strip()
        row = query_one("SELECT * FROM attendance WHERE employee_id = ? AND attendance_date = ? ORDER BY id DESC LIMIT 1", (employee_id, attendance_date))
        timestamp = now_str()
        if action == "checkin":
            if row and row["check_in"]:
                flash(("warning", "Nhân viên đã vào ca trong ngày."))
            else:
                execute("INSERT INTO attendance (employee_id, attendance_date, check_in, check_out, work_hours, note, status, created_at) VALUES (?, ?, ?, NULL, 0, ?, 'Đi làm', ?)", (employee_id, attendance_date, timestamp, note, now_str()))
                flash(("success", "Vào ca thành công."))
        else:
            if not row or not row["check_in"]:
                flash(("danger", "Nhân viên chưa vào ca."))
            else:
                hours = round((datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S") - datetime.strptime(row["check_in"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600, 2)
                execute("UPDATE attendance SET check_out = ?, work_hours = ?, note = ? WHERE id = ?", (timestamp, max(hours, 0), note or row["note"], row["id"]))
                flash(("success", "Ra ca thành công."))
        return redirect(url_for("attendance_page"))
    rows = query_all("SELECT a.*, e.full_name, e.employee_code FROM attendance a JOIN employees e ON e.id = a.employee_id ORDER BY a.attendance_date DESC, a.id DESC LIMIT 100")
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Chấm công</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="employee_id">{% for item in employees_opt %}<option value="{{ item['id'] }}">{{ item['full_name'] }} - {{ item['employee_code'] }}</option>{% endfor %}</select></div><div class="col-12"><input type="date" class="form-control rounded-4" name="attendance_date" value="{{ today }}"></div><div class="col-12"><textarea class="form-control rounded-4" name="note" rows="3" placeholder="Ghi chú"></textarea></div><div class="col-6 d-grid"><button class="btn btn-success rounded-4" name="action_type" value="checkin">Vào ca</button></div><div class="col-6 d-grid"><button class="btn btn-warning rounded-4" name="action_type" value="checkout">Ra ca</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Lịch sử chấm công</h3><input class="form-control table-search-input" data-target="#attendanceTable" style="max-width:260px" placeholder="Lọc nhanh"></div><div class="table-responsive"><table class="table align-middle" id="attendanceTable"><thead><tr><th>Nhân viên</th><th>Ngày</th><th>Vào ca</th><th>Ra ca</th><th>Giờ công</th></tr></thead><tbody>{% for item in rows %}<tr><td>{{ item['full_name'] }}</td><td>{{ item['attendance_date'] }}</td><td>{{ item['check_in'] or '-' }}</td><td>{{ item['check_out'] or '-' }}</td><td>{{ item['work_hours'] }}</td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Chấm công", body, rows=rows, employees_opt=employee_options())


@app.route("/leaves", methods=["GET", "POST"])
@login_required
def leave_requests_page():
    if request.method == "POST":
        start_date = request.form.get("start_date", "").strip()
        end_date = request.form.get("end_date", "").strip()
        execute(
            "INSERT INTO leave_requests (employee_id, leave_type, start_date, end_date, days, reason, status, approved_by, approved_at, created_at) VALUES (?, ?, ?, ?, ?, ?, 'Chờ duyệt', NULL, NULL, ?)",
            (safe_int(request.form.get("employee_id"), 0), request.form.get("leave_type", "").strip(), start_date, end_date, days_between(start_date, end_date), request.form.get("reason", "").strip(), now_str()),
        )
        flash(("success", "Đã tạo đơn nghỉ phép."))
        return redirect(url_for("leave_requests_page"))
    rows = query_all("SELECT l.*, e.full_name, e.employee_code FROM leave_requests l JOIN employees e ON e.id = l.employee_id ORDER BY l.id DESC")
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Tạo đơn nghỉ phép</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="employee_id">{% for item in employees_opt %}<option value="{{ item['id'] }}">{{ item['full_name'] }} - {{ item['employee_code'] }}</option>{% endfor %}</select></div><div class="col-12"><select class="form-select rounded-4" name="leave_type"><option>Nghỉ phép</option><option>Nghỉ ốm</option><option>Công tác</option><option>Thai sản</option></select></div><div class="col-6"><input type="date" class="form-control rounded-4" name="start_date" value="{{ today }}"></div><div class="col-6"><input type="date" class="form-control rounded-4" name="end_date" value="{{ today }}"></div><div class="col-12"><textarea class="form-control rounded-4" name="reason" rows="4" placeholder="Lý do nghỉ phép"></textarea></div><div class="col-12 d-grid"><button class="btn btn-info rounded-4">Gửi đơn</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><h3 class="fw-bold mb-3">Danh sách đơn nghỉ phép</h3><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Nhân viên</th><th>Loại</th><th>Thời gian</th><th>Số ngày</th><th>Trạng thái</th><th></th></tr></thead><tbody>{% for item in rows %}<tr><td>{{ item['full_name'] }}</td><td>{{ item['leave_type'] }}</td><td>{{ item['start_date'] }} - {{ item['end_date'] }}</td><td>{{ item['days'] }}</td><td><span class="badge text-bg-secondary">{{ item['status'] }}</span></td><td class="text-end"><div class="btn-group"><form method="post" action="{{ url_for('leave_approve', leave_id=item['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-success">Duyệt</button></form><form method="post" action="{{ url_for('leave_reject', leave_id=item['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-danger">Từ chối</button></form></div></td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Nghỉ phép", body, rows=rows, employees_opt=employee_options())


@app.route("/leaves/<int:leave_id>/approve", methods=["POST"])
@login_required
def leave_approve(leave_id):
    execute("UPDATE leave_requests SET status = 'Đã duyệt', approved_by = ?, approved_at = ? WHERE id = ?", (g.admin["full_name"], now_str(), leave_id))
    flash(("success", "Đã duyệt đơn nghỉ phép."))
    return redirect(url_for("leave_requests_page"))


@app.route("/leaves/<int:leave_id>/reject", methods=["POST"])
@login_required
def leave_reject(leave_id):
    execute("UPDATE leave_requests SET status = 'Từ chối', approved_by = ?, approved_at = ? WHERE id = ?", (g.admin["full_name"], now_str(), leave_id))
    flash(("warning", "Đã từ chối đơn nghỉ phép."))
    return redirect(url_for("leave_requests_page"))


def calculate_payroll_for_month(pay_month: str):
    employees = query_all("SELECT e.*, p.base_salary AS pos_salary, p.allowance AS pos_allowance FROM employees e LEFT JOIN positions p ON p.id = e.position_id ORDER BY e.id")
    for employee in employees:
        attendance_count = query_one("SELECT COUNT(*) AS c FROM attendance WHERE employee_id = ? AND substr(attendance_date,1,7) = ?", (employee["id"], pay_month))["c"]
        leave_days = query_one("SELECT COALESCE(SUM(days),0) AS d FROM leave_requests WHERE employee_id = ? AND status = 'Đã duyệt' AND substr(start_date,1,7) = ?", (employee["id"], pay_month))["d"]
        base_salary = max(float(employee["basic_salary"] or employee["pos_salary"] or 0) * min(attendance_count, 26) / 26, 0)
        allowance = float(employee["allowance"] or employee["pos_allowance"] or 0)
        bonus = 800000 if attendance_count >= 20 else 300000
        overtime = max(attendance_count - 26, 0) * 120000
        deduction = safe_int(leave_days, 0) * 100000
        net_salary = base_salary + allowance + bonus + overtime - deduction
        execute(
            """
            INSERT INTO payroll (employee_id, pay_month, basic_salary, allowance, bonus, deduction, overtime_amount, net_salary, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Tạm tính', ?)
            ON CONFLICT(employee_id, pay_month) DO UPDATE SET
            basic_salary=excluded.basic_salary, allowance=excluded.allowance, bonus=excluded.bonus,
            deduction=excluded.deduction, overtime_amount=excluded.overtime_amount, net_salary=excluded.net_salary
            """,
            (employee["id"], pay_month, base_salary, allowance, bonus, deduction, overtime, net_salary, now_str()),
        )


@app.route("/payroll", methods=["GET", "POST"])
@login_required
def payroll_page():
    if request.method == "POST":
        calculate_payroll_for_month(request.form.get("pay_month", datetime.now().strftime("%Y-%m")).strip())
        flash(("success", "Đã tính lương cho tháng được chọn."))
        return redirect(url_for("payroll_page", month=request.form.get("pay_month", datetime.now().strftime("%Y-%m")).strip()))
    pay_month = request.args.get("month", datetime.now().strftime("%Y-%m")).strip()
    rows = query_all("SELECT p.*, e.full_name, e.employee_code FROM payroll p JOIN employees e ON e.id = p.employee_id WHERE p.pay_month = ? ORDER BY p.net_salary DESC", (pay_month,))
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Tính lương</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><label class="form-label">Tháng tính lương</label><input type="month" class="form-control rounded-4" name="pay_month" value="{{ pay_month }}"></div><div class="col-12 d-grid"><button class="btn btn-success rounded-4">Tính lương tự động</button></div></form><div class="alert alert-info rounded-4 border-0 mt-4 mb-0">Công thức mẫu: Lương theo công + phụ cấp + thưởng + tăng ca - khấu trừ.</div></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Bảng lương {{ pay_month }}</h3><a class="btn btn-outline-success rounded-4" href="{{ url_for('export_payroll_csv', month=pay_month) }}">Tải tệp CSV</a></div><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Nhân viên</th><th>Lương cơ bản</th><th>Thưởng</th><th>Phụ cấp</th><th>Khấu trừ</th><th>Thực lĩnh</th></tr></thead><tbody>{% for item in rows %}<tr><td>{{ item['full_name'] }}</td><td>{{ item['basic_salary']|money }}</td><td>{{ item['bonus']|money }}</td><td>{{ item['allowance']|money }}</td><td>{{ item['deduction']|money }}</td><td class="fw-semibold text-info">{{ item['net_salary']|money }}</td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Bảng lương", body, rows=rows, pay_month=pay_month)


@app.route("/contracts", methods=["GET", "POST"])
@login_required
def contracts_page():
    if request.method == "POST":
        execute("INSERT INTO contracts (employee_id, contract_code, contract_type, start_date, end_date, salary, terms, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (safe_int(request.form.get("employee_id"), 0), request.form.get("contract_code", "").strip(), request.form.get("contract_type", "").strip(), request.form.get("start_date", "").strip(), request.form.get("end_date", "").strip(), safe_float(request.form.get("salary"), 0), request.form.get("terms", "").strip(), request.form.get("status", "").strip() or "Hiệu lực", now_str(), now_str()))
        flash(("success", "Đã tạo hợp đồng lao động."))
        return redirect(url_for("contracts_page"))
    rows = query_all("SELECT c.*, e.full_name, e.employee_code FROM contracts c JOIN employees e ON e.id = c.employee_id ORDER BY c.end_date ASC")
    warning_date = (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Thêm hợp đồng</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="employee_id">{% for item in employees_opt %}<option value="{{ item['id'] }}">{{ item['full_name'] }} - {{ item['employee_code'] }}</option>{% endfor %}</select></div><div class="col-12"><input class="form-control rounded-4" name="contract_code" placeholder="Mã hợp đồng" required></div><div class="col-12"><select class="form-select rounded-4" name="contract_type"><option>Thử việc</option><option>Xác định thời hạn</option><option>Không xác định thời hạn</option></select></div><div class="col-6"><input type="date" class="form-control rounded-4" name="start_date" value="{{ today }}"></div><div class="col-6"><input type="date" class="form-control rounded-4" name="end_date" value="{{ today }}"></div><div class="col-12"><input class="form-control rounded-4" name="salary" placeholder="Mức lương hợp đồng"></div><div class="col-12"><textarea class="form-control rounded-4" name="terms" rows="3" placeholder="Điều khoản"></textarea></div><div class="col-12 d-grid"><button class="btn btn-info rounded-4">Lưu hợp đồng</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><h3 class="fw-bold mb-3">Danh sách hợp đồng</h3><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Nhân viên</th><th>Hợp đồng</th><th>Hiệu lực</th><th>Trạng thái</th><th></th></tr></thead><tbody>{% for item in rows %}<tr class="{{ 'table-warning' if item['end_date'] <= warning_date else '' }}"><td>{{ item['full_name'] }}</td><td><div class="fw-semibold">{{ item['contract_code'] }}</div><div class="small text-muted-ui">{{ item['contract_type'] }}</div></td><td>{{ item['start_date'] }} - {{ item['end_date'] }}</td><td>{{ item['status'] }}</td><td class="text-end"><div class="btn-group"><a class="btn btn-sm btn-outline-warning" href="{{ url_for('contract_edit', contract_id=item['id']) }}">Sửa</a><form method="post" action="{{ url_for('contract_renew', contract_id=item['id']) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-success">Gia hạn</button></form></div></td></tr>{% endfor %}</tbody></table></div></div></div>
    </div>
    """
    return render_page("Hợp đồng", body, rows=rows, employees_opt=employee_options(), warning_date=warning_date)


@app.route("/contracts/<int:contract_id>/edit", methods=["GET", "POST"])
@login_required
def contract_edit(contract_id):
    row = query_one("SELECT * FROM contracts WHERE id = ?", (contract_id,))
    if not row:
        abort(404)
    if request.method == "POST":
        execute("UPDATE contracts SET employee_id = ?, contract_code = ?, contract_type = ?, start_date = ?, end_date = ?, salary = ?, terms = ?, status = ?, updated_at = ? WHERE id = ?", (safe_int(request.form.get("employee_id"), 0), request.form.get("contract_code", "").strip(), request.form.get("contract_type", "").strip(), request.form.get("start_date", "").strip(), request.form.get("end_date", "").strip(), safe_float(request.form.get("salary"), 0), request.form.get("terms", "").strip(), request.form.get("status", "").strip(), now_str(), contract_id))
        flash(("success", "Đã cập nhật hợp đồng."))
        return redirect(url_for("contracts_page"))
    body = """
    <div class="row justify-content-center"><div class="col-lg-8"><div class="form-card p-4"><h3 class="fw-bold mb-3">Sửa hợp đồng</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><select class="form-select rounded-4" name="employee_id">{% for item in employees_opt %}<option value="{{ item['id'] }}" {{ 'selected' if row['employee_id']==item['id'] else '' }}>{{ item['full_name'] }} - {{ item['employee_code'] }}</option>{% endfor %}</select></div><div class="col-md-6"><input class="form-control rounded-4" name="contract_code" value="{{ row['contract_code'] }}"></div><div class="col-md-6"><input class="form-control rounded-4" name="contract_type" value="{{ row['contract_type'] }}"></div><div class="col-md-4"><input type="date" class="form-control rounded-4" name="start_date" value="{{ row['start_date'] }}"></div><div class="col-md-4"><input type="date" class="form-control rounded-4" name="end_date" value="{{ row['end_date'] }}"></div><div class="col-md-4"><input class="form-control rounded-4" name="salary" value="{{ row['salary'] }}"></div><div class="col-md-4"><input class="form-control rounded-4" name="status" value="{{ row['status'] }}"></div><div class="col-12"><textarea class="form-control rounded-4" name="terms" rows="4">{{ row['terms'] }}</textarea></div><div class="col-12 d-grid"><button class="btn btn-warning rounded-4">Lưu thay đổi</button></div></form></div></div></div>
    """
    return render_page("Sửa hợp đồng", body, row=row, employees_opt=employee_options())


@app.route("/contracts/<int:contract_id>/renew", methods=["POST"])
@login_required
def contract_renew(contract_id):
    row = query_one("SELECT * FROM contracts WHERE id = ?", (contract_id,))
    if not row:
        abort(404)
    end_date = parse_date(row["end_date"]) or datetime.now()
    new_end = (end_date + timedelta(days=365)).strftime("%Y-%m-%d")
    execute("UPDATE contracts SET end_date = ?, status = 'Đã gia hạn', updated_at = ? WHERE id = ?", (new_end, now_str(), contract_id))
    flash(("success", "Đã gia hạn hợp đồng thêm 12 tháng."))
    return redirect(url_for("contracts_page"))


@app.route("/notifications", methods=["GET", "POST"])
@login_required
def notifications_page():
    if request.method == "POST":
        execute("INSERT INTO notifications (title, message, level, is_active, created_at) VALUES (?, ?, ?, ?, ?)", (request.form.get("title", "").strip(), request.form.get("message", "").strip(), request.form.get("level", "info").strip(), 1 if request.form.get("is_active") else 0, now_str()))
        flash(("success", "Đã tạo thông báo nội bộ."))
        return redirect(url_for("notifications_page"))
    rows = query_all("SELECT * FROM notifications ORDER BY id DESC")
    body = """
    <div class="row g-4">
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Thêm thông báo</h3><form method="post" class="row g-3"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><div class="col-12"><input class="form-control rounded-4" name="title" placeholder="Tiêu đề" required></div><div class="col-12"><textarea class="form-control rounded-4" name="message" rows="4" placeholder="Nội dung"></textarea></div><div class="col-6"><select class="form-select rounded-4" name="level"><option value="info">Thông tin</option><option value="success">Thành công</option><option value="warning">Cảnh báo</option><option value="danger">Khẩn cấp</option></select></div><div class="col-6 d-flex align-items-center"><div class="form-check mt-2"><input class="form-check-input" type="checkbox" name="is_active" checked id="is_active"><label class="form-check-label" for="is_active">Kích hoạt</label></div></div><div class="col-12 d-grid"><button class="btn btn-info rounded-4">Lưu thông báo</button></div></form></div></div>
        <div class="col-lg-8"><div class="table-card p-4"><h3 class="fw-bold mb-3">Danh sách thông báo</h3>{% for item in rows %}<div class="quick-action mb-3"><div class="d-flex justify-content-between align-items-start gap-3"><div><div class="fw-semibold">{{ item['title'] }}</div><div class="small text-muted-ui mb-2">{{ item['created_at'][:16] }}</div><div>{{ item['message'] }}</div></div><div class="text-end"><span class="badge text-bg-{{ item['level'] }}">{{ {'info': 'Thông tin', 'success': 'Thành công', 'warning': 'Cảnh báo', 'danger': 'Khẩn cấp'}.get(item['level'], item['level']) }}</span><form method="post" action="{{ url_for('notification_delete', notification_id=item['id']) }}" class="mt-2"><input type="hidden" name="csrf_token" value="{{ csrf_token }}"><button class="btn btn-sm btn-outline-danger">Xóa</button></form></div></div></div>{% endfor %}</div></div>
    </div>
    """
    return render_page("Thông báo", body, rows=rows)


@app.route("/notifications/<int:notification_id>/delete", methods=["POST"])
@login_required
def notification_delete(notification_id):
    execute("DELETE FROM notifications WHERE id = ?", (notification_id,))
    flash(("success", "Đã xóa thông báo."))
    return redirect(url_for("notifications_page"))


@app.route("/reports")
@login_required
def reports_page():
    stats = dashboard_stats()
    top_paid = query_all("SELECT p.pay_month, e.full_name, p.net_salary FROM payroll p JOIN employees e ON e.id = p.employee_id ORDER BY p.net_salary DESC LIMIT 10")
    month_labels = recent_month_labels(6)
    first_month = month_labels[0]
    latest_pay_month = query_one("SELECT COALESCE(MAX(pay_month), ?) AS month_value FROM payroll", (datetime.now().strftime("%Y-%m"),))["month_value"]

    hires_by_month_rows = query_all(
        """
        SELECT substr(hire_date, 1, 7) AS month_label, COUNT(*) AS total_new
        FROM employees
        WHERE hire_date IS NOT NULL AND hire_date != '' AND substr(hire_date, 1, 7) BETWEEN ? AND ?
        GROUP BY substr(hire_date, 1, 7)
        """,
        (first_month, month_labels[-1]),
    )
    base_employee_total = query_one(
        "SELECT COUNT(*) AS c FROM employees WHERE hire_date IS NOT NULL AND hire_date != '' AND substr(hire_date, 1, 7) < ?",
        (first_month,),
    )["c"]
    hires_by_month_map = {row["month_label"]: row["total_new"] for row in hires_by_month_rows}
    employee_trend = []
    running_total = base_employee_total
    for month_label in month_labels:
        running_total += hires_by_month_map.get(month_label, 0)
        employee_trend.append(running_total)

    department_salary_rows = query_all(
        """
        SELECT
            d.name,
            COALESCE(SUM(p.basic_salary), 0) AS basic_total,
            COALESCE(SUM(p.allowance), 0) AS allowance_total,
            COALESCE(SUM(p.bonus), 0) AS bonus_total,
            COALESCE(SUM(p.overtime_amount), 0) AS overtime_total
        FROM departments d
        LEFT JOIN employees e ON e.department_id = d.id
        LEFT JOIN payroll p ON p.employee_id = e.id AND p.pay_month = ?
        GROUP BY d.id, d.name
        ORDER BY d.name
        """,
        (latest_pay_month,),
    )

    leave_month_rows = query_all(
        """
        SELECT
            substr(start_date, 1, 7) AS month_label,
            SUM(CASE WHEN status = 'Chờ duyệt' THEN 1 ELSE 0 END) AS cho_duyet,
            SUM(CASE WHEN status = 'Đã duyệt' THEN 1 ELSE 0 END) AS da_duyet,
            SUM(CASE WHEN status = 'Từ chối' THEN 1 ELSE 0 END) AS tu_choi
        FROM leave_requests
        WHERE start_date IS NOT NULL AND start_date != '' AND substr(start_date, 1, 7) BETWEEN ? AND ?
        GROUP BY substr(start_date, 1, 7)
        ORDER BY month_label
        """,
        (first_month, month_labels[-1]),
    )
    leave_month_map = {
        row["month_label"]: {
            "cho_duyet": row["cho_duyet"],
            "da_duyet": row["da_duyet"],
            "tu_choi": row["tu_choi"],
        }
        for row in leave_month_rows
    }
    leave_pending = [leave_month_map.get(month_label, {}).get("cho_duyet", 0) for month_label in month_labels]
    leave_approved = [leave_month_map.get(month_label, {}).get("da_duyet", 0) for month_label in month_labels]
    leave_rejected = [leave_month_map.get(month_label, {}).get("tu_choi", 0) for month_label in month_labels]

    age_buckets = {
        "Dưới 25": 0,
        "25-34": 0,
        "35-44": 0,
        "45 trở lên": 0,
    }
    tenure_buckets = {
        "Dưới 1 năm": 0,
        "1-3 năm": 0,
        "3-5 năm": 0,
        "Trên 5 năm": 0,
    }
    today = datetime.now()
    employee_dates = query_all("SELECT birth_date, hire_date FROM employees")
    for row in employee_dates:
        birth_date = parse_date(row["birth_date"])
        if birth_date:
            age = int((today - birth_date).days / 365.25)
            if age < 25:
                age_buckets["Dưới 25"] += 1
            elif age < 35:
                age_buckets["25-34"] += 1
            elif age < 45:
                age_buckets["35-44"] += 1
            else:
                age_buckets["45 trở lên"] += 1

        hire_date = parse_date(row["hire_date"])
        if hire_date:
            tenure_years = (today - hire_date).days / 365.25
            if tenure_years < 1:
                tenure_buckets["Dưới 1 năm"] += 1
            elif tenure_years < 3:
                tenure_buckets["1-3 năm"] += 1
            elif tenure_years < 5:
                tenure_buckets["3-5 năm"] += 1
            else:
                tenure_buckets["Trên 5 năm"] += 1

    body = """
    <div class="row g-4">
        <div class="col-lg-8"><div class="table-card p-4"><h2 class="fw-bold mb-4">Báo cáo tổng hợp</h2><div class="row g-3 mb-4"><div class="col-md-4"><div class="quick-action h-100"><div class="small text-muted-ui">Tổng nhân viên</div><div class="h3 fw-bold">{{ stats['total_employees'] }}</div></div></div><div class="col-md-4"><div class="quick-action h-100"><div class="small text-muted-ui">Tổng phòng ban</div><div class="h3 fw-bold">{{ stats['total_departments'] }}</div></div></div><div class="col-md-4"><div class="quick-action h-100"><div class="small text-muted-ui">Tổng lương</div><div class="h5 fw-bold">{{ stats['total_salary']|money }}</div></div></div></div><div class="table-responsive"><table class="table align-middle"><thead><tr><th>Kỳ lương</th><th>Nhân viên</th><th>Thực lĩnh</th></tr></thead><tbody>{% for item in top_paid %}<tr><td>{{ item['pay_month'] }}</td><td>{{ item['full_name'] }}</td><td>{{ item['net_salary']|money }}</td></tr>{% endfor %}</tbody></table></div></div></div>
        <div class="col-lg-4"><div class="form-card p-4"><h3 class="fw-bold mb-3">Xuất báo cáo</h3><div class="small text-muted-ui mb-3">Kỳ lương đang dùng cho biểu đồ chi phí: <strong>{{ latest_pay_month }}</strong></div><div class="d-grid gap-3"><a class="btn btn-outline-success rounded-4" href="{{ url_for('export_employees_csv') }}"><i class="fa-solid fa-file-csv me-2"></i>Tải danh sách nhân viên CSV</a><a class="btn btn-outline-success rounded-4" href="{{ url_for('export_payroll_csv', month=today[:7]) }}"><i class="fa-solid fa-file-csv me-2"></i>Tải bảng lương CSV</a><a class="btn btn-outline-danger rounded-4" href="{{ url_for('report_pdf') }}" target="_blank"><i class="fa-solid fa-file-pdf me-2"></i>Tạo báo cáo PDF</a></div></div></div>
        <div class="col-12"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Xu hướng số lượng nhân viên 6 tháng gần nhất</h3><span class="badge badge-soft">Biểu đồ đường</span></div><canvas id="employeeTrendChart" height="90"></canvas></div></div>
        <div class="col-12"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Chi phí nhân sự theo phòng ban</h3><span class="badge badge-soft">Biểu đồ cột chồng</span></div><canvas id="departmentSalaryChart" height="110"></canvas></div></div>
        <div class="col-lg-6"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Cơ cấu độ tuổi</h3><span class="badge badge-soft">Biểu đồ tròn</span></div><canvas id="agePieChart" height="200"></canvas></div></div>
        <div class="col-lg-6"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Cơ cấu thâm niên</h3><span class="badge badge-soft">Bổ sung</span></div><canvas id="tenurePieChart" height="200"></canvas></div></div>
        <div class="col-12"><div class="table-card p-4"><div class="d-flex justify-content-between align-items-center mb-3"><h3 class="fw-bold mb-0">Nghỉ phép theo tháng</h3><span class="badge badge-soft">6 tháng gần nhất</span></div><canvas id="leaveByMonthChart" height="100"></canvas></div></div>
    </div>
    """
    extra_js = f"""
    new Chart(document.getElementById('employeeTrendChart'), {{
        type: 'line',
        data: {{
            labels: {month_labels},
            datasets: [{{
                label: 'Tổng số nhân viên',
                data: {employee_trend},
                borderColor: '#0ea5e9',
                backgroundColor: 'rgba(14,165,233,.16)',
                fill: true,
                tension: .35
            }}]
        }},
        options: {{ responsive: true, maintainAspectRatio: false }}
    }});

    new Chart(document.getElementById('departmentSalaryChart'), {{
        type: 'bar',
        data: {{
            labels: {[row['name'] for row in department_salary_rows]},
            datasets: [
                {{ label: 'Lương cơ bản', data: {[float(row['basic_total']) for row in department_salary_rows]}, backgroundColor: '#38bdf8' }},
                {{ label: 'Phụ cấp', data: {[float(row['allowance_total']) for row in department_salary_rows]}, backgroundColor: '#22c55e' }},
                {{ label: 'Thưởng', data: {[float(row['bonus_total']) for row in department_salary_rows]}, backgroundColor: '#f59e0b' }},
                {{ label: 'Tăng ca', data: {[float(row['overtime_total']) for row in department_salary_rows]}, backgroundColor: '#8b5cf6' }}
            ]
        }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            scales: {{ x: {{ stacked: true }}, y: {{ stacked: true }} }}
        }}
    }});

    new Chart(document.getElementById('agePieChart'), {{
        type: 'pie',
        data: {{
            labels: {list(age_buckets.keys())},
            datasets: [{{
                data: {list(age_buckets.values())},
                backgroundColor: ['#0ea5e9', '#22c55e', '#f59e0b', '#ef4444']
            }}]
        }},
        options: {{ responsive: true, maintainAspectRatio: false }}
    }});

    new Chart(document.getElementById('tenurePieChart'), {{
        type: 'doughnut',
        data: {{
            labels: {list(tenure_buckets.keys())},
            datasets: [{{
                data: {list(tenure_buckets.values())},
                backgroundColor: ['#38bdf8', '#14b8a6', '#a855f7', '#f97316']
            }}]
        }},
        options: {{ responsive: true, maintainAspectRatio: false }}
    }});

    new Chart(document.getElementById('leaveByMonthChart'), {{
        type: 'bar',
        data: {{
            labels: {month_labels},
            datasets: [
                {{ label: 'Chờ duyệt', data: {leave_pending}, backgroundColor: '#f59e0b' }},
                {{ label: 'Đã duyệt', data: {leave_approved}, backgroundColor: '#22c55e' }},
                {{ label: 'Từ chối', data: {leave_rejected}, backgroundColor: '#ef4444' }}
            ]
        }},
        options: {{
            responsive: true,
            maintainAspectRatio: false,
            scales: {{ x: {{ stacked: true }}, y: {{ stacked: true, beginAtZero: true }} }}
        }}
    }});
    """
    return render_page("Báo cáo", body, extra_js=extra_js, stats=stats, top_paid=top_paid, latest_pay_month=latest_pay_month)


def make_csv_response(filename: str, headers, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return Response(buffer.getvalue(), mimetype="text/csv; charset=utf-8", headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.route("/reports/employees.csv")
@login_required
def export_employees_csv():
    rows = query_all("SELECT e.employee_code, e.full_name, e.email, e.phone, d.name AS department_name, p.title AS position_title, e.basic_salary, e.status FROM employees e LEFT JOIN departments d ON d.id = e.department_id LEFT JOIN positions p ON p.id = e.position_id ORDER BY e.id")
    return make_csv_response("nhan_vien.csv", ["Mã NV", "Họ tên", "Thư điện tử", "Điện thoại", "Phòng ban", "Chức vụ", "Lương cơ bản", "Trạng thái"], [(r["employee_code"], r["full_name"], r["email"], r["phone"], r["department_name"], r["position_title"], r["basic_salary"], r["status"]) for r in rows])


@app.route("/reports/payroll.csv")
@login_required
def export_payroll_csv():
    pay_month = request.args.get("month", datetime.now().strftime("%Y-%m"))
    rows = query_all("SELECT p.pay_month, e.employee_code, e.full_name, p.basic_salary, p.allowance, p.bonus, p.deduction, p.overtime_amount, p.net_salary FROM payroll p JOIN employees e ON e.id = p.employee_id WHERE p.pay_month = ? ORDER BY e.full_name", (pay_month,))
    return make_csv_response("bang_luong.csv", ["Tháng", "Mã NV", "Họ tên", "Lương", "Phụ cấp", "Thưởng", "Khấu trừ", "Tăng ca", "Thực lĩnh"], [(r["pay_month"], r["employee_code"], r["full_name"], r["basic_salary"], r["allowance"], r["bonus"], r["deduction"], r["overtime_amount"], r["net_salary"]) for r in rows])


def pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def find_pdf_browser():
    candidates = [
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def build_pdf_from_html(html: str) -> bytes:
    browser = find_pdf_browser()
    if not browser:
        raise RuntimeError("Không tìm thấy trình duyệt hỗ trợ in PDF.")
    with tempfile.TemporaryDirectory(prefix="nhansu_pdf_") as temp_dir:
        html_path = Path(temp_dir) / "report.html"
        pdf_path = Path(temp_dir) / "report.pdf"
        html_path.write_text(html, encoding="utf-8")
        command = [
            browser,
            "--headless",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--enable-local-file-accesses",
            "--print-to-pdf-no-header",
            f"--print-to-pdf={pdf_path}",
            html_path.as_uri(),
        ]
        subprocess.run(command, check=True, timeout=45, capture_output=True)
        return pdf_path.read_bytes()


def build_simple_pdf(lines):
    y = 760
    commands = ["BT /F1 12 Tf 40 780 Td 16 TL"]
    for line in lines:
        commands.append(f"({pdf_escape(line)}) Tj")
        commands.append("T*")
    commands.append("ET")
    content = "\n".join(commands).encode("latin-1", "replace")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj",
        f"4 0 obj << /Length {len(content)} >> stream\n".encode("latin-1") + content + b"\nendstream endobj",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj",
    ]
    pdf = io.BytesIO()
    pdf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(pdf.tell())
        pdf.write(obj + b"\n")
    xref_pos = pdf.tell()
    pdf.write(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    pdf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin-1"))
    return pdf.getvalue()


@app.route("/reports/pdf")
@login_required
def report_pdf():
    stats = dashboard_stats()
    top_paid = query_all("SELECT e.full_name, p.net_salary, p.pay_month FROM payroll p JOIN employees e ON e.id = p.employee_id ORDER BY p.net_salary DESC LIMIT 10")
    report_html = render_template_string(
        """
<!doctype html>
<html lang="vi">
<head>
    <meta charset="utf-8">
    <title>Báo cáo nhân sự</title>
    <style>
        @page { size: A4; margin: 18mm; }
        body { font-family: Tahoma, Arial, sans-serif; color: #0f172a; font-size: 14px; line-height: 1.5; }
        h1 { margin: 0 0 8px; font-size: 26px; }
        h2 { margin: 28px 0 12px; font-size: 18px; }
        .muted { color: #475569; margin-bottom: 20px; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 20px 0; }
        .card { border: 1px solid #cbd5e1; border-radius: 12px; padding: 14px; }
        .label { color: #475569; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
        .value { margin-top: 6px; font-size: 20px; font-weight: 700; }
        table { width: 100%; border-collapse: collapse; margin-top: 10px; }
        th, td { border: 1px solid #cbd5e1; padding: 10px; text-align: left; vertical-align: top; }
        th { background: #e2e8f0; }
    </style>
</head>
<body>
    <h1>Báo cáo hệ thống quản lý nhân viên</h1>
    <div class="muted">Thời gian tạo: {{ created_at }}</div>
    <div class="grid">
        <div class="card"><div class="label">Tổng nhân viên</div><div class="value">{{ stats['total_employees'] }}</div></div>
        <div class="card"><div class="label">Tổng phòng ban</div><div class="value">{{ stats['total_departments'] }}</div></div>
        <div class="card"><div class="label">Tổng lương tháng này</div><div class="value">{{ money(stats['total_salary']) }}</div></div>
        <div class="card"><div class="label">Tổng đơn nghỉ phép</div><div class="value">{{ stats['total_leaves'] }}</div></div>
    </div>
    <h2>Danh sách lương cao</h2>
    <table>
        <thead>
            <tr>
                <th>Nhân viên</th>
                <th>Kỳ lương</th>
                <th>Thực lĩnh</th>
            </tr>
        </thead>
        <tbody>
            {% for row in top_paid %}
            <tr>
                <td>{{ row['full_name'] }}</td>
                <td>{{ row['pay_month'] }}</td>
                <td>{{ money(row['net_salary']) }}</td>
            </tr>
            {% else %}
            <tr>
                <td colspan="3">Chưa có dữ liệu bảng lương.</td>
            </tr>
            {% endfor %}
        </tbody>
    </table>
</body>
</html>
        """,
        stats=stats,
        top_paid=top_paid,
        created_at=now_str(),
        money=money,
    )
    try:
        pdf_bytes = build_pdf_from_html(report_html)
    except Exception:
        lines = [
            "BAO CAO HE THONG QUAN LY NHAN VIEN",
            f"Thoi gian tao: {now_str()}",
            f"Tong nhan vien: {stats['total_employees']}",
            f"Tong phong ban: {stats['total_departments']}",
            f"Tong luong thang nay: {money(stats['total_salary'])}",
            f"Tong don nghi phep: {stats['total_leaves']}",
            "Top luong cao:",
        ] + [f"- {row['full_name']} | {row['pay_month']} | {money(row['net_salary'])}" for row in top_paid]
        pdf_bytes = build_simple_pdf(lines)
    return Response(pdf_bytes, mimetype="application/pdf", headers={"Content-Disposition": "inline; filename=bao_cao.pdf"})


@app.errorhandler(400)
def bad_request(error):
    return render_page("400", "<div class='table-card p-5 text-center'><h1 class='fw-bold mb-3'>400</h1><p class='text-muted-ui'>{{ message }}</p></div>", message=getattr(error, "description", "Yêu cầu không hợp lệ")), 400


@app.errorhandler(404)
def not_found(error):
    return render_page("404", "<div class='table-card p-5 text-center'><h1 class='fw-bold mb-3'>404</h1><p class='text-muted-ui'>Không tìm thấy trang bạn yêu cầu.</p></div>"), 404


def bootstrap():
    with app.app_context():
        init_db()
        seed_data()
        normalize_seeded_data()


if __name__ == "__main__":
    bootstrap()
    app.run(host="0.0.0.0", port=5000, debug=False)
