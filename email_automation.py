"""
Email Automation Module for KSKCET Library Management System
Handles PDF receipt generation and email sending with attachments.

✅ UI Update (High-End Minimal Receipt)
- Removed table grids / heavy boxes
- Clean section dividers + right-aligned values
- Premium due-date badge (rounded, subtle)
"""

import os
import smtplib
from email.message import EmailMessage
from pathlib import Path
from datetime import datetime

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.lib import colors


# =========================================================
# PDF GENERATION
# =========================================================

def generate_issue_pdf(pdf_path: str, issue: dict) -> str:
    """Generate a premium-looking PDF receipt for a book issue."""
    pdf_path = str(Path(pdf_path))
    Path(pdf_path).parent.mkdir(parents=True, exist_ok=True)

    c = canvas.Canvas(pdf_path, pagesize=A4)
    W, H = A4

    margin = 40
    y = H - margin

    # Assets
    banner_logo_path = "assets/ksk logo.png"

    # -------------------------
    # Helpers
    # -------------------------
    def safe(v) -> str:
        return "" if v is None else str(v)

    def ensure_space(height_needed: float):
        """If not enough space on page, add a new page with a small header strip."""
        nonlocal y
        if y - height_needed < 70:
            c.showPage()
            # minimal strip on new page
            c.setFillColor(colors.HexColor("#003366"))
            c.rect(0, H - 40, W, 40, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont("Helvetica-Bold", 12)
            c.drawString(margin, H - 25, "KSKCET LIBRARY | RECEIPT (CONTINUED)")
            y = H - 70
            c.setFillColor(colors.black)

    def draw_header():
        """Sleek top header."""
        nonlocal y

        header_h = 85
        c.setFillColor(colors.HexColor("#003366"))
        c.rect(0, H - header_h, W, header_h, fill=1, stroke=0)

        # Logo (optional)
        try:
            banner = ImageReader(banner_logo_path)
            c.drawImage(banner, margin, H - header_h + 15, width=105, height=55, mask="auto")
        except Exception:
            pass

        # Title
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 22)
        c.drawString(margin + 125, H - 48, "KSKCET LIBRARY")

        c.setFont("Helvetica", 12)
        c.drawString(margin + 125, H - 66, "Book Issue Receipt")

        # Meta (right side)
        receipt_id = safe(issue.get("receipt_id"))
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(W - margin, H - 38, f"RECEIPT ID: {receipt_id}")
        c.setFont("Helvetica", 10)
        c.drawRightString(W - margin, H - 55, f"Generated: {datetime.now().strftime('%d-%m-%Y %H:%M:%S')}")

        c.setFillColor(colors.black)
        y = H - header_h - 25

    def draw_due_badge():
        """Premium due badge: rounded pill with a red accent."""
        nonlocal y
        due_txt = safe(issue.get("due_on"))
        ensure_space(70)

        badge_h = 44
        badge_w = W - 2 * margin
        radius = 10

        # subtle background
        c.setFillColor(colors.HexColor("#FFF5F5"))
        c.setStrokeColor(colors.HexColor("#FFF5F5"))
        c.roundRect(margin, y - badge_h, badge_w, badge_h, radius, fill=1, stroke=1)

        # red accent bar (left)
        c.setFillColor(colors.HexColor("#CC0000"))
        c.setStrokeColor(colors.HexColor("#CC0000"))
        c.roundRect(margin, y - badge_h, 10, badge_h, radius, fill=1, stroke=0)

        # text
        c.setFillColor(colors.HexColor("#CC0000"))
        c.setFont("Helvetica-Bold", 13)
        c.drawString(margin + 18, y - 28, "DUE DATE")

        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 13)
        c.drawRightString(W - margin - 12, y - 28, due_txt)

        y -= badge_h + 22
        c.setFillColor(colors.black)

    def draw_section_minimal(title: str, rows: list[list[str]]):
        """High-end minimal section: divider line + right-aligned values, no boxes."""
        nonlocal y

        line_height = 20
        section_title_gap = 10
        after_divider_gap = 18
        after_section_gap = 10

        ensure_space((len(rows) * line_height) + 70)

        # Section Title
        c.setFont("Helvetica-Bold", 13)
        c.setFillColor(colors.HexColor("#003366"))
        c.drawString(margin, y, title.upper())
        y -= section_title_gap

        # Divider line
        c.setStrokeColor(colors.HexColor("#DDDDDD"))
        c.setLineWidth(1)
        c.line(margin, y, W - margin, y)
        y -= after_divider_gap

        # Rows
        for label, value in rows:
            ensure_space(line_height + 10)

            label_clean = safe(label).strip()
            value_clean = safe(value).strip()

            # label
            c.setFont("Helvetica", 10.5)
            c.setFillColor(colors.HexColor("#6B7280"))  # cool gray
            c.drawString(margin, y, label_clean)

            # value
            if label_clean.lower() in ("due date", "due on", "due"):
                c.setFont("Helvetica-Bold", 11.5)
                c.setFillColor(colors.HexColor("#CC0000"))
            else:
                c.setFont("Helvetica-Bold", 11.5)
                c.setFillColor(colors.black)

            c.drawRightString(W - margin, y, value_clean)
            y -= line_height

        # reset
        c.setFillColor(colors.black)
        y -= after_section_gap

    # -------------------------
    # Build PDF
    # -------------------------
    draw_header()
    draw_due_badge()

    draw_section_minimal("Student Details", [
        ["Name", safe(issue.get("student_name"))],
        ["Roll No", safe(issue.get("roll_no"))],
        ["Register No", safe(issue.get("reg_no"))],
        ["Department", safe(issue.get("dept"))],
        ["Email", safe(issue.get("email"))],
    ])

    draw_section_minimal("Book Details", [
        ["Book ID", safe(issue.get("book_id"))],
        ["Title", safe(issue.get("title"))],
        ["Author", safe(issue.get("author"))],
    ])

    draw_section_minimal("Issue Details", [
        ["Issued On", safe(issue.get("issued_on"))],
        ["Due Date", safe(issue.get("due_on"))],
        ["Issued By", safe(issue.get("issued_by", "Admin"))],
    ])

    # Footer
    ensure_space(50)
    c.setFont("Helvetica-Oblique", 9.5)
    c.setFillColor(colors.HexColor("#6B7280"))
    c.drawString(margin, 30, "Note: Please return the book on or before the due date to avoid penalties.")
    c.setFillColor(colors.black)

    c.showPage()
    c.save()

    return pdf_path


