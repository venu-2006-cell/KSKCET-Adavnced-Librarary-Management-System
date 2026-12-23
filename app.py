import sys, os
import re
import json
import requests  # ADDED for OpenLibrary ISBN lookup
from datetime import datetime, timedelta  # 🔥 UPDATED: Added timedelta
from pathlib import Path
from collections import deque  # ADDED for scan history
from collections import defaultdict  # 🔥 NEW: for dashboard stats
import time
import pandas as pd
from flask import Flask, request, jsonify, send_file, render_template, send_from_directory
from flask_cors import CORS
import firebase_admin
from firebase_admin import credentials, firestore
import threading
import webview
from waitress import serve  # ✅ ADDED: Production WSGI server


# ✅ NEW: Email automation for PDF receipts (optional in EXE)
try:
    from email_automation import send_issue_receipt
except Exception as _e:
    send_issue_receipt = None  # will be handled safely

# Optional beep (Windows)
try:
    import winsound
except ImportError:
    winsound = None


# -----------------------------
# 🔥 CONFIG - NEW: ISSUE DURATION
# -----------------------------
ISSUE_DURATION_DAYS = 14  # 14 days loan period
MAX_ISSUED_PER_STUDENT = 3  # ✅ NEW: Max 3 active issues per student
GOOGLE_API_KEY = "AIzaSyAdJ8lqI6i7KQsgZ7YPm7S96c-OCJPwnt4"  # ✅ Google Books fallback key
EXPORT_DIR = Path.home() / "Documents" / "KSKCET_Library_Exports"
EXPORT_DIR_FALLBACK = Path(os.path.dirname(os.path.abspath(__file__))) / "exports"
try:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    EXPORT_DIR = EXPORT_DIR_FALLBACK
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
# -----------------------------
# 📧 EMAIL CONFIG (optional)
# -----------------------------
# Set these as environment variables if you want auto-email on ISSUE / RETURN
# Example (Windows PowerShell):
#   setx SMTP_HOST smtp.gmail.com
#   setx SMTP_PORT 587
#   setx SMTP_USER yourmail@gmail.com
#   setx SMTP_PASS your_app_password
#   setx SMTP_FROM "KSKCET Library <yourmail@gmail.com>"
SMTP_HOST = os.getenv("SMTP_HOST", "")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER)  # can be "Name <email>"
EMAIL_AUTOMATION_ENABLED = bool(SMTP_HOST and SMTP_USER and SMTP_PASS)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def is_valid_email(email: str) -> bool:
    email = (email or "").strip()
    return bool(email and _EMAIL_RE.match(email))

def send_email(to_email: str, subject: str, body: str) -> bool:
    """Send plain-text email. Returns True if sent, False if skipped/failed."""
    to_email = (to_email or "").strip()
    if not (EMAIL_AUTOMATION_ENABLED and is_valid_email(to_email)):
        return False

    try:
        import smtplib
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["From"] = SMTP_FROM
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body)

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
            smtp.ehlo()
            try:
                smtp.starttls()
                smtp.ehlo()
            except Exception:
                # If server doesn't support STARTTLS, just continue (some internal SMTP)
                pass
            smtp.login(SMTP_USER, SMTP_PASS)
            smtp.send_message(msg)
        return True
    except Exception:
        # Don't break the main flow if email fails
        return False


def get_base_dir():
    if getattr(sys, "frozen", False):
        try:
            return sys._MEIPASS   # for onefile
        except AttributeError:
            return os.path.dirname(sys.executable)  # for onedir
    return os.path.dirname(os.path.abspath(__file__))

BASE_DIR = get_base_dir()
FIREBASE_KEY_PATH = os.path.join(BASE_DIR, "firebase_key.json")


# -----------------------------
# ✅ STARTUP LOG (for EXE debugging)
# -----------------------------
STARTUP_LOG = os.path.join(BASE_DIR, "startup_error.log")

def log_line(*parts):
    try:
        msg = " ".join(str(p) for p in parts)
        print(msg)
        with open(STARTUP_LOG, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass

def log_exc(tag: str, e: Exception):
    try:
        import traceback
        log_line(f"[{tag}] {datetime.now()}")
        log_line(traceback.format_exc())
    except Exception:
        pass


# 🔥 SCAN HISTORY - keep last 20 scans globally
LATEST_SCANS = deque(maxlen=20)


app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static")
)


# ✅ Allow both /path and /path/ (avoid 404 due to trailing slash)
app.url_map.strict_slashes = False


CORS(app)


# -----------------------------
# FIREBASE INIT
# -----------------------------
try:
    if not firebase_admin._apps:
        if not os.path.exists(FIREBASE_KEY_PATH):
            raise FileNotFoundError(f"firebase_key.json not found at: {FIREBASE_KEY_PATH}")
        cred = credentials.Certificate(FIREBASE_KEY_PATH)
        firebase_admin.initialize_app(cred)
    db = firestore.client()
    log_line("✅ Firebase initialized")
except Exception as e:
    log_exc("FIREBASE_INIT_ERROR", e)
    raise


COL_BOOKS = "books"
COL_STUDENTS = "students"
COL_TXN = "transactions"
COL_STAFF = "staff"


# -----------------------------
# HELPERS
# -----------------------------
def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def beep_ok():
    """Beep sound for scan success / actions."""
    if winsound:
        try:
            winsound.Beep(1200, 120)  # freq, duration ms
        except:
            pass


def norm_id(v: str) -> str:
    """Normalize IDs (book_id, roll_no) safe."""
    if v is None:
        return ""
    v = str(v).strip()
    v = re.sub(r"\s+", "", v)
    return v


def safe_int(v, default=0):
    try:
        return int(v)
    except:
        return default


def ok(data=None, message="ok"):
    return jsonify({"status": "ok", "message": message, "data": data})


def err(message="error", code=400, extra=None):
    payload = {"status": "error", "message": message}
    if extra is not None:
        payload["extra"] = extra
    return jsonify(payload), code


def get_book(book_id: str):
    doc = db.collection(COL_BOOKS).document(book_id).get()
    return doc.to_dict() if doc.exists else None


def get_student(roll_no: str):
    doc = db.collection(COL_STUDENTS).document(roll_no).get()
    return doc.to_dict() if doc.exists else None


# 🔥 NEW: OVERDUE CALCULATOR
def calc_is_overdue(status, due_date_str):
    """Calculate if transaction is overdue based on status and due_date."""
    if (status or "").upper() != "ISSUED":
        return False
    if not due_date_str:
        return False
    try:
        due = datetime.strptime(due_date_str, "%Y-%m-%d").date()
        today = datetime.now().date()
        return due < today
    except:
        return False


