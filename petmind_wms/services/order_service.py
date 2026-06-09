import sqlite3
from datetime import datetime
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.inventory_service import reserve_components, unreserve_components, consume_components, return_fg

# WMS Status mappings
SALES_TO_WMS = {
    "processing": "جاهز للإنتاج",
    "shipped": "تم الشحن",
    "completed": "مكتمل",
    "cancelled": "ملغي",
    "canceled": "ملغي",
    "pending_payment": "بانتظار الدفع",
    "pending": "بانتظار الدفع",
    "on_hold": "قيد الانتظار",
    "failed": "فشل",
    "draft": "مسودة",
    "refunded": "مسترد",
    "cancel_request": "طلب إلغاء",
    "ready": "جاهز للشحن",
}

SALES_STATUS_AR = {
    "processing": "قيد المعالجة",
    "shipped": "تم الشحن",
    "completed": "مكتمل",
    "cancelled": "ملغي",
    "canceled": "ملغي",
    "pending_payment": "بانتظار الدفع",
    "pending": "بانتظار الدفع",
    "on_hold": "قيد الانتظار",
    "failed": "فشل",
    "draft": "مسودة",
    "refunded": "مسترد",
    "cancel_request": "طلب إلغاء",
    "ready": "جاهز للشحن",
}

# State machine: status -> (reserve, consume, unreserve, return_fg)
STATE_MACHINE = {
    "pending_payment":  (False, False, False, False),
    "pending":          (False, False, False, False),
    "failed":           (False, False, True,  True),
    "cancelled":        (False, False, True,  True),
    "canceled":         (False, False, True,  True),
    "draft":            (False, False, False, False),
    "on_hold":          (False, False, False, False),
    "processing":       (True,  False, False, False),
    "shipped":          (False, True,  False, False),
    "completed":        (False, True,  False, False),
    "cancel_request":   (False, False, True,  True),
    "refunded":         (False, False, True,  False),
    "ready":            (False, True,  False, False),
}


def get_orders(status_filter=None, active_only=True):
    """Return list of order dicts with optional status filter."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        query = "SELECT * FROM orders WHERE 1=1"
        params = []
        if active_only:
            query += " AND (local_is_canceled IS NULL OR local_is_canceled=0)"
        if status_filter:
            if isinstance(status_filter, list):
                placeholders = ",".join("?" for _ in status_filter)
                query += f" AND sales_status_en IN ({placeholders})"
                params.extend(status_filter)
            else:
                query += " AND sales_status_en=?"
                params.append(status_filter)
        query += " ORDER BY order_date DESC, order_key"
        cur.execute(query, params)
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_orders error: {e}")
        return []


def get_order_by_key(order_key):
    """Return single order dict or None."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM orders WHERE order_key=?", (order_key,))
        row = cur.fetchone()
        conn.close()
        return dict(row) if row else None
    except Exception as e:
        print(f"get_order_by_key error: {e}")
        return None


def get_order_summary():
    """Return counts by status."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT sales_status_en, COUNT(*) AS cnt
               FROM orders
               WHERE local_is_canceled=0 OR local_is_canceled IS NULL
               GROUP BY sales_status_en"""
        )
        rows = cur.fetchall()
        summary = {r["sales_status_en"]: r["cnt"] for r in rows}
        # Also total active, ready for production, shortage
        cur.execute("SELECT COUNT(*) AS cnt FROM orders WHERE wms_status_ar='جاهز للإنتاج'")
        summary["ready_for_production"] = cur.fetchone()["cnt"]
        cur.execute("SELECT COUNT(*) AS cnt FROM orders WHERE shortage_flag='YES'")
        summary["shortage"] = cur.fetchone()["cnt"]
        conn.close()
        return summary
    except Exception as e:
        print(f"get_order_summary error: {e}")
        return {}


