import sqlite3
from datetime import datetime
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.inventory_service import add_transaction


def get_purchase_suggestions():
    """
    For each COMP SKU: get available qty, min_stock, extra_qty.
    target = min_stock + extra_qty.
    If available < target → suggest (target - available).
    Returns list of dicts with suggestion details.
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        cur.execute(
            """SELECT s.sku, s.name, s.unit, s.min_stock, s.extra_qty, s.lead_time_days,
                      COALESCE(ib.on_hand, 0) AS on_hand,
                      COALESCE(ib.reserved, 0) AS reserved,
                      COALESCE(ib.available, 0) AS available,
                      COALESCE(ib.status, 'OK') AS status
               FROM sku_master s
               LEFT JOIN inventory_balance ib ON ib.sku = s.sku
               WHERE s.type = 'COMP' AND s.active = 'Yes'
               ORDER BY s.sku"""
        )
        rows = cur.fetchall()

        suggestions = []
        for r in rows:
            sku = r["sku"]
            available = float(r["available"] or 0)
            min_stock = float(r["min_stock"] or 0)
            extra_qty = float(r["extra_qty"] or 0)
            target = min_stock + extra_qty

            need = target - available
            if need <= 0:
                continue

            # Determine reason
            if available < min_stock:
                reason = "Below MinStock"
            elif available < target:
                reason = "Below MinStock + Extra Qty"
            else:
                reason = "Pending Orders"

            suggestions.append({
                "sku": sku,
                "name": r["name"],
                "unit": r["unit"],
                "on_hand": float(r["on_hand"] or 0),
                "reserved": float(r["reserved"] or 0),
                "available": available,
                "min_stock": min_stock,
                "extra_qty": extra_qty,
                "target": target,
                "suggested_qty": round(need, 2),
                "reason": reason,
                "lead_time_days": r["lead_time_days"],
                "status": r["status"],
            })

        conn.close()

        # Sort by need descending
        suggestions.sort(key=lambda x: x["suggested_qty"], reverse=True)
        return suggestions

    except Exception as e:
        print(f"get_purchase_suggestions error: {e}")
        return []


def record_purchase_receipt(
    sku,
    qty,
    vendor_name,
    invoice_no,
    unit_price,
    overhead_total,
    user="System",
    notes="",
):
    """
    Record a purchase receipt:
    1. Call add_transaction with type='Purchase Receipt'
    2. Insert price_history record
    Returns txn_id or None on failure.
    """
    try:
        txn_id = add_transaction(
            sku=sku,
            qty=abs(qty),
            txn_type="Purchase Receipt",
            user=user,
            notes=notes or f"Purchase from {vendor_name}",
            vendor_name=vendor_name,
            invoice_no=invoice_no,
            unit_price=unit_price,
            overhead_total=overhead_total,
        )

        if txn_id:
            conn = database.get_connection()
            cur = conn.cursor()
            now = datetime.now().isoformat(timespec="seconds")
            landed_unit_cost = None
            if unit_price is not None and qty:
                total_cost = (unit_price * abs(qty)) + (overhead_total or 0)
                landed_unit_cost = total_cost / abs(qty)
            invoice_total = (unit_price * abs(qty)) if unit_price else None

            cur.execute(
                """INSERT INTO price_history
                   (date, sku, qty, unit_price, invoice_total, landed_unit_cost,
                    vendor_name, invoice_no, user, notes)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    now, sku, qty, unit_price, invoice_total, landed_unit_cost,
                    vendor_name, invoice_no, user, notes,
                ),
            )
            conn.commit()
            conn.close()

        return txn_id

    except Exception as e:
        print(f"record_purchase_receipt error: {e}")
        return None


def get_price_history(sku=None, limit=200):
    """Return price history records, optionally filtered by SKU."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        if sku:
            cur.execute(
                "SELECT * FROM price_history WHERE sku=? ORDER BY date DESC LIMIT ?",
                (sku, limit),
            )
        else:
            cur.execute(
                "SELECT * FROM price_history ORDER BY date DESC LIMIT ?", (limit,)
            )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_price_history error: {e}")
        return []


def get_all_vendors():
    """Return distinct vendor names from price_history."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT DISTINCT vendor_name FROM price_history WHERE vendor_name IS NOT NULL ORDER BY vendor_name"
        )
        vendors = [r["vendor_name"] for r in cur.fetchall()]
        conn.close()
        return vendors
    except Exception as e:
        print(f"get_all_vendors error: {e}")
        return []
