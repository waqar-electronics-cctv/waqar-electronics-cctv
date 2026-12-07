import os
import sqlite3
from datetime import datetime
from functools import wraps
from flask import (
    Flask,
    request,
    jsonify,
    render_template,
    session,
)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "waqar-electronics-cctv-secret-7860")

ADMIN_PIN = "7860"
OWNER_WHATSAPP = "03443306758"

DATA_DIR = os.environ.get("WAQAR_DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "waqar_ledger.db")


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
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name_en TEXT NOT NULL,
            name_ur TEXT NOT NULL,
            category_en TEXT DEFAULT 'CCTV & Electronics',
            category_ur TEXT DEFAULT 'سی سی ٹی وی اور الیکٹرانکس',
            price REAL NOT NULL,
            stock INTEGER NOT NULL DEFAULT 10,
            unit_en TEXT DEFAULT 'Unit',
            unit_ur TEXT DEFAULT 'عدد',
            updated_at TEXT NOT NULL
        )
    """)

    # اگر پرانا ٹیبل بغیر stock کالم کے بنا ہو تو خود بخود کالم شامل کریں
    cols = [r["name"] for r in cur.execute("PRAGMA table_info(products)").fetchall()]
    if "stock" not in cols:
        cur.execute("ALTER TABLE products ADD COLUMN stock INTEGER NOT NULL DEFAULT 10")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_no TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL,
            product_id INTEGER,
            item_desc TEXT NOT NULL,
            qty INTEGER NOT NULL DEFAULT 1,
            unit_price REAL NOT NULL,
            total_amount REAL NOT NULL,
            paid_amount REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'UNPAID',
            created_at TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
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

    conn.commit()

    cur.execute("SELECT COUNT(*) AS cnt FROM products")
    if cur.fetchone()["cnt"] == 0:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sample_products = [
            ("2MP HD Bullet CCTV Camera", "2 میگا پکسل ایچ ڈی بلیٹ کیمرہ", "CCTV Cameras", "سی سی ٹی وی کیمرے", 4500, 25, "Camera", "کیمرہ", now_str),
            ("8-Channel 1080p DVR", "8 چینل 1080p ڈی وی آر", "DVR / NVR", "ڈی وی آر / این وی آر", 12500, 12, "Unit", "عدد", now_str),
            ("3+1 Coaxial CCTV Cable (Roll)", "3+1 کوکسیئل سی سی ٹی وی کیبل (رول)", "Cables & Power", "کیبل اور پاور", 14500, 18, "Roll", "رول", now_str),
            ("1TB Surveillance Hard Drive", "1 ٹی بی سرویلنس ہارڈ ڈرائیو", "Storage", "اسٹوریج", 13500, 15, "Drive", "ڈرائیو", now_str),
        ]
        cur.executemany(
            """INSERT INTO products
               (name_en, name_ur, category_en, category_ur, price, stock, unit_en, unit_ur, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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


def get_dashboard_stats(conn):
    cust_rows = conn.execute("SELECT id FROM customers").fetchall()
    total_receivable = 0.0
    for c in cust_rows:
        led = calculate_customer_ledger(conn, c["id"])
        total_receivable += led["balance_due"]

    inv_row = conn.execute("SELECT COALESCE(SUM(total_amount), 0) AS total_sales, COUNT(*) AS inv_count FROM invoices").fetchone()
    stock_row = conn.execute("SELECT COALESCE(SUM(stock), 0) AS total_units, COALESCE(SUM(price * stock), 0) AS stock_value FROM products").fetchone()

    return {
        "total_customers": len(cust_rows),
        "total_invoices": inv_row["inv_count"],
        "total_sales": round(float(inv_row["total_sales"]), 2),
        "total_receivable": round(total_receivable, 2),
        "total_stock_units": int(stock_row["total_units"]),
        "stock_value": round(float(stock_row["stock_value"]), 2),
    }


@app.route("/")
def home():
    conn = get_db()
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return render_template(
        "index.html",
        owner_whatsapp=OWNER_WHATSAPP,
        products=products,
        open_admin_modal=False,
        is_admin=bool(session.get("is_admin")),
    )


@app.route("/waqar-owner-panel")
def owner_panel_page():
    conn = get_db()
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return render_template(
        "index.html",
        owner_whatsapp=OWNER_WHATSAPP,
        products=products,
        open_admin_modal=True,
        is_admin=bool(session.get("is_admin")),
    )


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = request.get_json(silent=True) or {}
    pin = str(data.get("pin", "")).strip()
    if pin == ADMIN_PIN:
        session["is_admin"] = True
        return jsonify({"ok": True})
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
    invoices = [
        dict(i)
        for i in conn.execute(
            "SELECT * FROM invoices WHERE customer_id = ? ORDER BY id DESC",
            (cust["id"],),
        ).fetchall()
    ]
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()

    return jsonify({
        "ok": True,
        "customer": dict(cust),
        "ledger": ledger,
        "invoices": invoices,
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
    invoices = [
        dict(i)
        for i in conn.execute("""
            SELECT inv.*, c.name AS customer_name, c.phone AS customer_phone
            FROM invoices inv
            JOIN customers c ON c.id = inv.customer_id
            ORDER BY inv.id DESC
        """).fetchall()
    ]
    stats = get_dashboard_stats(conn)
    conn.close()

    return jsonify({
        "ok": True,
        "stats": stats,
        "customers": customers_list,
        "products": products,
        "invoices": invoices,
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
        return jsonify({"ok": True, "id": new_id})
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
            return jsonify({"ok": False, "error": "Valid type and positive amount required"}), 400

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO ledger_entries (customer_id, entry_type, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            (customer_id, entry_type, amount, note, now_str),
        )
        conn.commit()

    ledger = calculate_customer_ledger(conn, customer_id)
    conn.close()
    return jsonify({"ok": True, "customer": dict(cust), "ledger": ledger})


@app.route("/api/admin/invoices", methods=["POST"])
@admin_required
def create_invoice():
    data = request.get_json(silent=True) or {}
    try:
        customer_id = int(data.get("customer_id", 0))
        qty = int(data.get("qty", 1))
        paid_amount = float(data.get("paid_amount", 0) or 0)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid invoice numbers"}), 400

    product_id = data.get("product_id")
    custom_desc = str(data.get("item_desc", "")).strip()

    if customer_id <= 0 or qty <= 0:
        return jsonify({"ok": False, "error": "Customer and valid quantity required"}), 400

    conn = get_db()
    cust = conn.execute("SELECT id, name FROM customers WHERE id = ?", (customer_id,)).fetchone()
    if not cust:
        conn.close()
        return jsonify({"ok": False, "error": "Customer not found"}), 404

    unit_price = 0.0
    item_desc = custom_desc
    prod_id_val = None

    if product_id:
        prod = conn.execute("SELECT * FROM products WHERE id = ?", (int(product_id),)).fetchone()
        if prod:
            prod_id_val = prod["id"]
            unit_price = float(prod["price"])
            if not item_desc:
                item_desc = f"{prod['name_en']} ({prod['name_ur']})"
            new_stock = max(0, int(prod["stock"]) - qty)
            conn.execute("UPDATE products SET stock = ? WHERE id = ?", (new_stock, prod["id"]))

    if unit_price <= 0:
        try:
            unit_price = float(data.get("unit_price", 0))
        except (TypeError, ValueError):
            unit_price = 0

    if not item_desc or unit_price <= 0:
        conn.close()
        return jsonify({"ok": False, "error": "Product/description and price required"}), 400

    total_amount = round(unit_price * qty, 2)
    paid_amount = max(0.0, min(paid_amount, total_amount))
    status = "PAID" if paid_amount >= total_amount else ("PARTIAL" if paid_amount > 0 else "UNPAID")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    inv_no = f"INV-{int(datetime.now().timestamp())}"

    cur = conn.cursor()
    cur.execute(
        """INSERT INTO invoices
           (invoice_no, customer_id, product_id, item_desc, qty, unit_price, total_amount, paid_amount, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (inv_no, customer_id, prod_id_val, item_desc, qty, unit_price, total_amount, paid_amount, status, now_str),
    )

    # بل کو کسٹمر کے کھاتے (Ledger) میں خود بخود درج کریں
    conn.execute(
        "INSERT INTO ledger_entries (customer_id, entry_type, amount, note, created_at) VALUES (?, 'debit', ?, ?, ?)",
        (customer_id, total_amount, f"{inv_no}: {item_desc} x{qty}", now_str),
    )
    if paid_amount > 0:
        conn.execute(
            "INSERT INTO ledger_entries (customer_id, entry_type, amount, note, created_at) VALUES (?, 'credit', ?, ?, ?)",
            (customer_id, paid_amount, f"Payment against {inv_no}", now_str),
        )

    conn.commit()
    inv_id = cur.lastrowid
    conn.close()
    return jsonify({"ok": True, "id": inv_id, "invoice_no": inv_no})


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
            stock = int(data.get("stock", 10))
        except (TypeError, ValueError):
            price = 0
            stock = 10

        if not name_en or price < 0:
            conn.close()
            return jsonify({"ok": False, "error": "Valid product name and price required"}), 400

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO products
               (name_en, name_ur, category_en, category_ur, price, stock, unit_en, unit_ur, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (name_en, name_ur, category_en, category_ur, price, max(0, stock), unit_en, unit_ur, now_str),
        )
        conn.commit()
        pid = cur.lastrowid
        conn.close()
        return jsonify({"ok": True, "id": pid})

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
        conn.close()
        return jsonify({"ok": True})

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

    if "stock" in data:
        try:
            stock_val = int(data["stock"])
            if stock_val >= 0:
                fields.append("stock = ?")
                params.append(stock_val)
        except (TypeError, ValueError):
            pass

    fields.append("updated_at = ?")
    params.append(now_str)
    params.append(product_id)

    conn.execute(f"UPDATE products SET {', '.join(fields)} WHERE id = ?", params)
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/products", methods=["GET"])
def public_products():
    conn = get_db()
    products = [dict(p) for p in conn.execute("SELECT * FROM products ORDER BY id DESC").fetchall()]
    conn.close()
    return jsonify({"ok": True, "products": products, "owner_whatsapp": OWNER_WHATSAPP})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)