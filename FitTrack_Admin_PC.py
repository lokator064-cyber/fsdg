#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FitTrack Admin PC — настольная программа владельца и сервер для FitTrack Android.
Работает на стандартной библиотеке Python 3 (без обязательного pip install).
"""
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

try:
    import tkinter as tk
    from tkinter import messagebox, scrolledtext
    HAS_TK = True
except Exception:
    HAS_TK = False


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = app_base_dir()
UI_HTML_PATH = BASE_DIR / "ui" / "index.html"
DB_PATH = data_dir() / "fittrack_admin_pc.db"


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# SQLite Storage
# ---------------------------------------------------------------------------
class AdminDB:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self):
        with self.lock, self._conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS tariffs (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    amount_kzt INTEGER NOT NULL,
                    days INTEGER NOT NULL,
                    badge TEXT DEFAULT ''
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    operation_id TEXT UNIQUE NOT NULL,
                    user_id TEXT NOT NULL,
                    tariff_id TEXT NOT NULL,
                    tariff_title TEXT NOT NULL,
                    amount_kzt INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS subscriptions (
                    user_id TEXT PRIMARY KEY,
                    tariff_id TEXT NOT NULL,
                    expires_at_ms INTEGER NOT NULL
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS config (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            count = c.execute("SELECT COUNT(*) FROM tariffs").fetchone()[0]
            if count == 0:
                c.executemany(
                    "INSERT INTO tariffs (id, title, amount_kzt, days, badge) VALUES (?, ?, ?, ?, ?)",
                    [
                        ("sub_monthly", "Месяц", 1990, 30, ""),
                        ("sub_quarterly", "3 месяца", 4990, 90, "Выгодно -16%"),
                        ("sub_yearly", "Год", 14990, 365, "Хит -37%"),
                    ],
                )
            ocount = c.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            if ocount == 0:
                now = datetime.now().strftime("%Y-%m-%d %H:%M")
                c.executemany(
                    """INSERT INTO orders
                       (operation_id, user_id, tariff_id, tariff_title, amount_kzt, status, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    [
                        ("wp_88412", "usr_101", "sub_yearly", "Год", 14990, "paid", now),
                        ("wp_88409", "usr_102", "sub_quarterly", "3 месяца", 4990, "paid", now),
                        ("wp_88405", "usr_103", "sub_monthly", "Месяц", 1990, "pending", now),
                        ("wp_88398", "usr_104", "sub_quarterly", "3 месяца", 4990, "paid", now),
                        ("wp_88391", "usr_105", "sub_yearly", "Год", 14990, "paid", now),
                    ],
                )
            c.commit()

    def get_tariffs(self) -> list:
        with self.lock, self._conn() as c:
            rows = c.execute("SELECT id, title, amount_kzt, days, badge FROM tariffs ORDER BY amount_kzt ASC").fetchall()
            return [dict(r) for r in rows]

    def get_tariff(self, tariff_id: str):
        with self.lock, self._conn() as c:
            r = c.execute(
                "SELECT id, title, amount_kzt, days, badge FROM tariffs WHERE id = ?",
                (tariff_id,),
            ).fetchone()
            return dict(r) if r else None

    def update_tariff(self, tariff_id: str, amount_kzt: int, days: int) -> bool:
        with self.lock, self._conn() as c:
            cur = c.execute(
                "UPDATE tariffs SET amount_kzt = ?, days = ? WHERE id = ?",
                (max(100, int(amount_kzt)), max(1, int(days)), tariff_id),
            )
            c.commit()
            return cur.rowcount > 0

    def get_orders(self, limit: int = 100) -> list:
        with self.lock, self._conn() as c:
            rows = c.execute(
                """SELECT operation_id, user_id, tariff_id, tariff_title, amount_kzt, status, created_at
                   FROM orders ORDER BY id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_order(self, operation_id: str):
        with self.lock, self._conn() as c:
            r = c.execute(
                """SELECT operation_id, user_id, tariff_id, tariff_title, amount_kzt, status, created_at
                   FROM orders WHERE operation_id = ?""",
                (operation_id,),
            ).fetchone()
            return dict(r) if r else None

    def create_order(self, operation_id: str, user_id: str, tariff: dict) -> dict:
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
        with self.lock, self._conn() as c:
            c.execute(
                """INSERT INTO orders
                   (operation_id, user_id, tariff_id, tariff_title, amount_kzt, status, created_at)
                   VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
                (operation_id, user_id, tariff["id"], tariff["title"], tariff["amount_kzt"], created_at),
            )
            c.commit()
        return {
            "operation_id": operation_id,
            "user_id": user_id,
            "tariff_id": tariff["id"],
            "tariff_title": tariff["title"],
            "amount_kzt": tariff["amount_kzt"],
            "status": "pending",
            "created_at": created_at,
        }

    def mark_order_paid_idempotent(self, operation_id: str):
        with self.lock, self._conn() as c:
            row = c.execute(
                "SELECT operation_id, user_id, tariff_id, amount_kzt, status FROM orders WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            if not row:
                return None
            if row["status"] == "paid":
                return dict(row)
            c.execute("UPDATE orders SET status = 'paid' WHERE operation_id = ?", (operation_id,))
            trow = c.execute("SELECT days FROM tariffs WHERE id = ?", (row["tariff_id"],)).fetchone()
            days = int(trow["days"]) if trow else 30
            srow = c.execute(
                "SELECT expires_at_ms FROM subscriptions WHERE user_id = ?",
                (row["user_id"],),
            ).fetchone()
            now_ms = int(time.time() * 1000)
            base_ms = max(now_ms, int(srow["expires_at_ms"]) if srow else 0)
            new_exp = base_ms + days * 86400 * 1000
            c.execute(
                """INSERT INTO subscriptions (user_id, tariff_id, expires_at_ms)
                   VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET tariff_id=excluded.tariff_id, expires_at_ms=excluded.expires_at_ms""",
                (row["user_id"], row["tariff_id"], new_exp),
            )
            c.commit()
            d = dict(row)
            d["status"] = "paid"
            return d

    def get_subscription(self, user_id: str) -> dict:
        with self.lock, self._conn() as c:
            r = c.execute(
                "SELECT user_id, tariff_id, expires_at_ms FROM subscriptions WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if not r:
                return {"user_id": user_id, "active": False, "tariff_id": "", "expires_at_ms": 0}
            active = int(r["expires_at_ms"]) > int(time.time() * 1000)
            return {
                "user_id": user_id,
                "active": active,
                "tariff_id": r["tariff_id"],
                "expires_at_ms": int(r["expires_at_ms"]),
            }

    def get_stats(self) -> dict:
        with self.lock, self._conn() as c:
            paid = c.execute("SELECT COUNT(*), COALESCE(SUM(amount_kzt), 0) FROM orders WHERE status = 'paid'").fetchone()
            total_paid = int(paid[0])
            total_rev = int(paid[1])
            now_ms = int(time.time() * 1000)
            active_subs = int(
                c.execute("SELECT COUNT(*) FROM subscriptions WHERE expires_at_ms > ?", (now_ms,)).fetchone()[0]
            )
            distinct_paid_users = int(
                c.execute("SELECT COUNT(DISTINCT user_id) FROM orders WHERE status = 'paid'").fetchone()[0]
            )
            return {
                "total_paid_orders": total_paid,
                "active_subscriptions": max(active_subs, distinct_paid_users),
                "total_revenue_kzt": total_rev,
                "avg_order_kzt": (total_rev // total_paid) if total_paid else 0,
            }

    def get_wooppay_config(self) -> dict:
        defaults = {
            "api_url": "https://www.wooppay.com/api/xml",
            "service_name": "",
            "login": "",
            "password": "",
            "request_url": "",
            "back_url": "",
        }
        with self.lock, self._conn() as c:
            rows = c.execute("SELECT key, value FROM config").fetchall()
            for r in rows:
                if r["key"] in defaults:
                    defaults[r["key"]] = r["value"]
        return defaults

    def save_wooppay_config(self, payload: dict):
        with self.lock, self._conn() as c:
            for key in ("api_url", "service_name", "login", "request_url", "back_url"):
                if key in payload:
                    c.execute(
                        "INSERT INTO config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, str(payload[key]).strip()),
                    )
            if payload.get("password"):
                c.execute(
                    "INSERT INTO config (key, value) VALUES ('password', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(payload["password"]),),
                )
            c.commit()


# ---------------------------------------------------------------------------
# Wooppay XML Client (stdlib urllib)
# ---------------------------------------------------------------------------
class WooppayClient:
    def __init__(self):
        self._session = None
        self._lock = threading.Lock()

    def reset_session(self):
        with self._lock:
            self._session = None

    @staticmethod
    def _extract_tag(xml_text: str, tag: str) -> str:
        m = re.search(rf"<(?:\w+:)?{tag}[^>]*>(.*?)</(?:\w+:)?{tag}>", xml_text, re.S)
        return m.group(1).strip() if m else ""

    @staticmethod
    def _post_soap(url: str, body_xml: str) -> str:
        req = urllib.request.Request(
            url,
            data=body_xml.encode("utf-8"),
            headers={"Content-Type": "text/xml; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def _login(self, cfg: dict) -> str:
        with self._lock:
            if self._session:
                return self._session
        soap = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:urn="urn:XmlControllerwsdl">
  <soapenv:Body>
    <urn:core_login>
      <loginRequest>
        <username>{xml_escape(cfg['login'])}</username>
        <password>{xml_escape(cfg['password'])}</password>
      </loginRequest>
    </urn:core_login>
  </soapenv:Body>
</soapenv:Envelope>"""
        resp = self._post_soap(cfg["api_url"], soap)
        if self._extract_tag(resp, "error_code") == "0":
            session = self._extract_tag(resp, "session")
            with self._lock:
                self._session = session
            return session
        return ""

    def create_invoice(self, cfg: dict, reference_id: str, amount_kzt: int, description: str) -> dict:
        if not (cfg.get("api_url") and cfg.get("login") and cfg.get("password") and cfg.get("service_name")):
            return {
                "ok": True,
                "operation_id": f"demo_{reference_id}",
                "payment_url": "",
                "demo": True,
                "message": "Демо-режим (данные Wooppay ещё не заполнены)",
            }
        try:
            session = self._login(cfg)
            if not session:
                return {"ok": False, "message": "Ошибка авторизации core_login в Wooppay"}
            soap = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:urn="urn:XmlControllerwsdl">
  <soapenv:Body>
    <urn:cash_createInvoice>
      <cashCreateInvoiceRequest>
        <referenceId>{xml_escape(reference_id)}</referenceId>
        <backUrl>{xml_escape(cfg.get('back_url') or 'https://fittrack.app/success')}</backUrl>
        <requestUrl>{xml_escape(cfg.get('request_url') or '')}</requestUrl>
        <addInfo>{xml_escape(description)}</addInfo>
        <amount>{int(amount_kzt)}</amount>
        <serviceType>0</serviceType>
        <description>{xml_escape(description)}</description>
        <session>{xml_escape(session)}</session>
      </cashCreateInvoiceRequest>
    </urn:cash_createInvoice>
  </soapenv:Body>
</soapenv:Envelope>"""
            resp = self._post_soap(cfg["api_url"], soap)
            err = self._extract_tag(resp, "error_code") or "-1"
            if err == "0":
                return {
                    "ok": True,
                    "operation_id": self._extract_tag(resp, "operationId") or reference_id,
                    "payment_url": self._extract_tag(resp, "operationUrl"),
                    "demo": False,
                    "message": "Счёт создан в Wooppay",
                }
            self.reset_session()
            return {"ok": False, "message": f"Wooppay error_code={err}"}
        except Exception as e:
            return {"ok": False, "message": f"Ошибка сети Wooppay: {e}"}

    def check_operation(self, cfg: dict, operation_id: str, expected_sum: int) -> dict:
        if operation_id.startswith("demo_") or not (cfg.get("login") and cfg.get("password")):
            return {"ok": True, "status": 4, "sum": float(expected_sum), "message": "Демо-проверка"}
        try:
            session = self._login(cfg)
            if not session:
                return {"ok": False, "status": 0, "sum": 0.0, "message": "Ошибка core_login"}
            soap = f"""<?xml version="1.0" encoding="utf-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:urn="urn:XmlControllerwsdl">
  <soapenv:Body>
    <urn:cash_getOperationData>
      <cashGetOperationDataRequest>
        <operationId>{xml_escape(operation_id)}</operationId>
        <session>{xml_escape(session)}</session>
      </cashGetOperationDataRequest>
    </urn:cash_getOperationData>
  </soapenv:Body>
</soapenv:Envelope>"""
            resp = self._post_soap(cfg["api_url"], soap)
            err = self._extract_tag(resp, "error_code") or "-1"
            status = int(self._extract_tag(resp, "status") or "0")
            paid_sum = float((self._extract_tag(resp, "sum") or "0").replace(",", "."))
            amount_ok = abs(paid_sum - float(expected_sum)) < 0.01
            ok = err == "0" and status == 4 and amount_ok
            return {
                "ok": ok,
                "status": status,
                "sum": paid_sum,
                "message": "Оплата подтверждена" if ok else f"error_code={err}, status={status}, sum={paid_sum}",
            }
        except Exception as e:
            return {"ok": False, "status": 0, "sum": 0.0, "message": f"Ошибка сети: {e}"}


# ---------------------------------------------------------------------------
# HTTP Server
# ---------------------------------------------------------------------------
def make_handler(db: AdminDB, wp: WooppayClient, on_log):
    class AdminHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, code: int, payload):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(data)

        def _send_html(self, html: str, code: int = 200):
            data = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            try:
                return json.loads(raw)
            except Exception:
                return {}

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/" or path == "/index.html":
                if UI_HTML_PATH.exists():
                    self._send_html(UI_HTML_PATH.read_text(encoding="utf-8"))
                else:
                    self._send_html("<h1>FitTrack Admin Server работает</h1>")
                on_log("GET", path, 200, "Панель владельца")
                return

            if path == "/health":
                self._send_json(200, {"status": "ok", "server": "FitTrack Admin PC"})
                on_log("GET", path, 200)
                return

            if path == "/api/admin/stats":
                self._send_json(200, db.get_stats())
                on_log("GET", path, 200)
                return

            if path == "/api/admin/orders":
                self._send_json(200, db.get_orders())
                on_log("GET", path, 200)
                return

            if path == "/api/tariffs":
                self._send_json(200, db.get_tariffs())
                on_log("GET", path, 200, "Отданы тарифы")
                return

            if path == "/api/admin/wooppay-config":
                cfg = db.get_wooppay_config()
                safe = dict(cfg)
                safe["password"] = "******" if cfg.get("password") else ""
                safe["configured"] = bool(cfg.get("login") and cfg.get("password") and cfg.get("service_name"))
                self._send_json(200, safe)
                return

            if path.startswith("/payments/status/"):
                op_id = path.removeprefix("/payments/status/").strip()
                order = db.get_order(op_id)
                if not order:
                    self._send_json(404, {"error": "Order not found"})
                    on_log("GET", path, 404, "Заказ не найден")
                    return
                check = wp.check_operation(db.get_wooppay_config(), op_id, int(order["amount_kzt"]))
                status = order["status"]
                if check["ok"] or status == "paid":
                    db.mark_order_paid_idempotent(op_id)
                    status = "paid"
                self._send_json(200, {"operation_id": op_id, "status": status, "message": check["message"]})
                on_log("GET", path, 200, f"status={status}")
                return

            if path == "/subscription/status":
                user_id = (qs.get("user_id") or [""])[0]
                res = db.get_subscription(user_id)
                self._send_json(200, res)
                on_log("GET", path, 200, f"user={user_id} active={res['active']}")
                return

            self._send_json(404, {"error": "Not found"})
            on_log("GET", path, 404)

        def do_PUT(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/admin/tariffs/"):
                tariff_id = path.removeprefix("/api/admin/tariffs/").strip()
                body = self._read_json()
                ok = db.update_tariff(tariff_id, body.get("amount_kzt", 1990), body.get("days", 30))
                if ok:
                    self._send_json(200, {"ok": True, "tariff": db.get_tariff(tariff_id)})
                    on_log("PUT", path, 200, f"Цена -> {body.get('amount_kzt')} ₸")
                else:
                    self._send_json(404, {"error": "Tariff not found"})
                    on_log("PUT", path, 404)
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            body = self._read_json()

            if path == "/api/admin/wooppay-config":
                db.save_wooppay_config(body)
                wp.reset_session()
                self._send_json(200, {"ok": True})
                on_log("POST", path, 200, "Настройки Wooppay обновлены")
                return

            if path == "/payments/create":
                user_id = str(body.get("user_id") or "guest")
                tariff_id = str(body.get("tariff_id") or "")
                tariff = db.get_tariff(tariff_id)
                if not tariff:
                    self._send_json(404, {"error": "Tariff not found"})
                    on_log("POST", path, 404, f"Неизвестный тариф {tariff_id}")
                    return
                ref_id = f"ft_{uuid.uuid4().hex[:10]}"
                inv = wp.create_invoice(db.get_wooppay_config(), ref_id, tariff["amount_kzt"], f"FitTrack {tariff['title']}")
                if not inv.get("ok"):
                    self._send_json(502, {"error": inv.get("message", "Wooppay error")})
                    on_log("POST", path, 502, inv.get("message", ""))
                    return
                order = db.create_order(inv["operation_id"], user_id, tariff)
                self._send_json(
                    200,
                    {
                        "operation_id": order["operation_id"],
                        "amount_kzt": tariff["amount_kzt"],
                        "payment_url": inv.get("payment_url", ""),
                        "demo": inv.get("demo", False),
                    },
                )
                on_log("POST", path, 200, f"{tariff['title']} ({tariff['amount_kzt']} ₸)")
                return

            if path == "/payments/callback":
                op_id = str(body.get("operationId") or body.get("operation_id") or "")
                order = db.get_order(op_id)
                if not order:
                    self._send_json(404, {"error": "Unknown operation"})
                    on_log("POST", path, 404)
                    return
                check = wp.check_operation(db.get_wooppay_config(), op_id, int(order["amount_kzt"]))
                if check["ok"]:
                    db.mark_order_paid_idempotent(op_id)
                    on_log("POST", path, 200, f"Подтверждён {op_id}")
                else:
                    on_log("POST", path, 200, f"Ожидание: {check['message']}")
                self._send_json(200, {"data": 1})
                return

            self._send_json(404, {"error": "Not found"})
            on_log("POST", path, 404)

    return AdminHandler


# ---------------------------------------------------------------------------
# Open Dashboard in Standalone Desktop App Window (Chrome / Edge --app)
# ---------------------------------------------------------------------------
def open_desktop_window(url: str):
    candidates = [
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if exe and os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,820"])
                return
            except Exception:
                pass
    webbrowser.open(url)


# ---------------------------------------------------------------------------
# Desktop Control Window (tkinter)
# ---------------------------------------------------------------------------
class FitTrackAdminDesktop:
    def __init__(self, root):
        self.root = root
        self.root.title("FitTrack Admin PC — Сервер и панель владельца")
        self.root.geometry("680x560")
        self.root.minsize(600, 480)
        self.root.configure(bg="#0B1220")

        self.db = AdminDB(DB_PATH)
        self.wp = WooppayClient()
        self.server = None
        self.server_thread = None
        self.port_var = tk.StringVar(value="8080")
        self.status_var = tk.StringVar(value="● Остановлен")
        self.ip_var = tk.StringVar(value=f"http://{get_local_ip()}:8080")
        self.kpi_subs_var = tk.StringVar(value="0")
        self.kpi_orders_var = tk.StringVar(value="0")
        self.kpi_rev_var = tk.StringVar(value="0 ₸")

        self._build_ui()
        self.refresh_kpis()
        self.start_server()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self):
        bg = "#0B1220"
        card = "#111B2E"
        fg = "#F1F5F9"
        muted = "#94A3B8"
        emerald = "#10B981"

        header = tk.Frame(self.root, bg=bg, padx=20, pady=16)
        header.pack(fill="x")
        tk.Label(header, text="FitTrack Admin PC", font=("Segoe UI", 18, "bold"), bg=bg, fg=fg).pack(side="left")
        self.status_lbl = tk.Label(header, textvariable=self.status_var, font=("Segoe UI", 11, "bold"), bg=bg, fg="#EF4444")
        self.status_lbl.pack(side="right")

        # KPI row
        kpi_frame = tk.Frame(self.root, bg=bg, padx=20)
        kpi_frame.pack(fill="x")
        for title, var, color in [
            ("Активные подписки", self.kpi_subs_var, "#34D399"),
            ("Оплаченных заказов", self.kpi_orders_var, "#38BDF8"),
            ("Выручка", self.kpi_rev_var, emerald),
        ]:
            box = tk.Frame(kpi_frame, bg=card, padx=14, pady=12, highlightbackground="#24344D", highlightthickness=1)
            box.pack(side="left", expand=True, fill="x", padx=4)
            tk.Label(box, text=title, font=("Segoe UI", 9), bg=card, fg=muted).pack(anchor="w")
            tk.Label(box, textvariable=var, font=("Segoe UI", 16, "bold"), bg=card, fg=color).pack(anchor="w", pady=(4, 0))

        # Server controls card
        ctrl = tk.Frame(self.root, bg=card, padx=16, pady=14, highlightbackground="#24344D", highlightthickness=1)
        ctrl.pack(fill="x", padx=24, pady=14)

        row1 = tk.Frame(ctrl, bg=card)
        row1.pack(fill="x")
        tk.Label(row1, text="Адрес для FitTrack Android (Wi-Fi):", font=("Segoe UI", 9), bg=card, fg=muted).pack(anchor="w")
        addr_row = tk.Frame(ctrl, bg=card)
        addr_row.pack(fill="x", pady=(4, 10))
        tk.Label(addr_row, textvariable=self.ip_var, font=("Consolas", 12, "bold"), bg="#1B2740", fg="#34D399", padx=10, pady=6).pack(side="left", fill="x", expand=True)
        tk.Button(addr_row, text="Копировать", command=self.copy_url, bg="#1B2740", fg=fg, relief="flat", padx=12, pady=6, cursor="hand2").pack(side="left", padx=(8, 0))

        btn_row = tk.Frame(ctrl, bg=card)
        btn_row.pack(fill="x")
        tk.Label(btn_row, text="Порт:", font=("Segoe UI", 10), bg=card, fg=muted).pack(side="left")
        self.port_entry = tk.Entry(btn_row, textvariable=self.port_var, width=7, font=("Consolas", 11), bg="#1B2740", fg=fg, insertbackground=fg, relief="flat")
        self.port_entry.pack(side="left", padx=(6, 12), ipady=4)

        self.toggle_btn = tk.Button(btn_row, text="Запустить", command=self.toggle_server, bg=emerald, fg="#042F2E", font=("Segoe UI", 10, "bold"), relief="flat", padx=16, pady=6, cursor="hand2")
        self.toggle_btn.pack(side="left")

        tk.Button(
            btn_row,
            text="Открыть панель владельца",
            command=self.open_panel,
            bg="#0284C7",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=16,
            pady=6,
            cursor="hand2",
        ).pack(side="right")

        # Logs
        log_header = tk.Frame(self.root, bg=bg, padx=24)
        log_header.pack(fill="x")
        tk.Label(log_header, text="Журнал запросов сервера", font=("Segoe UI", 10, "bold"), bg=bg, fg=fg).pack(side="left")
        tk.Button(log_header, text="Очистить", command=self.clear_log, bg=bg, fg=muted, relief="flat", cursor="hand2").pack(side="right")

        self.log_box = scrolledtext.ScrolledText(
            self.root,
            bg="#070C16",
            fg="#CBD5E1",
            font=("Consolas", 9),
            relief="flat",
            height=11,
            state="disabled",
            padx=10,
            pady=8,
        )
        self.log_box.pack(fill="both", expand=True, padx=24, pady=(4, 16))

    def append_log(self, method: str, path: str, status: int, note: str = ""):
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {status} {method:4s} {path}" + (f"  — {note}" if note else "") + "\n"

        def _ui():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
            self.refresh_kpis()

        self.root.after(0, _ui)

    def clear_log(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def refresh_kpis(self):
        st = self.db.get_stats()
        self.kpi_subs_var.set(str(st["active_subscriptions"]))
        self.kpi_orders_var.set(str(st["total_paid_orders"]))
        self.kpi_rev_var.set(f"{st['total_revenue_kzt']:,} ₸".replace(",", " "))

    def copy_url(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.ip_var.get())
        self.append_log("UI", "/copy", 200, f"Скопирован адрес {self.ip_var.get()}")

    def start_server(self):
        if self.server:
            return
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("Ошибка", "Укажите корректный номер порта (например, 8080)")
            return
        try:
            handler = make_handler(self.db, self.wp, self.append_log)
            self.server = ThreadingHTTPServer(("0.0.0.0", port), handler)
            self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.server_thread.start()
            self.status_var.set("● Сервер работает")
            self.status_lbl.configure(fg="#34D399")
            self.toggle_btn.configure(text="Остановить", bg="#EF4444", fg="white")
            self.port_entry.configure(state="disabled")
            self.ip_var.set(f"http://{get_local_ip()}:{port}")
            self.append_log("SYS", "/start", 200, f"Слушает 0.0.0.0:{port}")
        except Exception as e:
            messagebox.showerror("Ошибка запуска", f"Не удалось запустить сервер на порту {port}:\n{e}")

    def stop_server(self):
        if not self.server:
            return
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:
            pass
        self.server = None
        self.status_var.set("● Остановлен")
        self.status_lbl.configure(fg="#EF4444")
        self.toggle_btn.configure(text="Запустить", bg="#10B981", fg="#042F2E")
        self.port_entry.configure(state="normal")
        self.append_log("SYS", "/stop", 200, "Сервер остановлен")

    def toggle_server(self):
        if self.server:
            self.stop_server()
        else:
            self.start_server()

    def open_panel(self):
        port = self.port_var.get().strip() or "8080"
        if not self.server:
            self.start_server()
        open_desktop_window(f"http://127.0.0.1:{port}")

    def on_close(self):
        self.stop_server()
        self.root.destroy()


def main():
    if "--headless" in sys.argv or not HAS_TK:
        db = AdminDB(DB_PATH)
        wp = WooppayClient()
        port = 8080
        handler = make_handler(db, wp, lambda m, p, s, n="": print(f"[{s}] {m} {p} {n}"))
        srv = ThreadingHTTPServer(("0.0.0.0", port), handler)
        print(f"FitTrack Admin PC server running at http://{get_local_ip()}:{port}")
        srv.serve_forever()
        return

    root = tk.Tk()
    FitTrackAdminDesktop(root)
    root.mainloop()


if __name__ == "__main__":
    main()
