"""
Step 1: Database Setup
Creates a SQLite finance database with vendors, invoices, payments, and disputes tables.
Seeds with realistic synthetic data.
"""

import sqlite3
import random
from datetime import datetime, timedelta

DB_PATH = "finance.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS vendors (
    vendor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    payment_terms INTEGER NOT NULL  -- days until payment due
);

CREATE TABLE IF NOT EXISTS invoices (
    invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
    vendor_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    issue_date TEXT NOT NULL,
    due_date TEXT NOT NULL,
    paid_date TEXT,
    status TEXT NOT NULL CHECK(status IN ('paid', 'pending', 'overdue')),
    FOREIGN KEY (vendor_id) REFERENCES vendors(vendor_id)
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    amount_paid REAL NOT NULL,
    payment_date TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('ACH', 'wire', 'check', 'credit_card')),
    FOREIGN KEY (invoice_id) REFERENCES invoices(invoice_id)
);

CREATE TABLE IF NOT EXISTS disputes (
    dispute_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('open', 'resolved', 'escalated')),
    created_date TEXT NOT NULL,
    resolved_date TEXT,
    FOREIGN KEY (invoice_id) REFERENCES invoices(invoice_id)
);
"""

# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

VENDORS = [
    ("Acme Construction Supplies", "Materials", 30),
    ("GreenTech Solar Panels", "Equipment", 45),
    ("Pinnacle Engineering", "Consulting", 30),
    ("BlueWave Electrical", "Subcontractor", 60),
    ("Summit Safety Gear", "Safety", 15),
    ("CoreSteel Fabrication", "Materials", 30),
    ("Atlas Logistics", "Logistics", 30),
    ("BrightPath IT Services", "IT Services", 45),
    ("EcoWaste Solutions", "Waste Management", 30),
    ("TerraForm Landscaping", "Landscaping", 30),
]

DISPUTE_REASONS = [
    "Duplicate invoice",
    "Incorrect amount",
    "Services not rendered",
    "Damaged goods received",
    "Wrong PO number",
    "Partial delivery",
    "Quality issue",
]


def random_date(start: datetime, end: datetime) -> datetime:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, delta))


def seed_database():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    # Create tables
    cur.executescript(SCHEMA)

    # --- Vendors ---
    cur.executemany(
        "INSERT INTO vendors (name, category, payment_terms) VALUES (?, ?, ?)",
        VENDORS,
    )

    # --- Invoices (80 invoices spanning the last 12 months) ---
    today = datetime.now()
    twelve_months_ago = today - timedelta(days=365)

    invoices = []
    for i in range(1, 81):
        vendor_id = random.randint(1, len(VENDORS))
        amount = round(random.uniform(500, 50000), 2)
        issue_date = random_date(twelve_months_ago, today - timedelta(days=10))
        terms = VENDORS[vendor_id - 1][2]
        due_date = issue_date + timedelta(days=terms)

        # Decide status
        if due_date < today - timedelta(days=5):
            # Past due date — 70 % paid, 30 % overdue
            if random.random() < 0.70:
                paid_date = due_date + timedelta(days=random.randint(-5, 15))
                status = "paid"
            else:
                paid_date = None
                status = "overdue"
        else:
            # Due date still upcoming — 40 % already paid, 60 % pending
            if random.random() < 0.40:
                paid_date = issue_date + timedelta(days=random.randint(3, terms))
                status = "paid"
            else:
                paid_date = None
                status = "pending"

        invoices.append(
            (
                vendor_id,
                amount,
                issue_date.strftime("%Y-%m-%d"),
                due_date.strftime("%Y-%m-%d"),
                paid_date.strftime("%Y-%m-%d") if paid_date else None,
                status,
            )
        )

    cur.executemany(
        "INSERT INTO invoices (vendor_id, amount, issue_date, due_date, paid_date, status) VALUES (?, ?, ?, ?, ?, ?)",
        invoices,
    )

    # --- Payments (one per paid invoice) ---
    cur.execute("SELECT invoice_id, amount, paid_date FROM invoices WHERE status = 'paid'")
    paid_invoices = cur.fetchall()
    payments = []
    for inv_id, amount, paid_date in paid_invoices:
        method = random.choice(["ACH", "wire", "check", "credit_card"])
        payments.append((inv_id, amount, paid_date, method))

    cur.executemany(
        "INSERT INTO payments (invoice_id, amount_paid, payment_date, method) VALUES (?, ?, ?, ?)",
        payments,
    )

    # --- Disputes (10-15 disputes, mix of statuses) ---
    dispute_invoice_ids = random.sample(range(1, 81), k=random.randint(10, 15))
    disputes = []
    for inv_id in dispute_invoice_ids:
        reason = random.choice(DISPUTE_REASONS)
        created = random_date(twelve_months_ago + timedelta(days=30), today)
        if random.random() < 0.6:
            d_status = "resolved"
            resolved = created + timedelta(days=random.randint(3, 30))
        elif random.random() < 0.5:
            d_status = "escalated"
            resolved = None
        else:
            d_status = "open"
            resolved = None
        disputes.append(
            (
                inv_id,
                reason,
                d_status,
                created.strftime("%Y-%m-%d"),
                resolved.strftime("%Y-%m-%d") if resolved else None,
            )
        )

    cur.executemany(
        "INSERT INTO disputes (invoice_id, reason, status, created_date, resolved_date) VALUES (?, ?, ?, ?, ?)",
        disputes,
    )

    conn.commit()
    conn.close()
    print(f"✅ Database created at {DB_PATH}")
    print(f"   {len(VENDORS)} vendors, {len(invoices)} invoices, {len(payments)} payments, {len(disputes)} disputes")


if __name__ == "__main__":
    seed_database()