# =========================================================
# ✅ EXPORT EXCEL: BOOKS / STUDENTS / TRANSACTIONS (CLEAN COLUMNS)
# =========================================================
def _pick_cols(rows, cols, defaults=None):
    """
    rows: list[dict]
    cols: list[str] -> output columns in exact order
    defaults: dict -> default values for missing keys
    """
    defaults = defaults or {}
    out = []
    for r in rows:
        r = r or {}
        item = {}
        for c in cols:
            item[c] = r.get(c, defaults.get(c, ""))
        out.append(item)
    return pd.DataFrame(out, columns=cols)


# ✅ robust excel writer + correct mimetype (already recommended)
def export_df_to_excel(df: pd.DataFrame, filename: str) -> str:
    """Write Excel safely. Falls back if openpyxl engine is missing."""
    filepath = EXPORT_DIR / filename
    try:
        df.to_excel(filepath, index=False, engine="openpyxl")
    except Exception:
        # fallback: let pandas decide engine (xlsxwriter/openpyxl) if available
        df.to_excel(filepath, index=False)
    return str(filepath)


def send_export(path: str):
    return send_file(
        path,
        as_attachment=True,
        download_name=os.path.basename(path),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )


# -----------------------------
# PAGES (UI)
# -----------------------------
@app.route("/")
def page_home():
    return render_template("index.html")


@app.route("/index.html")
def page_home_alias():
    return render_template("index.html")


@app.route("/books")
def page_books():
    return render_template("book_registry.html")


@app.route("/students")
def page_students():
    return render_template("student_registry.html")

@app.route("/staff")          # ✅ ADD THIS
def page_staff():
    return render_template("staff_registry.html")


@app.route("/transactions")
def page_transactions():
    return render_template("transaction.html")

    


# Serve "ksk logo.png" even though HTML references it directly (with space)
@app.route("/ksk logo.png")
def ksk_logo():
    return send_from_directory(app.static_folder, "ksk logo.png")


# -----------------------------
# 🔥 NEW: DASHBOARD OVERVIEW API
# -----------------------------
@app.route("/api/dashboard/overview", methods=["GET"])
def api_dashboard_overview():
    """
    Returns real-time department overview:
    - students: count of students per department
    - books: sum of available_copies per department
    """
    student_counts = defaultdict(int)
    book_counts = defaultdict(int)

    # Students per dept
    for doc in db.collection(COL_STUDENTS).stream():
        s = doc.to_dict() or {}
        dept = (s.get("department") or "").strip().upper()
        if dept:
            student_counts[dept] += 1

    # Books per dept (sum copies)
    for doc in db.collection(COL_BOOKS).stream():
        b = doc.to_dict() or {}
        dept = (b.get("department") or "").strip().upper()
        if dept:
            book_counts[dept] += int(b.get("available_copies") or 0)

    # Merge + sort
    all_depts = sorted(set(student_counts.keys()) | set(book_counts.keys()))
    out = []
    for d in all_depts:
        out.append({
            "name": d,
            "students": student_counts.get(d, 0),
            "books": book_counts.get(d, 0),
        })

    return jsonify({"success": True, "depts": out})


# -----------------------------
# 🔥 UPDATED: HTML COMPAT API (for book_registry.html) - UPDATED WITH PUT/DELETE
# -----------------------------
@app.route("/api/books", methods=["GET"])
def api_books_list():
    docs = db.collection(COL_BOOKS).stream()
    rows = []
    for d in docs:
        b = d.to_dict() or {}
        # normalize keys for your HTML
        rows.append({
            "book_id": b.get("book_id") or d.id,
            "title": b.get("book_name") or b.get("title") or "",
            "author": b.get("author") or "",
            "department": b.get("department") or "",
            "available_copies": int(b.get("available_copies") or b.get("total_copies") or 0),
            "total_copies": int(b.get("total_copies") or b.get("available_copies") or 0),
        })
    return jsonify(rows)  # IMPORTANT: must be array (not wrapper)


@app.route("/api/books", methods=["POST"])
def api_books_add():
    payload = request.get_json(silent=True) or {}

    book_id = norm_id(payload.get("book_id"))
    title = (payload.get("title") or "").strip()        # HTML sends "title"
    author = (payload.get("author") or "").strip()
    department = (payload.get("department") or "").strip()
    total_copies = safe_int(payload.get("total_copies"), 0)

    if not book_id or not title or not author or not department or total_copies <= 0:
        return jsonify({"error": "Please fill all fields"}), 400

    existing = get_book(book_id)
    if existing:
        new_qty = safe_int(existing.get("available_copies"), 0) + total_copies
        db.collection(COL_BOOKS).document(book_id).set({
            "book_id": book_id,
            "book_name": title,
            "author": author,
            "department": department,
            "available_copies": new_qty,
            "updated_at": now_iso()
        }, merge=True)
    else:
        db.collection(COL_BOOKS).document(book_id).set({
            "book_id": book_id,
            "book_name": title,
            "author": author,
            "department": department,
            "available_copies": total_copies,
            "created_at": now_iso(),
            "updated_at": now_iso()
        })

    beep_ok()
    return jsonify({"success": True})


# 🔥 NEW: HTML COMPAT API - UPDATE BOOK (PUT /api/books/<book_id>)
@app.route("/api/books/<book_id>", methods=["PUT"])
def api_books_update(book_id):
    book_id = norm_id(book_id)
    b = get_book(book_id)
    if not b:
        return jsonify({"error": "book_not_found"}), 404

    payload = request.get_json(silent=True) or {}
    update = {}

    # HTML uses title -> map to book_name
    if payload.get("title") is not None:
        update["book_name"] = str(payload.get("title") or "").strip()

    if payload.get("author") is not None:
        update["author"] = str(payload.get("author") or "").strip()

    if payload.get("department") is not None:
        update["department"] = str(payload.get("department") or "").strip()

    if payload.get("total_copies") is not None:
        # treat as available_copies update (you can change logic if you keep total separately)
        update["available_copies"] = safe_int(payload.get("total_copies"), safe_int(b.get("available_copies"), 0))

    if not update:
        return jsonify({"error": "no_fields_to_update"}), 400

    update["updated_at"] = now_iso()
    db.collection(COL_BOOKS).document(book_id).update(update)
    beep_ok()
    return jsonify({"success": True})


# 🔥 NEW: HTML COMPAT API - DELETE BOOK (DELETE /api/books/<book_id>)
@app.route("/api/books/<book_id>", methods=["DELETE"])
def api_books_delete(book_id):
    book_id = norm_id(book_id)

    b = get_book(book_id)
    if not b:
        return jsonify({"error": "book_not_found"}), 404

    # block delete if active issue exists (same as your /books/delete safety)
    active = db.collection(COL_TXN).where("book_id", "==", book_id).where("status", "==", "ISSUED").limit(1).stream()
    if any(True for _ in active):
        return jsonify({"error": "cannot_delete_book_active_issue_exists"}), 409

    db.collection(COL_BOOKS).document(book_id).delete()
    beep_ok()
    return jsonify({"success": True})


