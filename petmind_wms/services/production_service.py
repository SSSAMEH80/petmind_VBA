import sqlite3
from datetime import datetime
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.inventory_service import (
    consume_components,
    get_bom_for_sku,
    add_transaction,
    _make_txn_id,
    _next_seq,
)


def _make_prod_id(cur):
    seq = _next_seq(cur, "NextProdSeq")
    return f"PROD-{datetime.now().strftime('%Y%m%d')}-{seq:06d}"


def get_production_queue():
    """Return orders with wms_status = جاهز للإنتاج."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT o.*, s.name AS fg_name
               FROM orders o
               LEFT JOIN sku_master s ON s.sku = o.eff_finished_sku
               WHERE o.wms_status_ar = 'جاهز للإنتاج'
               AND (o.local_is_canceled IS NULL OR o.local_is_canceled=0)
               ORDER BY o.order_date ASC"""
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_production_queue error: {e}")
        return []


def get_production_log(limit=200):
    """Return production log records."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM production_log ORDER BY date DESC LIMIT ?", (limit,)
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_production_log error: {e}")
        return []


def get_production_components(prod_id):
    """Return components used for a production record."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT pc.*, s.name
               FROM production_components pc
               LEFT JOIN sku_master s ON s.sku = pc.component_sku
               WHERE pc.prod_id=?""",
            (prod_id,),
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_production_components error: {e}")
        return []


def post_production(order_key, user="System", notes=""):
    """
    Record production for an order:
    1. Generate prod_id
    2. Insert production_log
    3. Call consume_components (consumes components + posts FG receipt)
    4. Insert production_components detail
    5. Update order wms_status to تم الإنتاج
    Returns (success: bool, message: str)
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        cur.execute("SELECT * FROM orders WHERE order_key=?", (order_key,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, f"الأمر غير موجود: {order_key}"

        order = dict(row)
        fg_sku = order.get("eff_finished_sku") or order.get("finished_sku", "")
        qty = float(order.get("eff_qty") or order.get("qty") or 1)
        order_id = order.get("order_id", order_key.split("|")[0])

        if not fg_sku:
            conn.close()
            return False, "لا يوجد SKU للمنتج النهائي"

        prod_id = _make_prod_id(cur)
        now = datetime.now().isoformat(timespec="seconds")

        # Insert production_log
        cur.execute(
            """INSERT INTO production_log
               (prod_id, order_id, order_key, finished_sku, qty_produced, date, user, notes)
               VALUES(?,?,?,?,?,?,?,?)""",
            (prod_id, str(order_id), order_key, fg_sku, qty, now, user, notes),
        )

        # Get BOM to record component details
        bom_lines = get_bom_for_sku(fg_sku, qty)
        for line in bom_lines:
            cur.execute(
                """INSERT INTO production_components (prod_id, component_sku, used_qty)
                   VALUES(?,?,?)""",
                (prod_id, line["component_sku"], line["required_qty"]),
            )

        # Update order wms_status
        cur.execute(
            """UPDATE orders SET wms_status_ar='تم الإنتاج', ready_posted_at=?, last_action_at=?
               WHERE order_key=?""",
            (now, now, order_key),
        )

        conn.commit()
        conn.close()

        # Consume components (handles inventory transactions)
        ok = consume_components(order_key, fg_sku, qty, user)
        if not ok:
            return False, "تم تسجيل الإنتاج لكن فشل استهلاك المكونات من المخزون"

        return True, f"تم تسجيل الإنتاج {prod_id}: {qty} × {fg_sku}"

    except Exception as e:
        print(f"post_production error: {e}")
        return False, str(e)


def post_scrap(sku, qty, reason, approved_by, order_id=None):
    """
    Record scrap/waste:
    1. Insert scrap_waste_log
    2. Call add_transaction with negative qty and type=SCRAP
    Returns (success: bool, message: str)
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        now = datetime.now().isoformat(timespec="seconds")
        cur.execute("SELECT name FROM sku_master WHERE sku=?", (sku,))
        row = cur.fetchone()
        name = row["name"] if row else sku

        # Insert scrap log (without txn_id yet)
        cur.execute(
            """INSERT INTO scrap_waste_log
               (date, sku, name, qty, reason, order_id, approved_by, posted_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (now, sku, name, qty, reason, order_id, approved_by, now),
        )
        scrap_row_id = cur.lastrowid
        conn.commit()
        conn.close()

        # Add negative inventory transaction
        txn_id = add_transaction(
            sku=sku,
            qty=-abs(qty),
            txn_type="SCRAP",
            order_key=order_id,
            user=approved_by,
            notes=f"Scrap/Waste: {reason}",
        )

        if txn_id:
            # Update posted_txn_id in scrap log
            conn2 = database.get_connection()
            cur2 = conn2.cursor()
            cur2.execute(
                "UPDATE scrap_waste_log SET posted_txn_id=? WHERE id=?",
                (txn_id, scrap_row_id),
            )
            conn2.commit()
            conn2.close()

        return True, f"تم تسجيل الهالك: {qty} × {sku} | معاملة: {txn_id}"
    except Exception as e:
        print(f"post_scrap error: {e}")
        return False, str(e)


def get_scrap_log(limit=200):
    """Return scrap/waste log records."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM scrap_waste_log ORDER BY date DESC LIMIT ?", (limit,))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_scrap_log error: {e}")
        return []
