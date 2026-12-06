import os
import sqlite3
import json
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    request,
    jsonify,
    render_template,
    session,
    redirect,
    url_for,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "waqar-electronics-cctv-secret-7860")

ADMIN_PIN = "7860"
OWNER_WHATSAPP = "03443306758"

# اگر آپ چاہتے ہیں کہ کمپیوٹر اور سسٹم ایک ہی فولڈر کا ڈیٹا استعمال کریں،
# تو انوائرمنٹ ویری ایبل WAQAR_DATA_DIR سیٹ کریں (ورنہ موجودہ فولڈر استعمال ہوگا)
DATA_DIR = os.environ.get("WAQAR_DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "waqar_ledger.db")
LEGACY_JSON_PATH = os.path.join(DATA_DIR, "data.json")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            pin TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS ledger_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            entry_type TEXT NOT NULL CHECK(entry_type IN ('debit', 'credit')),
            amount REAL NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name_en TEXT NOT NULL,
            name_ur TEXT NOT NULL,
            category_en TEXT DEFAULT 'CCTV & Electronics',
            category_ur TEXT DEFAULT 'سی سی ٹی وی اور الیکٹرانکس',
            price REAL NOT NULL,
            unit_en TEXT DEFAULT 'Unit',
            unit_ur TEXT DEFAULT 'عدد',
            updated_at TEXT NOT NULL
        )
    """)

    conn.commit()

    # اگر پہلے سے data.json موجود ہو تو ایک بار ڈیٹا امپورٹ کر لیں
    if os.path.exists(LEGACY_JSON_PATH):
        try:
            with open(LEGACY_JSON_PATH, "r", encoding="utf-8") as f:
                legacy = json.load(f)
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            for c in legacy.get("customers", []):
                phone = str(c.get("phone", "")).strip()
                name = str(c.get("name", "")).strip()
                pin = str(c.get("pin", "1234")).strip()
                if phone and name:
                    cur.execute(
                        "INSERT OR IGNORE INTO customers (name, phone, pin, created_at) VALUES (?, ?, ?, ?)",
                        (name, phone, pin, now_str),
                    )
            for p in legacy.get("products", []):
                name_en = str(p.get("name_en") or p.get("name") or "").strip()
                name_ur = str(p.get("name_ur") or name_en).strip()
                price = float(p.get("price", 0) or 0)
                if name_en:
                    cur.execute(
                        "SELECT id FROM products WHERE name_en = ?", (name_en,)
                    )
                    if not cur.fetchone():
                        cur.execute(
                            """INSERT INTO products
                               (name_en, name_ur, category_en, category_ur, price, unit_en, unit_ur, updated_at)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                name_en,
                                name_ur,
                                str(p.get("category_en", "CCTV & Electronics")),
                                str(p.get("category_ur", "سی سی ٹی وی اور الیکٹرانکس")),
                                price,
                                str(p.get("unit_en", "Unit")),
                                str(p.get("unit_ur", "عدد")),
                                now_str,
                            ),
                        )
            conn.commit()
        except Exception:
            pass

    # اگر پروڈکٹس خالی ہوں تو ابتدائی نمونے کی پروڈکٹس شامل کریں
    cur.execute("SELECT COUNT(*) AS cnt FROM products")
    if cur.fetchone()["cnt"] == 0:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sample_products = [
            ("2MP HD Bullet CCTV Camera", "2 میگا پکسل ایچ ڈی بلیٹ کیمرہ", "CCTV Cameras", "سی سی ٹی وی کیمرے", 4500, "Camera", "کیمرہ", now_str),
            ("8-Channel 1080p DVR", "8 چینل 1080p ڈی وی آر", "DVR / NVR", "ڈی وی آر / این وی آر", 12500, "Unit", "عدد", now_str),
            ("3+1 Coaxial CCTV Cable (Roll)", "3+1 کوکسیئل سی سی ٹی وی کیبل (رول)", "Cables & Power", "کیبل اور پاور", 14500, "Roll", "رول", now_str),
            ("1TB Surveillance Hard Drive", "1 ٹی بی سرویلنس ہارڈ ڈرائیو", "Storage", "اسٹوریج", 13500, "Drive", "ڈرائیو", now_str),
        ]
        cur.executemany(
            """INSERT INTO products
               (name_en, name_ur, category_en, category_ur, price, unit_en, unit_ur, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            sample_products,
        )
        conn.commit()

    conn.close()


init_db()


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return jsonify({"ok": False, "error": "Unauthorized / غیر مجاز رسائی"}), 401
        return f(*args, **kwargs)
    return decorated


def calculate_customer_ledger(conn, customer_id):
    rows = conn.execute(
        """SELECT id, entry_type, amount, note, created_at
           FROM ledger_entries
           WHERE customer_id = ?
           ORDER BY id DESC""",
        (customer_id,),
    ).fetchall()

    total_debit = 0.0
    total_credit = 0.0
    entries = []
    for r in rows:
        amt = float(r["amount"])
        if r["entry_type"] == "debit":
            total_debit += amt
        elif r["entry_type"] == "credit":
            total_credit += amt
        entries.append({
            "id": r["id"],
            "type": r["entry_type"],
            "amount": amt,
            "note": r["note"],
            "created_at": r["created_at"],
        })

    balance_due = round(total_debit - total_credit, 2)
    return {
        "total_debit": round(total_debit, 2),
        "total_credit": round(total_credit, 2),
        "balance_due": balance_due,
        "entries": entries,
    }


@app.route("/")
def home():
    products = []
    conn = get_db()
    p_rows = conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    for p in p_rows:
        products.append(dict(p))
    conn.close()
    return render_template(
        "index.html",
        owner_whatsapp=OWNER_WHATSAPP,
        products=products,
        is_admin=bool(session.get("is_admin")),
    )


@app.route("/waqar-owner-panel")
def owner_panel_page():
    return render_template(
        "index.html",
        owner_whatsapp=OWNER_WHATSAPP,
        open_admin_modal=True,
        is_admin=bool(session.get("is_admin")),
    )


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = request.get_json(silent=True) or {}
    pin = str(data.get("pin", "")).strip()
    if pin == ADMIN_PIN:
        session["is_admin"] = True
        return jsonify({"ok": True, "message": "Admin logged in"})
    return jsonify({"ok": False, "error": "Invalid Admin PIN / غلط پن کوڈ"}), 401


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("is_admin", None)
    return jsonify({"ok": True})


@app.route("/api/customer/login", methods=["POST"])
def customer_login():
    data = request.get_json(silent=True) or {}
    phone = str(data.get("phone", "")).strip()
    pin = str(data.get("pin", "")).strip()

    if not phone or not pin:
        return jsonify({"ok": False, "error": "Phone and PIN are required / فون نمبر اور پن ضروری ہے"}), 400

    conn = get_db()
    cust = conn.execute(
        "SELECT id, name, phone, created_at FROM customers WHERE phone = ? AND pin = ?",
        (phone, pin),
    ).fetchone()

    if not cust:
        conn.close()
        return jsonify({"ok": False, "error": "Invalid phone or PIN / غلط نمبر یا پن"}), 401

    ledger = calculate_customer_ledger(conn, cust["id"])
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()

    return jsonify({
        "ok": True,
        "customer": {
            "id": cust["id"],
            "name": cust["name"],
            "phone": cust["phone"],
        },
        "ledger": ledger,
        "products": products,
        "owner_whatsapp": OWNER_WHATSAPP,
    })


@app.route("/api/admin/overview", methods=["GET"])
@admin_required
def admin_overview():
    conn = get_db()
    cust_rows = conn.execute("SELECT id, name, phone, pin, created_at FROM customers ORDER BY id DESC").fetchall()
    customers_list = []
    for c in cust_rows:
        led = calculate_customer_ledger(conn, c["id"])
        customers_list.append({
            "id": c["id"],
            "name": c["name"],
            "phone": c["phone"],
            "pin": c["pin"],
            "created_at": c["created_at"],
            "total_debit": led["total_debit"],
            "total_credit": led["total_credit"],
            "balance_due": led["balance_due"],
        })

    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()

    return jsonify({
        "ok": True,
        "customers": customers_list,
        "products": products,
        "owner_whatsapp": OWNER_WHATSAPP,
    })


@app.route("/api/admin/customers", methods=["POST"])
@admin_required
def add_customer():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    phone = str(data.get("phone", "")).strip()
    pin = str(data.get("pin", "")).strip()

    if not name or not phone or not pin:
        return jsonify({"ok": False, "error": "Name, phone, and PIN are required / نام، نمبر اور پن لازمی ہیں"}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO customers (name, phone, pin, created_at) VALUES (?, ?, ?, ?)",
            (name, phone, pin, now_str),
        )
        conn.commit()
        new_id = cur.lastrowid
        conn.close()
        return jsonify({"ok": True, "id": new_id, "message": "Customer added"})
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"ok": False, "error": "Customer with this phone already exists / یہ نمبر پہلے سے موجود ہے"}), 409


@app.route("/api/admin/customers/<int:customer_id>/ledger", methods=["GET", "POST"])
@admin_required
def customer_ledger_manage(customer_id):
    conn = get_db()
    cust = conn.execute("SELECT id, name, phone FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if not cust:
        conn.close()
        return jsonify({"ok": False, "error": "Customer not found"}), 404

    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        entry_type = str(data.get("type", "")).strip().lower()
        note = str(data.get("note", "")).strip()
        try:
            amount = float(data.get("amount", 0))
        except (TypeError, ValueError):
            amount = 0

        if entry_type not in ("debit", "credit") or amount <= 0:
            conn.close()
            return jsonify({"ok": False, "error": "Valid type (debit/credit) and positive amount required"}), 400

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO ledger_entries (customer_id, entry_type, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (customer_id, entry_type, amount, note, now_str),
        )
        conn.commit()

    ledger = calculate_customer_ledger(conn, customer_id)
    conn.close()
    return jsonify({"ok": True, "customer": dict(cust), "ledger": ledger})


@app.route("/api/admin/products", methods=["GET", "POST"])
@admin_required
def products_manage():
    conn = get_db()
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name_en = str(data.get("name_en") or data.get("name") or "").strip()
        name_ur = str(data.get("name_ur") or name_en).strip()
        category_en = str(data.get("category_en", "CCTV & Electronics")).strip()
        category_ur = str(data.get("category_ur", "سی سی ٹی وی اور الیکٹرانکس")).strip()
        unit_en = str(data.get("unit_en", "Unit")).strip()
        unit_ur = str(data.get("unit_ur", "عدد")).strip()
        try:
            price = float(data.get("price", 0))
        except (TypeError, ValueError):
            price = 0

        if not name_en or price < 0:
            conn.close()
            return jsonify({"ok": False, "error": "Valid product name and price required"}), 400

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO products
               (name_en, name_ur, category_en, category_ur, price, unit_en, unit_ur, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (name_en, name_ur, category_en, category_ur, price, unit_en, unit_ur, now_str),
        )
        conn.commit()
        pid = cur.lastrowid
        products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
        conn.close()
        return jsonify({"ok": True, "id": pid, "products": products})

    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "products": products})


@app.route("/api/admin/products/<int:product_id>", methods=["PUT", "DELETE"])
@admin_required
def product_update_delete(product_id):
    conn = get_db()
    existing = conn.execute("SELECT id FROM products WHERE id = ?", (product_id,)).fetchone()
    if not existing:
        conn.close()
        return jsonify({"ok": False, "error": "Product not found"}), 404

    if request.method == "DELETE":
        conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
        conn.commit()
        products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
        conn.close()
        return jsonify({"ok": True, "products": products})

    data = request.get_json(silent=True) or {}
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    fields = []
    params = []

    for col in ("name_en", "name_ur", "category_en", "category_ur", "unit_en", "unit_ur"):
        if col in data and str(data[col]).strip() != "":
            fields.append(f"{col} = ?")
            params.append(str(data[col]).strip())

    if "price" in data:
        try:
            price_val = float(data["price"])
            if price_val >= 0:
                fields.append("price = ?")
                params.append(price_val)
        except (TypeError, ValueError):
            pass

    fields.append("updated_at = ?")
    params.append(now_str)
    params.append(product_id)

    conn.execute(f"UPDATE products SET {', '.join(fields)} WHERE id = ?", params)
    conn.commit()
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "products": products})


@app.route("/api/products", methods=["GET"])
def public_products():
    conn = get_db()
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "products": products, "owner_whatsapp": OWNER_WHATSAPP})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)