# 🔥 ✅ UPDATED: DUAL/TRIPLE ENDPOINT + PRIORITY FIRESTORE → OPENLIBRARY SCAN

def get_book_from_google_books(isbn: str):
    """
    Google Books fallback lookup using GOOGLE_API_KEY.
    Returns dict with keys: isbn, book_name, author, source
    """
    try:
        if not (GOOGLE_API_KEY or "").strip():
            return None
        url = "https://www.googleapis.com/books/v1/volumes"
        params = {"q": f"isbn:{isbn}", "key": GOOGLE_API_KEY}
        r = requests.get(url, params=params, timeout=8)
        if not r.ok:
            return None
        data = r.json() or {}
        items = data.get("items") or []
        if not items:
            return None
        info = (items[0] or {}).get("volumeInfo") or {}
        title = (info.get("title") or "").strip()
        authors = ", ".join(info.get("authors") or []).strip()
        if not title and not authors:
            return None
        return {"isbn": isbn, "book_name": title, "author": authors, "source": "google_books"}
    except Exception as e:
        print("[Google Books error] - app.py:504", e)
        return None


@app.route("/api/books/scan", methods=["POST", "OPTIONS"])
@app.route("/api/books/scan/", methods=["POST", "OPTIONS"])
@app.route("/books/scan", methods=["POST", "OPTIONS"])  # legacy alias
def api_books_scan():
    # ✅ CORS preflight
    if request.method == "OPTIONS":
        return ("", 204)

    payload = request.get_json(silent=True) or {}
    code = norm_id(payload.get("isbn") or payload.get("content") or payload.get("text") or "")

    if not code:
        return jsonify({"success": False, "error": "ISBN required"}), 400

    # ✅ 1) FIRST: Check Firestore (registered books)
    b = get_book(code)
    if b:
        return jsonify({
            "success": True,
            "source": "db",
            "book": {
                "isbn": code,
                "book_name": b.get("book_name"),
                "author": b.get("author"),
            }
        })

    # ✅ 2) SECOND: Try OpenLibrary (online lookup)
    try:
        url = "https://openlibrary.org/api/books"
        params = {"bibkeys": f"ISBN:{code}", "format": "json", "jscmd": "data"}
        r = requests.get(url, params=params, timeout=8)
        data = r.json() if r.ok else {}

        key = f"ISBN:{code}"
        if key not in data:
            # ✅ Google Books fallback
            g = get_book_from_google_books(code)
            if g:
                beep_ok()
                return jsonify({"success": True, "source": g["source"], "book": g})

            # ✅ Manual mode (allow user to type and SAVE)
            return jsonify({
                "success": True,
                "source": "manual",
                "book": {"isbn": code, "book_name": "", "author": ""}
            })

        ob = data[key] or {}
        title = (ob.get("title") or "").strip()

        # authors list -> string
        authors_list = ob.get("authors") or []
        authors = ", ".join([(a.get("name") or "").strip() for a in authors_list]).strip(", ")

        # fallback author field if authors missing
        if not authors:
            authors = (ob.get("by_statement") or "").strip()

        beep_ok()
        return jsonify({
            "success": True,
            "source": "openlibrary",
            "book": {
                "isbn": code,
                "book_name": title,     # ✅ frontend compatible
                "author": authors       # ✅ frontend compatible
            }
        })
    except Exception as e:
        return jsonify({"success": False, "error": f"Scan lookup failed: {str(e)}"}), 500


# -----------------------------
# 🔥 SCAN HISTORY ENDPOINT
# -----------------------------
@app.route("/latest_scan", methods=["GET"])
def latest_scan():
    """Get latest scan - client sends ?after=<timestamp>"""
    after = request.args.get("after", type=float) or 0.0

    if not LATEST_SCANS:
        return jsonify({"found": False})

    item = LATEST_SCANS[0]
    if item["ts"] <= after:
        return jsonify({"found": False})

    return jsonify({"found": True, "scan": item})


# -----------------------------
# BINARY EYE SCAN ENDPOINT (UPDATED WITH HISTORY)
# -----------------------------
@app.route("/scan", methods=["POST"])
def scan_receiver():
    """
    Binary Eye sends something like:
    {"content":"9780316346627","raw":"...","format":"EAN_13","timestamp":"..."}
    We'll return the extracted scanned text + store in history.
    """
    data = request.get_json(silent=True) or {}
    scanned = data.get("content") or data.get("text") or data.get("barcode") or ""
    scanned = str(scanned).strip()

    if not scanned:
        # sometimes Binary Eye sends raw string
        raw = request.data.decode("utf-8", errors="ignore").strip()
        try:
            j = json.loads(raw)
            scanned = (j.get("content") or j.get("text") or "").strip()
        except:
            scanned = raw

    scanned = scanned.strip()
    if scanned:
        # 🔥 STORE IN SCAN HISTORY
        LATEST_SCANS.appendleft({
            "value": scanned,
            "ts": time.time()
        })
        beep_ok()
        return ok({"scanned": scanned}, "scan_received")

    return err("no_scan_data", 400)


# =========================================================
# BOOKS CRUD (original endpoints kept for backward compat)
# =========================================================
@app.route("/books/add", methods=["POST"])
def add_book():
    payload = request.get_json(silent=True) or {}

    book_id = norm_id(payload.get("book_id"))
    book_name = (payload.get("book_name") or "").strip()
    author = (payload.get("author") or "").strip()
    department = (payload.get("department") or "").strip()
    available_copies = safe_int(payload.get("available_copies"), 0)

    if not book_id:
        return err("book_id_required")
    if not book_name:
        return err("book_name_required")

    existing = get_book(book_id)
    if existing:
        new_copies = safe_int(existing.get("available_copies"), 0) + available_copies
        db.collection(COL_BOOKS).document(book_id).update({
            "book_name": book_name or existing.get("book_name"),
            "author": author or existing.get("author"),
            "department": department or existing.get("department"),
            "available_copies": new_copies,
            "updated_at": now_iso()
        })
        beep_ok()
        return ok({"book_id": book_id, "available_copies": new_copies}, "book_updated_existing")

    db.collection(COL_BOOKS).document(book_id).set({
        "book_id": book_id,
        "book_name": book_name,
        "author": author,
        "department": department,
        "available_copies": available_copies,
        "created_at": now_iso(),
        "updated_at": now_iso()
    })
    beep_ok()
    return ok({"book_id": book_id}, "book_added")


