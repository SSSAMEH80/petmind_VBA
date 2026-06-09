import sqlite3
from datetime import datetime, date
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database


def _next_seq(cur, config_key):
    """Atomically get and increment a sequence counter from config."""
    cur.execute("SELECT value FROM config WHERE key=?", (config_key,))
    row = cur.fetchone()
    seq = int(row["value"]) if row and row["value"] else 1
    cur.execute("UPDATE config SET value=? WHERE key=?", (str(seq + 1), config_key))
    return seq


def _make_txn_id(cur):
    seq = _next_seq(cur, "NextTxnSeq")
    return f"TXN-{datetime.now().strftime('%Y%m%d')}-{seq:06d}"


def _make_res_id(cur):
    seq = _next_seq(cur, "NextResSeq")
    return f"RES-{datetime.now().strftime('%Y%m%d')}-{seq:06d}"


def get_all_balances():
    """Return list of dicts from inventory_balance view."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM inventory_balance ORDER BY type, sku")
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_all_balances error: {e}")
        return []


def get_balance(sku):
    """Return single SKU balance dict or None."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM inventory_balance WHERE sku=?", (sku,))
        row = cur.fetchone()
        conn.close()
        return dict(row) if row else None
    except Exception as e:
        print(f"get_balance error: {e}")
        return None


def add_transaction(
    sku,
    qty,
    txn_type,
    order_key=None,
    user=None,
    notes=None,
    vendor_name=None,
    invoice_no=None,
    unit_price=None,
    overhead_total=None,
    reference=None,
):
    """Insert inventory transaction, return txn_id."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        txn_id = _make_txn_id(cur)
        now = datetime.now().isoformat(timespec="seconds")
        year = datetime.now().year
        # Get SKU name
        cur.execute("SELECT name FROM sku_master WHERE sku=?", (sku,))
        row = cur.fetchone()
        name = row["name"] if row else sku

        # Compute landed cost
        landed_unit_cost = None
        if unit_price is not None and qty and qty != 0:
            total_cost = (unit_price * abs(qty)) + (overhead_total or 0)
            landed_unit_cost = total_cost / abs(qty)

        invoice_total = (unit_price * abs(qty)) if (unit_price and qty) else None

        cur.execute(
            """INSERT INTO inventory_transactions
               (txn_id, order_key, date, sku, name, qty, txn_type, reference, user, notes,
                year, vendor_name, invoice_no, unit_price, invoice_total, landed_unit_cost)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                txn_id, order_key, now, sku, name, qty, txn_type,
                reference or order_key, user or "System", notes, year,
                vendor_name, invoice_no, unit_price, invoice_total, landed_unit_cost,
            ),
        )
        conn.commit()
        conn.close()
        return txn_id
    except Exception as e:
        print(f"add_transaction error: {e}")
        return None


def get_bom_for_sku(fg_sku, qty=1.0):
    """Return list of {component_sku, name, required_qty} for a finished SKU and qty."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT b.component_sku, s.name, b.qty_per_unit * ? AS required_qty,
                      b.uom_code, b.uom_factor, b.min_qty
               FROM bom b
               LEFT JOIN sku_master s ON s.sku = b.component_sku
               WHERE b.product_sku = ?""",
            (qty, fg_sku),
        )
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_bom_for_sku error: {e}")
        return []