# =========================================================
# EMAIL SENDING
# =========================================================

def _send_email_with_pdf(to_email: str, subject: str, body: str, pdf_path: str):
    """Internal: send email with PDF attachment via Gmail SMTP."""
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASS")

    if not smtp_user or not smtp_pass:
        raise RuntimeError("SMTP_USER / SMTP_PASS env variables not set (use Gmail App Password)")

    msg = EmailMessage()
    msg["From"] = smtp_user
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    pdf_file = Path(pdf_path)
    if not pdf_file.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    pdf_data = pdf_file.read_bytes()
    msg.add_attachment(pdf_data, maintype="application", subtype="pdf", filename=pdf_file.name)

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as server:
        server.ehlo()
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.send_message(msg)


# =========================================================
# MAIN PUBLIC FUNCTION
# =========================================================

def send_issue_receipt(issue: dict) -> dict:
    """Generate PDF receipt and send via email."""
    issue = dict(issue or {})
    issue["receipt_id"] = issue.get("receipt_id") or datetime.now().strftime("KSK-%Y%m%d-%H%M%S")

    # --------- STEP 1: GENERATE PDF ----------
    try:
        safe_roll = (issue.get("roll_no") or "student").replace("/", "_").replace("\\", "_")
        safe_book = (issue.get("book_id") or "book").replace("/", "_").replace("\\", "_")
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        pdf_filename = f"{safe_roll}_{safe_book}_{timestamp}.pdf"

        docs_dir = Path.home() / "Documents" / "KSKCET_Library_Receipts"
        docs_dir.mkdir(parents=True, exist_ok=True)

        pdf_path = str(docs_dir / pdf_filename)
        pdf_file = generate_issue_pdf(pdf_path, issue)

    except Exception as e:
        return {"pdf": None, "mail": f"failed: PDF generation error - {str(e)}"}

    # --------- STEP 2: SEND EMAIL ----------
    try:
        if not issue.get("email"):
            return {"pdf": pdf_file, "mail": "failed: Student email not provided"}

        subject = f"Library Book Issued | {issue.get('book_id')} | Due: {issue.get('due_on')}"

        body = (
            f"Hi {issue.get('student_name')},\n\n"
            f"Your book has been issued successfully.\n\n"
            f"Book Details:\n"
            f"  - Title: {issue.get('title')}\n"
            f"  - Book ID: {issue.get('book_id')}\n"
            f"  - Author: {issue.get('author', 'N/A')}\n\n"
            f"Issue Details:\n"
            f"  - Issued On: {issue.get('issued_on')}\n"
            f"  - Due Date: {issue.get('due_on')}\n\n"
            f"Please return the book on or before the due date to avoid penalties.\n\n"
            f"A PDF receipt is attached to this email for your records.\n\n"
            f"Thank you,\n"
            f"KSKCET Library\n"
            f"Issued by: {issue.get('issued_by', 'Admin')}\n"
            f"Receipt ID: {issue.get('receipt_id')}"
        )

        _send_email_with_pdf(
            to_email=issue["email"],
            subject=subject,
            body=body,
            pdf_path=pdf_file,
        )

        return {"pdf": pdf_file, "mail": "sent"}

    except Exception as e:
        return {"pdf": pdf_file, "mail": f"failed: {str(e)}"}