@app.route("/books/list", methods=["GET"])
def list_books():
    dept = (request.args.get("department") or "").strip()
    q = db.collection(COL_BOOKS)
    if dept:
        q = q.where("department", "==", dept)
    docs = q.stream()
    out = [d.to_dict() for d in docs]
    return ok(out, "books_list")


@app.route("/books/get/<book_id>", methods=["GET"])
def get_book_api(book_id):
    book_id = norm_id(book_id)
    b = get_book(book_id)
    if not b:
        return err("book_not_found", 409)
    return ok(b, "book_found")


@app.route("/books/edit/<book_id>", methods=["PUT"])
def edit_book(book_id):
    book_id = norm_id(book_id)
    b = get_book(book_id)
    if not b:
        return err("book_not_found", 404)

    payload = request.get_json(silent=True) or {}
    update = {}

    for k in ["book_name", "author", "department"]:
        if payload.get(k) is not None:
            update[k] = str(payload.get(k)).strip()

    if payload.get("available_copies") is not None:
        update["available_copies"] = safe_int(payload.get("available_copies"), b.get("available_copies", 0))

    if not update:
        return err("no_fields_to_update")

    update["updated_at"] = now_iso()
    db.collection(COL_BOOKS).document(book_id).update(update)
    beep_ok()
    return ok({"book_id": book_id, "updated": update}, "book_updated")


@app.route("/books/delete/<book_id>", methods=["DELETE"])
def delete_book(book_id):
    book_id = norm_id(book_id)
    b = get_book(book_id)
    if not b:
        return err("book_not_found", 404)

    # Optional safety: block delete if active issue exists
    active = db.collection(COL_TXN).where("book_id", "==", book_id).where("status", "==", "ISSUED").limit(1).stream()
    if any(True for _ in active):
        return err("cannot_delete_book_active_issue_exists", 409)

    db.collection(COL_BOOKS).document(book_id).delete()
    beep_ok()
    return ok({"book_id": book_id}, "book_deleted")


# =========================================================
# STUDENTS CRUD + EXCEL UPLOAD
# =========================================================
@app.route("/students/add", methods=["POST"])
def add_student():
    payload = request.get_json(silent=True) or {}

    roll_no = norm_id(payload.get("roll_no"))
    reg_no = (payload.get("reg_no") or "").strip()
    name = (payload.get("name") or "").strip()
    department = (payload.get("department") or "").strip()
    academic_year = (payload.get("academic_year") or "").strip()
    email = (payload.get("email") or "").strip().lower()

    # validate required fields
    if not roll_no:
        return err("roll_no_required")
    if not name:
        return err("name_required")

    # validate email if provided (and require valid format)
    if "email" in payload and payload.get("email") is not None:
        if not is_valid_email(payload.get("email")):
            return err("valid_email_required")

    db.collection(COL_STUDENTS).document(roll_no).set({
        "roll_no": roll_no,
        "reg_no": reg_no,
        "name": name,
        "department": department,
        "academic_year": academic_year,
        "email": email,
        "created_at": now_iso(),
        "updated_at": now_iso()
    }, merge=True)
    beep_ok()
    return ok({"roll_no": roll_no}, "student_added_or_updated")


@app.route("/students/list", methods=["GET"])
def list_students():
    dept = (request.args.get("department") or "").strip()
    q = db.collection(COL_STUDENTS)
    if dept:
        q = q.where("department", "==", dept)
    docs = q.stream()
    out = [d.to_dict() for d in docs]
    return ok(out, "students_list")


@app.route("/students/get/<roll_no>", methods=["GET"])
def get_student_api(roll_no):
    roll_no = norm_id(roll_no)
    s = get_student(roll_no)
    if not s:
        return err("student_not_found", 404)
    return ok(s, "student_found")


@app.route("/students/edit/<roll_no>", methods=["PUT"])
def edit_student(roll_no):
    roll_no = norm_id(roll_no)
    s = get_student(roll_no)
    if not s:
        return err("student_not_found", 404)

    payload = request.get_json(silent=True) or {}

    # validate email if present
    if "email" in payload and payload.get("email") is not None:
        if not is_valid_email(payload.get("email")):
            return err("valid_email_required")

    update = {}
    for k in ["reg_no", "name", "department", "academic_year", "email"]:
        if payload.get(k) is not None:
            update[k] = str(payload.get(k)).strip()

    if not update:
        return err("no_fields_to_update")

    update["updated_at"] = now_iso()
    db.collection(COL_STUDENTS).document(roll_no).update(update)
    beep_ok()
    return ok({"roll_no": roll_no, "updated": update}, "student_updated")


@app.route("/students/delete/<roll_no>", methods=["DELETE"])
def delete_student(roll_no):
    roll_no = norm_id(roll_no)
    s = get_student(roll_no)
    if not s:
        return err("student_not_found", 404)

    active = db.collection(COL_TXN).where("roll_no", "==", roll_no).where("status", "==", "ISSUED").limit(1).stream()
    if any(True for _ in active):
        return err("cannot_delete_student_active_issue_exists", 409)

    db.collection(COL_STUDENTS).document(roll_no).delete()
    beep_ok()
    return ok({"roll_no": roll_no}, "student_deleted")