def reserve_components(order_key, fg_sku, qty, user="System"):
    """
    Reserve components for an order.
    Returns (success: bool, shortage_notes: str).
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        bom_lines = get_bom_for_sku(fg_sku, qty)
        if not bom_lines:
            conn.close()
            return False, f"No BOM found for SKU: {fg_sku}"

        # Check availability for all components first
        shortage_parts = []
        for line in bom_lines:
            comp_sku = line["component_sku"]
            required = line["required_qty"]
            cur.execute("SELECT * FROM inventory_balance WHERE sku=?", (comp_sku,))
            bal = cur.fetchone()
            available = dict(bal)["available"] if bal else 0
            if available < required:
                missing = required - available
                shortage_parts.append(
                    f"{comp_sku} ({line['name']}): need {required}, avail {available}, missing {missing:.2f}"
                )

        now = datetime.now().isoformat(timespec="seconds")
        year = datetime.now().year
        order_id = order_key.split("|")[0] if "|" in order_key else order_key

        if shortage_parts:
            # Log shortage but still reserve what we can
            shortage_notes = "; ".join(shortage_parts)
            # Insert shortage log entries
            for line in bom_lines:
                comp_sku = line["component_sku"]
                required = line["required_qty"]
                cur.execute("SELECT available FROM inventory_balance WHERE sku=?", (comp_sku,))
                bal = cur.fetchone()
                available = bal["available"] if bal else 0
                if available < required:
                    missing = required - available
                    cur.execute(
                        """INSERT INTO shortage_log
                           (time, order_key, fg_sku, component_sku, name, required, available, missing, notes, year)
                           VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (now, order_key, fg_sku, comp_sku, line["name"], required, available, missing, "Auto-logged on reserve", year),
                    )
            conn.commit()
            conn.close()
            return False, shortage_notes

        # All available — reserve them
        for line in bom_lines:
            comp_sku = line["component_sku"]
            required = line["required_qty"]
            res_id = _make_res_id(cur)
            cur.execute(
                """INSERT INTO reservation_log
                   (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (res_id, order_id, order_key, "RESERVE", comp_sku, required, now, f"Reserved for {fg_sku}", year, "COMP"),
            )

        conn.commit()
        conn.close()
        return True, ""
    except Exception as e:
        print(f"reserve_components error: {e}")
        return False, str(e)


def unreserve_components(order_key, user="System"):
    """
    Unreserve components for an order by inserting matching UNRESERVE entries.
    Returns bool success.
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        # Find all open RESERVE entries for this order_key
        cur.execute(
            """SELECT component_sku, SUM(reserved_qty) AS total_reserved
               FROM reservation_log
               WHERE order_key=? AND action='RESERVE'
               GROUP BY component_sku""",
            (order_key,),
        )
        reserves = cur.fetchall()

        # Find matching UNRESERVE already posted
        cur.execute(
            """SELECT component_sku, SUM(reserved_qty) AS total_unreserved
               FROM reservation_log
               WHERE order_key=? AND action='UNRESERVE'
               GROUP BY component_sku""",
            (order_key,),
        )
        unreserves = {r["component_sku"]: r["total_unreserved"] for r in cur.fetchall()}

        now = datetime.now().isoformat(timespec="seconds")
        year = datetime.now().year
        order_id = order_key.split("|")[0] if "|" in order_key else order_key

        for r in reserves:
            comp_sku = r["component_sku"]
            net_reserved = r["total_reserved"] - unreserves.get(comp_sku, 0)
            if net_reserved > 0:
                res_id = _make_res_id(cur)
                cur.execute(
                    """INSERT INTO reservation_log
                       (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (res_id, order_id, order_key, "UNRESERVE", comp_sku, net_reserved, now, "Unreserved on status change", year, "COMP"),
                )

        # Also unreserve any FG allocations
        cur.execute(
            """SELECT component_sku, SUM(reserved_qty) AS total_alloc
               FROM reservation_log
               WHERE order_key=? AND action='ALLOC_FG'
               GROUP BY component_sku""",
            (order_key,),
        )
        allocs = cur.fetchall()
        cur.execute(
            """SELECT component_sku, SUM(reserved_qty) AS total_unalloc
               FROM reservation_log
               WHERE order_key=? AND action='UNALLOC_FG'
               GROUP BY component_sku""",
            (order_key,),
        )
        unallocs = {r["component_sku"]: r["total_unalloc"] for r in cur.fetchall()}

        for a in allocs:
            comp_sku = a["component_sku"]
            net_alloc = a["total_alloc"] - unallocs.get(comp_sku, 0)
            if net_alloc > 0:
                res_id = _make_res_id(cur)
                cur.execute(
                    """INSERT INTO reservation_log
                       (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (res_id, order_id, order_key, "UNALLOC_FG", comp_sku, net_alloc, now, "Unallocated on status change", year, "FG"),
                )

        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"unreserve_components error: {e}")
        return False


def consume_components(order_key, fg_sku, qty, user="System"):
    """
    Consume components (negative inventory txn) and record FG production receipt.
    Returns bool success.
    """
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        bom_lines = get_bom_for_sku(fg_sku, qty)
        now = datetime.now().isoformat(timespec="seconds")
        year = datetime.now().year
        order_id = order_key.split("|")[0] if "|" in order_key else order_key

        for line in bom_lines:
            comp_sku = line["component_sku"]
            required = line["required_qty"]

            # Negative transaction to consume component
            txn_id = _make_txn_id(cur)
            cur.execute("SELECT name FROM sku_master WHERE sku=?", (comp_sku,))
            row = cur.fetchone()
            comp_name = row["name"] if row else comp_sku

            cur.execute(
                """INSERT INTO inventory_transactions
                   (txn_id, order_key, date, sku, name, qty, txn_type, reference, user, notes, year)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (txn_id, order_key, now, comp_sku, comp_name, -required, "Consume",
                 order_key, user, f"Consumed for {fg_sku} production", year),
            )

        # Post FG receipt
        txn_id_fg = _make_txn_id(cur)
        cur.execute("SELECT name FROM sku_master WHERE sku=?", (fg_sku,))
        fg_row = cur.fetchone()
        fg_name = fg_row["name"] if fg_row else fg_sku

        cur.execute(
            """INSERT INTO inventory_transactions
               (txn_id, order_key, date, sku, name, qty, txn_type, reference, user, notes, year)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (txn_id_fg, order_key, now, fg_sku, fg_name, qty, "FG Production",
             order_key, user, f"FG produced for order {order_id}", year),
        )

        # ALLOC_FG reservation entry
        res_id = _make_res_id(cur)
        cur.execute(
            """INSERT INTO reservation_log
               (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (res_id, order_id, order_key, "ALLOC_FG", fg_sku, qty, now, f"FG allocated for order", year, "FG"),
        )

        # Update order
        cur.execute(
            """UPDATE orders SET qty_fg_allocated=?, fg_alloc_posted_at=? WHERE order_key=?""",
            (qty, now, order_key),
        )

        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"consume_components error: {e}")
        return False


def return_fg(order_key, fg_sku, qty, user="System"):
    """Reverse FG allocation when order is cancelled/refunded."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()

        now = datetime.now().isoformat(timespec="seconds")
        year = datetime.now().year
        order_id = order_key.split("|")[0] if "|" in order_key else order_key

        # Negative FG transaction
        txn_id = _make_txn_id(cur)
        cur.execute("SELECT name FROM sku_master WHERE sku=?", (fg_sku,))
        fg_row = cur.fetchone()
        fg_name = fg_row["name"] if fg_row else fg_sku

        cur.execute(
            """INSERT INTO inventory_transactions
               (txn_id, order_key, date, sku, name, qty, txn_type, reference, user, notes, year)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (txn_id, order_key, now, fg_sku, fg_name, -qty, "FG Return",
             order_key, user, f"FG returned for cancelled order {order_id}", year),
        )

        # UNALLOC_FG reservation entry
        res_id = _make_res_id(cur)
        cur.execute(
            """INSERT INTO reservation_log
               (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (res_id, order_id, order_key, "UNALLOC_FG", fg_sku, qty, now, "FG unallocated on return", year, "FG"),
        )

        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print(f"return_fg error: {e}")
        return False


def get_transactions(sku=None, txn_type=None, order_key=None, limit=500):
    """Return inventory transactions with optional filters."""
    try:
        conn = database.get_connection()
        cur = conn.cursor()
        query = "SELECT * FROM inventory_transactions WHERE 1=1"
        params = []
        if sku:
            query += " AND sku=?"
            params.append(sku)
        if txn_type:
            query += " AND txn_type=?"
            params.append(txn_type)
        if order_key:
            query += " AND order_key=?"
            params.append(order_key)
        query += " ORDER BY date DESC LIMIT ?"
        params.append(limit)
        cur.execute(query, params)
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        print(f"get_transactions error: {e}")
        return []