# =========================================================
# UTILITY FUNCTIONS
# =========================================================

def test_email_config() -> dict:
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASS")

    if not smtp_user or not smtp_pass:
        return {
            "configured": False,
            "smtp_user": smtp_user,
            "message": "SMTP_USER or SMTP_PASS not set in environment variables",
        }

    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=5) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_pass)

        return {
            "configured": True,
            "smtp_user": smtp_user,
            "message": "✅ Email configuration is valid and working",
        }

    except smtplib.SMTPAuthenticationError:
        return {
            "configured": False,
            "smtp_user": smtp_user,
            "message": "❌ SMTP Authentication failed. Check your Gmail App Password",
        }

    except Exception as e:
        return {
            "configured": False,
            "smtp_user": smtp_user,
            "message": f"❌ Email configuration error: {str(e)}",
        }


def validate_issue_data(issue: dict):
    required_fields = {
        "email": "Student email",
        "student_name": "Student name",
        "roll_no": "Roll number",
        "book_id": "Book ID",
        "title": "Book title",
        "issued_on": "Issue date",
        "due_on": "Due date",
    }

    missing = []
    for field, description in required_fields.items():
        if not issue.get(field):
            missing.append(description)

    if missing:
        return False, f"Missing required fields: {', '.join(missing)}"

    return True, "All required fields present"


# =========================================================
# TESTING / DEVELOPMENT
# =========================================================

if __name__ == "__main__":
    print("=" * 60)
    print("KSKCET Library - Email Automation Test")
    print("=" * 60)

    print("\n[Test 1] Checking email configuration...")
    config = test_email_config()
    print(f"  Configured: {config['configured']}")
    print(f"  SMTP User: {config.get('smtp_user')}")
    print(f"  Message: {config['message']}")

    if config["configured"]:
        print("\n[Test 2] Generating test PDF receipt...")
        test_issue = {
            "student_name": "Test Student",
            "roll_no": "TEST001",
            "reg_no": "REG2024001",
            "dept": "AIDS",
            "email": config["smtp_user"],
            "book_id": "BOOK001",
            "title": "Introduction to Programming",
            "author": "John Doe",
            "issued_on": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "due_on": datetime.now().strftime("%Y-%m-%d"),
            "issued_by": "Admin",
        }

        ok, msg = validate_issue_data(test_issue)
        print(f"  Data validation: {msg}")

        if ok:
            result = send_issue_receipt(test_issue)
            print(f"  Mail Status: {result['mail']}")
            print(f"  PDF Path: {result['pdf']}")

            if result["mail"] == "sent":
                print("\n✅ SUCCESS! Check your email for the test receipt.")
            else:
                print(f"\n❌ FAILED: {result['mail']}")
    else:
        print("\n⚠️  Email not configured. Set SMTP_USER and SMTP_PASS environment variables.")
        print("\nSteps to configure:")
        print("  1. Enable 2-Step Verification in Google Account")
        print("  2. Create Gmail App Password (16 digits)")
        print("  3. Set environment variables and restart terminal")
    print("\n" + "=" * 60)