@app.route("/students/upload_excel", methods=["POST"])
def upload_students_excel():
    if "file" not in request.files:
        return err("file_required")

    f = request.files["file"]
    if not f.filename.lower().endswith((".xlsx", ".xls")):
        return err("upload_xlsx_only")

    df = pd.read_excel(f)
    df.columns = [c.strip().lower() for c in df.columns]

    # updated required list to include email
    required = ["roll_no", "reg_no", "name", "department", "academic_year", "email"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        return err("missing_columns", extra={"missing": missing})

    inserted = 0
    updated = 0
    errors = []

    for idx, row in df.iterrows():
        roll_no = norm_id(row.get("roll_no"))
        name = str(row.get("name") or "").strip()
        email = str(row.get("email") or "").strip().lower()

        # require roll_no, name and email for each row
        if not roll_no or not name or not email:
            errors.append({
                "row": int(idx) + 2,
                "error": "roll_no / name / email missing"
            })
            continue

        # validate email format
        if not is_valid_email(email):
            errors.append({
                "row": int(idx) + 2,
                "error": "invalid_email_format"
            })
            continue

        doc_ref = db.collection(COL_STUDENTS).document(roll_no)
        exists = doc_ref.get().exists

        doc_ref.set({
            "roll_no": roll_no,
            "reg_no": str(row.get("reg_no") or "").strip(),
            "name": name,
            "department": str(row.get("department") or "").strip(),
            "academic_year": str(row.get("academic_year") or "").strip(),
            "email": email,
            "updated_at": now_iso(),
            "created_at": now_iso() if not exists else firestore.DELETE_FIELD
        }, merge=True)

        if exists:
            updated += 1
        else:
            inserted += 1

    beep_ok()
    return ok({
        "inserted": inserted,
        "updated": updated,
        "errors": errors[:50]  # keep short
    }, "students_excel_uploaded")




# =========================================================
# 👨‍🏫 STAFF REGISTRY (NEW)
# staff_reg_no = document id
# =========================================================
def get_staff(staff_reg_no: str):
    doc = db.collection(COL_STAFF).document(staff_reg_no).get()
    return doc.to_dict() if doc.exists else None


@app.route("/staff/add", methods=["POST"])
def add_staff():
    payload = request.get_json(silent=True) or {}

    staff_reg_no = norm_id(payload.get("staff_reg_no"))
    staff_name = (payload.get("staff_name") or "").strip()
    department = (payload.get("department") or "").strip()
    designation = (payload.get("designation") or "").strip()   # ✅ NEW
    email = (payload.get("email") or "").strip().lower()

    if not staff_reg_no:
        return err("staff_reg_no_required")
    if not staff_name:
        return err("staff_name_required")
    if not designation:                                       # ✅ NEW required
        return err("designation_required")
    if not email or not is_valid_email(email):
        return err("valid_email_required")

    db.collection(COL_STAFF).document(staff_reg_no).set({
        "staff_reg_no": staff_reg_no,
        "staff_name": staff_name,
        "department": department,
        "designation": designation,                            # ✅ NEW
        "email": email,
        "created_at": now_iso(),
        "updated_at": now_iso()
    }, merge=True)

    beep_ok()
    return ok({"staff_reg_no": staff_reg_no}, "staff_added_or_updated")


@app.route("/staff/list", methods=["GET"])
def list_staff():
    dept = (request.args.get("department") or "").strip()
    q = db.collection(COL_STAFF)
    if dept:
        q = q.where("department", "==", dept)
    docs = q.stream()
    out = [d.to_dict() for d in docs]
    return ok(out, "staff_list")


@app.route("/staff/get/<staff_reg_no>", methods=["GET"])
def get_staff_api(staff_reg_no):
    staff_reg_no = norm_id(staff_reg_no)
    st = get_staff(staff_reg_no)
    if not st:
        return err("staff_not_found", 404)
    return ok(st, "staff_found")


@app.route("/staff/edit/<staff_reg_no>", methods=["PUT"])
def edit_staff(staff_reg_no):
    staff_reg_no = norm_id(staff_reg_no)
    st = get_staff(staff_reg_no)
    if not st:
        return err("staff_not_found", 404)

    payload = request.get_json(silent=True) or {}
    update = {}
    
    if "email" in payload:
        if not is_valid_email(payload.get("email")):
            return err("valid_email_required")
        update["email"] = payload.get("email").strip().lower()
    
    for k in ["staff_name", "department", "designation"]:   # ✅ add designation
        if payload.get(k) is not None:
            update[k] = str(payload.get(k) or "").strip()

    if not update:
        return err("no_fields_to_update")

    update["updated_at"] = now_iso()
    db.collection(COL_STAFF).document(staff_reg_no).update(update)
    beep_ok()
    return ok({"staff_reg_no": staff_reg_no, "updated": update}, "staff_updated")


@app.route("/staff/delete/<staff_reg_no>", methods=["DELETE"])
def delete_staff(staff_reg_no):
    staff_reg_no = norm_id(staff_reg_no)
    st = get_staff(staff_reg_no)
    if not st:
        return err("staff_not_found", 404)

    db.collection(COL_STAFF).document(staff_reg_no).delete()
    beep_ok()
    return ok({"staff_reg_no": staff_reg_no}, "staff_deleted")

@app.route("/staff/upload_excel", methods=["POST"])
def upload_staff_excel():
    if "file" not in request.files:
        return err("file_required")

    f = request.files["file"]
    if not f.filename.lower().endswith((".xlsx", ".xls")):
        return err("upload_xlsx_only")

    df = pd.read_excel(f)
    df.columns = [c.strip().lower() for c in df.columns]

    required = ["staff_reg_no", "staff_name", "department", "designation", "email"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        return err("missing_columns", extra={"missing": missing})

    inserted = 0
    updated = 0
    errors = []

    for idx, row in df.iterrows():
        staff_reg_no = norm_id(row.get("staff_reg_no"))
        staff_name = str(row.get("staff_name") or "").strip()
        department = str(row.get("department") or "").strip()
        designation = str(row.get("designation") or "").strip()
        email = str(row.get("email") or "").strip().lower()

        if not staff_reg_no or not staff_name or not designation or not email:
            errors.append({"row": int(idx) + 2, "error": "staff_reg_no / staff_name / designation / email missing"})
            continue

        if not is_valid_email(email):
            errors.append({"row": int(idx) + 2, "error": "invalid_email_format"})
            continue

        doc_ref = db.collection(COL_STAFF).document(staff_reg_no)
        exists = doc_ref.get().exists

        doc_ref.set({
            "staff_reg_no": staff_reg_no,
            "staff_name": staff_name,
            "department": department,
            "designation": designation,      # ✅ NEW
            "email": email,
            "updated_at": now_iso(),
            "created_at": now_iso() if not exists else firestore.DELETE_FIELD
        }, merge=True)

        if exists:
            updated += 1
        else:
            inserted += 1

    beep_ok()
    return ok({"inserted": inserted, "updated": updated, "errors": errors[:50]}, "staff_excel_uploaded")




# -------------------------
# 👨‍🏫 STAFF EXPORT
# -------------------------
STAFF_COLS = ["staff_reg_no", "staff_name", "department", "designation", "email"]


@app.route("/export/staff", methods=["GET"])
def export_staff_all():
    try:
        docs = db.collection(COL_STAFF).stream()
        rows = []
        for d in docs:
            r = d.to_dict() or {}
            r["staff_reg_no"] = r.get("staff_reg_no") or d.id
            rows.append(r)
        
        df = _pick_cols(rows, STAFF_COLS)
        path = export_df_to_excel(df, f"STAFF_ALL_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={
            "reason": str(e),
            "export_dir": str(EXPORT_DIR),
            "hint": "Install openpyxl: pip install openpyxl OR check folder permission"
        })


@app.route("/export/staff/<department>", methods=["GET"])
def export_staff_dept(department):
    try:
        department = str(department).strip()
        docs = db.collection(COL_STAFF).where("department", "==", department).stream()

        rows = []
        for d in docs:
            r = d.to_dict() or {}
            r["staff_reg_no"] = r.get("staff_reg_no") or d.id
            rows.append(r)

        df = _pick_cols(rows, STAFF_COLS)
        path = export_df_to_excel(df, f"STAFF_{department}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)

    except Exception as e:
        return err("export_failed", 500, extra={
            "reason": str(e),
            "export_dir": str(EXPORT_DIR),
            "hint": "Install openpyxl: pip install openpyxl OR check folder permission"
        })


# =========================================================
# 🔥 UPDATED: TRANSACTIONS: ISSUE / RETURN WITH DUE DATES + STUDENT LIMIT
# =========================================================
@app.route("/txn/issue", methods=["POST"])
def issue_book():
    """
    Issue a book to a student.
    ✅ NEW: Generates PDF receipt and sends email with attachment
    """
    payload = request.get_json(silent=True) or {}
    roll_no = norm_id(payload.get("roll_no"))
    staff_reg_no = norm_id(payload.get("staff_reg_no"))
    book_id = norm_id(payload.get("book_id"))

    if not book_id:
        return err("book_id_required")

    if not roll_no and not staff_reg_no:
        return err("roll_no_or_staff_reg_no_required")

    # ✅ member resolver (Student OR Staff)
    member_type = "STAFF" if staff_reg_no else "STUDENT"
    member_id = staff_reg_no if staff_reg_no else roll_no

    member = get_staff(member_id) if member_type == "STAFF" else get_student(member_id)
    if not member:
        return err("staff_not_found" if member_type == "STAFF" else "student_not_found", 404)

    b = get_book(book_id)
    if not b:
        return err("book_not_registered", 404)

    if safe_int(b.get("available_copies"), 0) <= 0:
        return err("no_copies_available", 409)

    # ✅ LIMIT: student max 3 active issues (staff no limit by default)
    if member_type == "STUDENT":
        active_issues = db.collection(COL_TXN) \
            .where("member_type", "==", "STUDENT") \
            .where("member_id", "==", member_id) \
            .where("status", "==", "ISSUED") \
            .stream()

        active_count = sum(1 for _ in active_issues)

        if active_count >= MAX_ISSUED_PER_STUDENT:
            return err(
                f"Reached your limit ({MAX_ISSUED_PER_STUDENT}). Return your book to borrow again.",
                409,
                extra={"code": "limit_reached", "active_issued": active_count, "limit": MAX_ISSUED_PER_STUDENT}
            )

    existing = db.collection(COL_TXN)\
        .where("member_type", "==", member_type)\
        .where("member_id", "==", member_id)\
        .where("book_id", "==", book_id)\
        .where("status", "==", "ISSUED")\
        .limit(1).stream()
    if any(True for _ in existing):
        return err("already_issued_to_same_member", 409)

    # 🔥 CALCULATE DUE DATE (14 days)
    issued_dt = datetime.now()
    due_dt = issued_dt + timedelta(days=ISSUE_DURATION_DAYS)
    issued_at = issued_dt.strftime("%Y-%m-%d %H:%M:%S")
    due_date = due_dt.strftime("%Y-%m-%d")  # Store as YYYY-MM-DD

    # ✅ 1) FIRST: Save transaction to database (CRITICAL)
    txn_ref = db.collection(COL_TXN).document()
    txn_ref.set({
        "txn_id": txn_ref.id,

        # ✅ unified member fields
        "member_type": member_type,      # STUDENT / STAFF
        "member_id": member_id,          # roll_no / staff_reg_no
        "member_name": member.get("name") or member.get("staff_name") or "",
        "member_department": member.get("department") or "",

        # ✅ keep legacy fields for older UI compatibility
        "roll_no": member_id if member_type == "STUDENT" else "",
        "staff_reg_no": member_id if member_type == "STAFF" else "",
        "student_name": member.get("name") if member_type == "STUDENT" else "",
        "student_department": member.get("department") if member_type == "STUDENT" else "",

        "book_id": book_id,
        "book_name": b.get("book_name"),
        "book_department": b.get("department"),
        "status": "ISSUED",
        "issued_at": issued_at,     # Full timestamp
        "due_date": due_date,       # YYYY-MM-DD for overdue calc
        "returned_at": ""
    })

    # Update book availability
    db.collection(COL_BOOKS).document(book_id).update({
        "available_copies": safe_int(b.get("available_copies"), 0) - 1,
        "updated_at": now_iso()
    })

    # ✅ 2) THEN: Generate PDF and send email (OPTIONAL - won't break if fails)
    mail_status = "not_sent"
    pdf_file = None
    
    if member_type == "STUDENT" and is_valid_email(member.get("email")):
        try:
            # Prepare issue data for PDF generation
            issue_data = {
                "student_name": member.get("name", ""),
                "roll_no": member_id,
                "reg_no": member.get("reg_no", ""),
                "dept": member.get("department", ""),
                "email": member.get("email"),
                "book_id": book_id,
                "title": b.get("book_name", ""),
                "author": b.get("author", "Unknown Author"),
                "issued_on": issued_dt.strftime("%Y-%m-%d %H:%M"),
                "due_on": due_date,
                "issued_by": payload.get("issued_by", "Admin"),
            }

            # Call email automation module
            if send_issue_receipt is None:
                mail_status = "email_automation_missing"
                pdf_file = None
            else:
                result = send_issue_receipt(issue_data)
                mail_status = result.get("mail")
                pdf_file = result.get("pdf")

        except Exception as e:
            # Log error but don't fail the transaction
            mail_status = f"failed: {str(e)}"
            print(f"[EMAIL ERROR] {e} - app.py:1262")  # Log for debugging
    
    beep_ok()
    
    return ok({
        "txn_id": txn_ref.id,
        "due_date": due_date,
        "mail": mail_status,  # ✅ NEW: Email status
        "pdf": pdf_file       # ✅ NEW: PDF file path
    }, "book_issued")


@app.route("/txn/return", methods=["POST"])
def return_book():
    payload = request.get_json(silent=True) or {}
    roll_no = norm_id(payload.get("roll_no"))
    staff_reg_no = norm_id(payload.get("staff_reg_no"))
    book_id = norm_id(payload.get("book_id"))

    if not book_id:
        return err("book_id_required")

    if not roll_no and not staff_reg_no:
        return err("roll_no_or_staff_reg_no_required")

    member_type = "STAFF" if staff_reg_no else "STUDENT"
    member_id = staff_reg_no if staff_reg_no else roll_no

    b = get_book(book_id)
    if not b:
        return err("book_not_registered", 404)

    q = db.collection(COL_TXN)\
        .where("member_type", "==", member_type)\
        .where("member_id", "==", member_id)\
        .where("book_id", "==", book_id)\
        .where("status", "==", "ISSUED")\
        .limit(1).stream()

    txn_doc = None
    for d in q:
        txn_doc = d
        break

    if not txn_doc:
        return err("no_active_issue_found", 404)

    db.collection(COL_TXN).document(txn_doc.id).update({
        "status": "RETURNED",
        "returned_at": now_iso()
    })

    db.collection(COL_BOOKS).document(book_id).update({
        "available_copies": safe_int(b.get("available_copies"), 0) + 1,
        "updated_at": now_iso()
    })

    # 📧 Email automation (RETURN)
    mail_status = ""
    try:
        if member_type == "STUDENT":
            st = get_student(member_id)
            to_mail = st.get("email") if st else ""
            name = st.get("name") if st else ""
        else:
            stf = get_staff(member_id)
            to_mail = stf.get("email") if stf else ""
            name = stf.get("staff_name") if stf else ""

        if is_valid_email(to_mail):
            send_email(
                to_mail,
                "Library Book Returned",
                (
                    f"Hi {name},\n\n"
                    f"Book returned successfully.\n"
                    f"Book ID: {book_id}\n"
                    f"Book Name: {b.get('book_name')}\n"
                    f"Returned At: {now_iso()}\n\n"
                    "Thanks!\n"
                    "KSKCET Library"
                )
            )
            mail_status = f"Mail sent to {to_mail}"
        else:
            mail_status = "Invalid or missing email"
    except Exception as e:
        print("RETURN EMAIL ERROR: - app.py:1349", str(e))
        mail_status = "Mail failed"

    beep_ok()
    return ok({"txn_id": txn_doc.id, "mail": mail_status}, "book_returned")


@app.route("/txn/list", methods=["GET"])
def list_txn():
    status = (request.args.get("status") or "").strip()
    q = db.collection(COL_TXN)
    if status:
        q = q.where("status", "==", status)
    docs = q.stream()
    
    # 🔥 NEW: Add is_overdue to each transaction
    rows = []
    for d in docs:
        r = d.to_dict()
        r["is_overdue"] = calc_is_overdue(r.get("status"), r.get("due_date"))
        rows.append(r)
    
    return ok(rows, "transactions_list")


# ------------------------- 
# 📚 BOOKS EXPORT (UPDATED WITH _pick_cols)
# -------------------------
BOOK_COLS = ["book_id", "book_name", "author", "department", "available_copies"]


@app.route("/export/books", methods=["GET"])
def export_books_all():
    try:
        docs = db.collection(COL_BOOKS).stream()
        rows = []
        for d in docs:
            b = d.to_dict() or {}
            # normalize book_id always
            b["book_id"] = b.get("book_id") or d.id
            rows.append(b)

        df = _pick_cols(rows, BOOK_COLS, defaults={"available_copies": 0})
        path = export_df_to_excel(df, f"BOOKS_ALL_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={"reason": str(e), "export_dir": str(EXPORT_DIR), "hint": "Install openpyxl: pip install openpyxl OR check folder permission"}) 


@app.route("/export/books/<department>", methods=["GET"])
def export_books_dept(department):
    try:
        department = str(department).strip()
        docs = db.collection(COL_BOOKS).where("department", "==", department).stream()

        rows = []
        for d in docs:
            b = d.to_dict() or {}
            b["book_id"] = b.get("book_id") or d.id
            rows.append(b)

        df = _pick_cols(rows, BOOK_COLS, defaults={"available_copies": 0})
        path = export_df_to_excel(df, f"BOOKS_{department}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={"reason": str(e), "export_dir": str(EXPORT_DIR), "hint": "Install openpyxl: pip install openpyxl OR check folder permission"})


# ------------------------- 
# 🎓 STUDENTS EXPORT (UPDATED WITH _pick_cols)
# -------------------------
STUDENT_COLS = ["roll_no", "reg_no", "name", "department", "academic_year", "email"]


@app.route("/export/students", methods=["GET"])
def export_students_all():
    try:
        docs = db.collection(COL_STUDENTS).stream()
        rows = []
        for d in docs:
            s = d.to_dict() or {}
            s["roll_no"] = s.get("roll_no") or d.id
            rows.append(s)

        df = _pick_cols(rows, STUDENT_COLS)
        path = export_df_to_excel(df, f"STUDENTS_ALL_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={"reason": str(e), "export_dir": str(EXPORT_DIR), "hint": "Install openpyxl: pip install openpyxl OR check folder permission"})


@app.route("/export/students/<department>", methods=["GET"])
def export_students_dept(department):
    try:
        department = str(department).strip()
        docs = db.collection(COL_STUDENTS).where("department", "==", department).stream()

        rows = []
        for d in docs:
            s = d.to_dict() or {}
            s["roll_no"] = s.get("roll_no") or d.id
            rows.append(s)

        df = _pick_cols(rows, STUDENT_COLS)
        path = export_df_to_excel(df, f"STUDENTS_{department}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx")
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={"reason": str(e), "export_dir": str(EXPORT_DIR), "hint": "Install openpyxl: pip install openpyxl OR check folder permission"})



# -------------------------
# 🔄 TRANSACTIONS EXPORT (FIXED - no firestore index needed)
# -------------------------
TXN_COLS = [
    "txn_id",
    "roll_no",
    "student_name",
    "student_department",
    "book_id",
    "book_name",
    "book_department",
    "status",
    "issued_at",
    "due_date",
    "returned_at",
    "is_overdue"
]
@app.route("/export/transactions", methods=["GET"])
def export_transactions_all():
    """
    Optional query params:
      /export/transactions?status=ISSUED
      /export/transactions?status=RETURNED
      /export/transactions?roll_no=21CS001
      /export/transactions?book_id=9780316346627
    """
    try:
        status_q = (request.args.get("status") or "").strip().upper()
        roll_q = norm_id(request.args.get("roll_no") or "")
        book_q = norm_id(request.args.get("book_id") or "")
        # ✅ IMPORTANT: stream all (no where => no index problems)
        docs = db.collection(COL_TXN).stream()
        rows = []
        for d in docs:
            t = d.to_dict() or {}
            t["txn_id"] = t.get("txn_id") or d.id
            # Normalize important IDs (avoid mismatch due to spaces)
            t_roll = norm_id(t.get("roll_no") or "")
            t_book = norm_id(t.get("book_id") or "")
            t_status = (t.get("status") or "").strip().upper()
            # ✅ apply filters in python
            if status_q and t_status != status_q:
                continue
            if roll_q and t_roll != roll_q:
                continue
            if book_q and t_book != book_q:
                continue
            # overdue calc
            t["is_overdue"] = calc_is_overdue(t_status, t.get("due_date"))
            rows.append(t)
        if not rows:
            return err("no_transactions_found", 404, extra={
                "hint": "No matching transactions. Try without filters: /export/transactions"
            })
        df = _pick_cols(rows, TXN_COLS)
        fname = f"TRANSACTIONS_{status_q or 'ALL'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        path = export_df_to_excel(df, fname)
        return send_export(path)
    except Exception as e:
        return err("export_failed", 500, extra={
            "reason": str(e),
            "export_dir": str(EXPORT_DIR),
            "hint": "Check folder permission or install openpyxl"
        })
# Optional: nice shortcut route
@app.route("/export/transactions/<status>", methods=["GET"])
def export_transactions_by_status(status):
    # redirect internally using python filter (no firestore where)
    request_args = request.args.to_dict(flat=True)
    request_args["status"] = str(status).strip().upper()
    class _Args:
        def __init__(self, d): self._d = d
        def get(self, k, default=None): return self._d.get(k, default)
    orig_args = request.args
    try:
        request.args = _Args(request_args)
        return export_transactions_all()
    finally:
        request.args = orig_args



# 🔥 NEW: EXPORT MANAGEMENT ENDPOINTS
@app.route("/exports/list", methods=["GET"])
def list_exports():
    files = sorted(EXPORT_DIR.glob("*.xlsx"), key=lambda p: p.stat().st_mtime, reverse=True)
    return ok([{"name": f.name, "path": str(f)} for f in files[:50]], "exports_list")


@app.route("/exports/open/<n>", methods=["GET"])
def open_export(name):
    safe = os.path.basename(name)  # prevent path traversal
    path = EXPORT_DIR / safe
    if not path.exists():
        return err("file_not_found", 404)
    return send_export(str(path))


# =========================================================
# 📊 DASHBOARD API
# =========================================================
@app.route("/api/dashboard/summary", methods=["GET"])
def api_dashboard_summary():
    # Total students
    total_students = sum(1 for _ in db.collection(COL_STUDENTS).stream())
    
    # Total books (sum of available + issued = total copies)
    total_books = 0
    for d in db.collection(COL_BOOKS).stream():
        b = d.to_dict() or {}
        total_books += int(b.get("available_copies") or 0)
    
    # Active borrowed books (ISSUED)
    active_borrow = sum(
        1 for _ in db.collection(COL_TXN)
        .where("status", "==", "ISSUED")
        .stream()
    )
    
    return jsonify({
        "success": True,
        "total_students": total_students,
        "total_books": total_books,
        "active_borrow": active_borrow
    })


@app.route("/api/books/isbn/<isbn>", methods=["GET"])
def get_book_by_isbn(isbn):
    """
    🔎 ISBN Lookup Endpoint
    First checks local DB, then falls back to OpenLibrary API
    """
    try:
        isbn = str(isbn).strip()
        
        # 🔎 First: Check local database
        doc = db.collection("books").where("isbn", "==", isbn).limit(1).stream()
        for d in doc:
            data = d.to_dict()
            return jsonify({
                "status": "ok",
                "source": "database",
                "data": {
                    "book_id": d.id,
                    "title": data.get("title"),
                    "author": data.get("author"),
                    "department": data.get("department"),
                    "copies": data.get("available_copies", 1),
                    "isbn": data.get("isbn")
                }
            })
        
        # 🌐 Else: OpenLibrary fallback
        url = "https://openlibrary.org/api/books"
        res = requests.get(url, params={
            "bibkeys": f"ISBN:{isbn}",
            "format": "json",
            "jscmd": "data"
        }, timeout=5)
        
        data = res.json()
        key = f"ISBN:{isbn}"
        
        if key not in data:
            return jsonify({
                "status": "error",
                "message": "Book not registered"
            }), 404
        
        book = data[key]
        
        # Extract authors
        authors = book.get("authors", [])
        author_names = ", ".join(a.get("name", "") for a in authors if a.get("name"))
        
        return jsonify({
            "status": "ok",
            "source": "openlibrary",
            "data": {
                "title": book.get("title", "Unknown Title"),
                "author": author_names or "Unknown Author",
                "isbn": isbn,
                "publisher": ", ".join(p.get("name", "") for p in book.get("publishers", []) if p.get("name")),
                "publish_date": book.get("publish_date", ""),
                "cover": book.get("cover", {}).get("medium", "")
            }
        })
        
    except requests.Timeout:
        return jsonify({
            "status": "error",
            "message": "OpenLibrary API timeout"
        }), 504
    except requests.RequestException as e:
        return jsonify({
            "status": "error",
            "message": f"Network error: {str(e)}"
        }), 503
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500



@app.route("/health", methods=["GET"])
def health():
    return ok({"time": now_iso()}, "running")


@app.route("/debug/routes")
def debug_routes():
    return jsonify(sorted([str(r) for r in app.url_map.iter_rules()]))


# -----------------------------
# ✅ PRODUCTION SERVER WITH WAITRESS (EXE SAFE)
# -----------------------------
import socket

def pick_free_port(preferred=5000, max_tries=20):
    """Pick a free localhost port starting from preferred."""
    for p in range(preferred, preferred + max_tries):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            try: s.close()
            except Exception: pass
    return preferred

SERVER_PORT = pick_free_port(5000)

def run_server():
    """Run Waitress production WSGI server"""
    try:
        log_line(f"🚀 Starting Waitress server on http://127.0.0.1:{SERVER_PORT}")
        serve(app, host="0.0.0.0", port=SERVER_PORT, threads=8)
    except Exception as e:
        log_exc("WAITRESS_START_ERROR", e)

def wait_server_ready(tries=80, delay=0.25):
    url = f"http://127.0.0.1:{SERVER_PORT}/health"
    for _ in range(tries):
        try:
            r = requests.get(url, timeout=1)
            if r.ok:
                return True
        except Exception:
            pass
        time.sleep(delay)
    log_line("❌ Server not ready at", url)
    return False

def open_in_browser(url: str):
    try:
        import webbrowser
        webbrowser.open(url)
        return True
    except Exception:
        return False

if __name__ == "__main__":
    # ✅ Start server
    threading.Thread(target=run_server, daemon=True).start()

    # ✅ Wait until /health is ready
    ready = wait_server_ready()

    url = f"http://127.0.0.1:{SERVER_PORT}/"
    if not ready:
        # Fallback: open browser so user can see error page/log
        log_line("⚠️ Opening in browser (server not ready). Check startup_error.log")
        open_in_browser(url)

    # ✅ Launch desktop UI with pywebview (fallback to browser if webview fails)
    try:
        webview.create_window(
            "KSKCET Library Management",
            url,
            width=1400,
            height=900
        )
        webview.start()
    except Exception as e:
        log_exc("WEBVIEW_ERROR", e)
        open_in_browser(url)
