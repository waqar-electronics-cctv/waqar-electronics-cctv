import json
import os
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

DATA_FILE = "data.json"
ADMIN_WHATSAPP = "923443306758"
SECRET_ADMIN_PATH = "/waqar-owner-panel"

DEFAULT_DATA = {
    "admin_pin": "7860",
    "whatsapp_number": ADMIN_WHATSAPP,
    "customers": [
        {
            "id": "101",
            "name": "Tariq Mahmood",
            "phone": "03001234567",
            "pin": "1111",
            "entries": [
                {
                    "date": "2026-12-01",
                    "desc": "4x 2MP Hikvision Camera + DVR + Cable",
                    "debit": 38000,
                    "credit": 0,
                    "method": "Cash",
                },
                {
                    "date": "2026-12-03",
                    "desc": "Payment Received",
                    "debit": 0,
                    "credit": 20000,
                    "method": "Easypaisa",
                },
            ],
        }
    ],
    "products": [
        {
            "id": "P1",
            "name": "Hikvision 2MP Bullet Camera",
            "category": "CCTV Camera",
            "price": 4200,
            "stock": "In Stock",
        },
        {
            "id": "P2",
            "name": "4-Channel 1080p DVR",
            "category": "DVR / NVR",
            "price": 7500,
            "stock": "In Stock",
        },
        {
            "id": "P3",
            "name": "3+1 RG59 Coaxial Cable (300m)",
            "category": "Cables",
            "price": 14500,
            "stock": "In Stock",
        },
    ],
}


def load_data():
    if not os.path.exists(DATA_FILE):
        save_data(DEFAULT_DATA)
        return DEFAULT_DATA
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["whatsapp_number"] = ADMIN_WHATSAPP
    return data


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def calc_balance(entries):
    total_debit = sum(float(e.get("debit", 0) or 0) for e in entries)
    total_credit = sum(float(e.get("credit", 0) or 0) for e in entries)
    return total_debit - total_credit, total_debit, total_credit


@app.route("/")
def customer_portal():
    return render_template("index.html", admin_mode=False)


@app.route(SECRET_ADMIN_PATH)
def owner_admin_portal():
    return render_template("index.html", admin_mode=True)


@app.route("/api/config")
def get_config():
    data = load_data()
    return jsonify({"whatsapp_number": data.get("whatsapp_number", ADMIN_WHATSAPP)})


@app.route("/api/products")
def get_products():
    data = load_data()
    return jsonify({
        "products": data["products"],
        "whatsapp_number": data.get("whatsapp_number", ADMIN_WHATSAPP),
    })


@app.route("/api/customer/login", methods=["POST"])
def customer_login():
    payload = request.get_json(force=True)
    phone = str(payload.get("phone", "")).strip()
    pin = str(payload.get("pin", "")).strip()
    cid = str(payload.get("id", "")).strip()

    data = load_data()
    for c in data["customers"]:
        if (cid and c["id"] == cid) or (c["phone"] == phone and c["pin"] == pin):
            bal, dr, cr = calc_balance(c["entries"])
            return jsonify({
                "ok": True,
                "whatsapp_number": data.get("whatsapp_number", ADMIN_WHATSAPP),
                "customer": {
                    "id": c["id"],
                    "name": c["name"],
                    "phone": c["phone"],
                    "entries": c["entries"],
                    "balance": bal,
                    "total_debit": dr,
                    "total_credit": cr,
                },
            })
    return jsonify({"ok": False, "error": "Invalid phone or PIN"}), 401


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    payload = request.get_json(force=True)
    pin = str(payload.get("pin", "")).strip()
    data = load_data()
    if pin == str(data.get("admin_pin", "7860")):
        customers_summary = []
        for c in data["customers"]:
            bal, dr, cr = calc_balance(c["entries"])
            customers_summary.append({**c, "balance": bal})
        return jsonify({
            "ok": True,
            "customers": customers_summary,
            "products": data["products"],
            "whatsapp_number": data.get("whatsapp_number", ADMIN_WHATSAPP),
        })
    return jsonify({"ok": False, "error": "Unauthorized"}), 401


@app.route("/api/admin/add_customer", methods=["POST"])
def add_customer():
    payload = request.get_json(force=True)
    data = load_data()
    new_id = str(max([int(c["id"]) for c in data["customers"]] + [100]) + 1)
    customer = {
        "id": new_id,
        "name": payload["name"].strip(),
        "phone": payload["phone"].strip(),
        "pin": payload.get("pin", "1234").strip() or "1234",
        "entries": [],
    }
    data["customers"].append(customer)
    save_data(data)
    return jsonify({"ok": True, "customer": {**customer, "balance": 0}})


@app.route("/api/admin/add_entry", methods=["POST"])
def add_entry():
    payload = request.get_json(force=True)
    cid = str(payload["customer_id"])
    data = load_data()
    for c in data["customers"]:
        if c["id"] == cid:
            entry = {
                "date": payload["date"],
                "desc": payload["desc"].strip(),
                "debit": float(payload.get("debit", 0) or 0),
                "credit": float(payload.get("credit", 0) or 0),
                "method": payload.get("method", "Cash"),
            }
            c["entries"].append(entry)
            save_data(data)
            bal, _, _ = calc_balance(c["entries"])
            return jsonify({"ok": True, "balance": bal, "entries": c["entries"]})
    return jsonify({"ok": False, "error": "Customer not found"}), 404


@app.route("/api/admin/add_product", methods=["POST"])
def add_product():
    payload = request.get_json(force=True)
    data = load_data()
    pid = f"P{len(data['products']) + 101}"
    product = {
        "id": pid,
        "name": payload["name"].strip(),
        "category": payload.get("category", "CCTV").strip(),
        "price": float(payload["price"]),
        "stock": payload.get("stock", "In Stock"),
    }
    data["products"].append(product)
    save_data(data)
    return jsonify({"ok": True, "products": data["products"]})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)