def update_order_status(order_key, new_status, user="System"):
    """
    Apply WMS state machine when order status changes.
    Returns (success: bool, message: str).
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        cur.execute("SELECT * FROM orders WHERE order_key=?", (order_key,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, f"Order not found: {order_key}"

        order = dict(row)
        old_status = order.get("sales_status_en", "")
        fg_sku = order.get("eff_finished_sku") or order.get("finished_sku", "")
        qty = float(order.get("eff_qty") or order.get("qty") or 1)

        # Normalize status key
        new_status_key = new_status.lower().replace(" ", "_")
        rules = STATE_MACHINE.get(new_status_key, (False, False, False, False))
        do_reserve, do_consume, do_unreserve, do_return_fg = rules

        wms_status = SALES_TO_WMS.get(new_status_key, new_status)
        sales_ar = SALES_STATUS_AR.get(new_status_key, new_status)
        now = datetime.now().isoformat(timespec="seconds")
        messages = []

        conn.close()  # Close before calling service functions that open their own connections

        if do_unreserve:
            ok = unreserve_components(order_key, user)
            if ok:
                messages.append("تم إلغاء الحجز على المكونات")
            else:
                messages.append("تحذير: فشل إلغاء الحجز")

        if do_return_fg:
            qty_alloc = float(order.get("qty_fg_allocated") or 0)
            if qty_alloc > 0 and fg_sku:
                ok = return_fg(order_key, fg_sku, qty_alloc, user)
                if ok:
                    messages.append(f"تم إرجاع {qty_alloc} من {fg_sku}")

        shortage_flag = "NO"
        shortage_notes = ""
        if do_reserve and fg_sku:
            ok, shortage_notes = reserve_components(order_key, fg_sku, qty, user)
            if ok:
                messages.append(f"تم حجز مكونات الإنتاج لـ {fg_sku}")
            else:
                shortage_flag = "YES"
                messages.append(f"نقص في المخزون: {shortage_notes}")

        if do_consume and fg_sku:
            ok = consume_components(order_key, fg_sku, qty, user)
            if ok:
                messages.append(f"تم استهلاك المكونات وإنتاج {qty} من {fg_sku}")
            else:
                messages.append("تحذير: فشل استهلاك المكونات")

        # Update order record
        conn2 = database.get_connection()
        cur2 = conn2.cursor()

        update_fields = {
            "sales_status_en": new_status,
            "sales_status_ar": sales_ar,
            "wms_status_ar": wms_status,
            "last_action_at": now,
            "shortage_flag": shortage_flag if do_reserve else order.get("shortage_flag", "NO"),
        }
        if shortage_notes:
            update_fields["shortage_notes"] = shortage_notes
        if do_consume:
            update_fields["ship_posted_at"] = now
        if new_status_key in ("cancelled", "canceled", "failed", "cancel_request"):
            update_fields["local_is_canceled"] = 1

        set_clause = ", ".join(f"{k}=?" for k in update_fields)
        values = list(update_fields.values()) + [order_key]
        cur2.execute(f"UPDATE orders SET {set_clause} WHERE order_key=?", values)
        conn2.commit()
        conn2.close()

        final_message = " | ".join(messages) if messages else f"تم تحديث الحالة إلى {wms_status}"
        return True, final_message

    except Exception as e:
        print(f"update_order_status error: {e}")
        return False, str(e)


def add_manual_line(order_id, fg_sku, qty, customer_name, notes, user="System"):
    """Create a manual order line. Returns order_key."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        now = datetime.now().isoformat(timespec="seconds")
        order_key = f"{order_id}|{fg_sku}"

        # Check for duplicate
        cur.execute("SELECT id FROM orders WHERE order_key=?", (order_key,))
        if cur.fetchone():
            conn.close()
            return None, "order_key already exists"

        cur.execute(
            """INSERT INTO orders
               (order_id, order_key, order_date, customer_name, finished_sku, eff_finished_sku,
                qty, eff_qty, sales_status_en, sales_status_ar, wms_status_ar,
                is_manual_line, import_source, last_action_at, local_edit_notes, local_is_canceled)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                str(order_id), order_key, now, customer_name, fg_sku, fg_sku,
                qty, qty, "processing", "قيد المعالجة", "جاهز للإنتاج",
                1, "Manual", now, notes, 0,
            ),
        )
        conn.commit()
        conn.close()
        return order_key, "تم إنشاء الأمر اليدوي بنجاح"
    except Exception as e:
        print(f"add_manual_line error: {e}")
        return None, str(e)


def get_shortage_orders():
    """Return orders with shortage_flag = YES."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT * FROM orders WHERE shortage_flag='YES'
               AND (local_is_canceled IS NULL OR local_is_canceled=0)
               ORDER BY order_date DESC"""
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_shortage_orders error: {e}")
        return []


def get_action_lines():
    """Return orders needing action (processing or on-hold)."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT * FROM orders
               WHERE sales_status_en IN ('processing','on_hold','ready')
               AND (local_is_canceled IS NULL OR local_is_canceled=0)
               ORDER BY order_date ASC"""
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_action_lines error: {e}")
        return []
