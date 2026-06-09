"""
One-time migration script: reads existing Petmind Excel file and imports all data into SQLite.

Usage:
    python migrate_from_excel.py [path_to_excel]

If no path is provided, looks for the Excel file in the parent directory.
"""

import sys
import os
import sqlite3
from datetime import datetime, timedelta

# Add parent dir to path so we can import database
sys.path.insert(0, os.path.dirname(__file__))
import database

try:
    import openpyxl
except ImportError:
    print("ERROR: openpyxl not installed. Run: pip install openpyxl")
    sys.exit(1)


# Default Excel path
DEFAULT_EXCEL = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "Petmind_App_storage_last updated_15052026.xlsm",
)

KNOWN_CONFIG_KEYS = {
    "GoLiveDate", "NextTxnSeq", "NextResSeq", "DefaultUser",
    "AllowNegativeStock", "AutoReserveOnNew", "WooBaseUrl",
    "WooConsumerKey", "WooConsumerSecret", "WooLastOrderID",
    "WooPerPage", "ApiTimeoutSec", "WooStatusFilter",
    "cfgIncludeClosedOrders", "WooLastSyncUTC",
}


def excel_date_to_iso(val):
    """Convert Excel value to ISO date string. Handles datetime objects and None."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat(timespec="seconds")
    if isinstance(val, (int, float)):
        if val == 0:
            return None
        try:
            dt = datetime(1899, 12, 30) + timedelta(days=float(val))
            return dt.isoformat(timespec="seconds")
        except Exception:
            return None
    return str(val)


def safe_float(val):
    """Convert to float safely."""
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def safe_int(val):
    """Convert to int safely."""
    if val is None:
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None


def safe_str(val):
    """Convert to string safely, stripping whitespace."""
    if val is None:
        return None
    return str(val).strip()


def iter_data_rows(ws, header_row_idx, start_data_row=None):
    """
    Yield (headers, row_dict) for each data row after the header row.
    header_row_idx: 0-based index of the header row.
    """
    rows = list(ws.iter_rows(values_only=True))
    headers = [str(h).strip() if h is not None else f"_col{i}" for i, h in enumerate(rows[header_row_idx])]
    data_start = start_data_row if start_data_row is not None else header_row_idx + 1
    for row in rows[data_start:]:
        if not any(v is not None for v in row):
            continue
        yield headers, dict(zip(headers, row))


def migrate_config(ws, conn):
    cur = conn.cursor()
    rows = list(ws.iter_rows(values_only=True))

    imported = 0
    for row in rows:
        if len(row) < 2 or row[1] is None:
            continue
        key = safe_str(row[1])
        if key not in KNOWN_CONFIG_KEYS:
            continue
        val = row[2]
        if isinstance(val, datetime):
            val = val.isoformat(timespec="seconds")
        elif isinstance(val, bool):
            val = "Yes" if val else "No"
        elif val is None:
            val = ""
        else:
            val = str(val).strip()

        try:
            cur.execute(
                "INSERT OR REPLACE INTO config(key, value) VALUES(?,?)",
                (key, val),
            )
            imported += 1
        except Exception as e:
            print(f"  Config row error for key={key}: {e}")

    conn.commit()
    print(f"  Config: {imported} keys imported")


def migrate_sku_master(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    # Header is on row 4 (0-indexed: 3)
    rows = list(ws.iter_rows(values_only=True))
    header_row = None
    for i, row in enumerate(rows):
        if row[0] == "SKU":
            header_row = i
            break

    if header_row is None:
        print("  SKU Master: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row])]

    for row in rows[header_row + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))
        sku = safe_str(d.get("SKU"))
        if not sku or sku == "SKU":
            skipped += 1
            continue
        try:
            sku_type = safe_str(d.get("Type", "COMP"))
            if sku_type not in ("COMP", "FG"):
                sku_type = "COMP"
            active_val = safe_str(d.get("Active (Yes/No)", "Yes"))
            if active_val and active_val.lower() in ("yes", "true", "1"):
                active_val = "Yes"
            else:
                active_val = "No"

            cur.execute(
                """INSERT OR REPLACE INTO sku_master
                   (sku, type, name, unit, min_stock, extra_qty, lead_time_days, active)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (
                    sku,
                    sku_type,
                    safe_str(d.get("Name")),
                    safe_str(d.get("Unit", "EA")),
                    safe_float(d.get("Min Stock")) or 0,
                    safe_float(d.get("Extra Qty")) or 0,
                    safe_int(d.get("Lead Time (Days)")) or 0,
                    active_val,
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  SKU Master row error for {sku}: {e}")

    conn.commit()
    print(f"  SKU Master: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_bom(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    # BOM headers are on row 1 (0-indexed: 0)
    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[0])]

    for row in rows[1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))
        product_sku = safe_str(d.get("Product_Code"))
        component_sku = safe_str(d.get("Component_Code"))

        if not product_sku or not component_sku:
            skipped += 1
            continue

        try:
            cur.execute(
                """INSERT OR REPLACE INTO bom
                   (product_sku, component_sku, qty_per_unit, uom_code, uom_factor, min_qty)
                   VALUES(?,?,?,?,?,?)""",
                (
                    product_sku,
                    component_sku,
                    safe_float(d.get("Qty_per_Unit")) or 1,
                    safe_str(d.get("UOM_Code")),
                    safe_float(d.get("UOM_Factor")) or 1,
                    safe_float(d.get("Min_Qty")) or 0,
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  BOM row error {product_sku}/{component_sku}: {e}")

    conn.commit()
    print(f"  BOM: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_orders(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    # Find English header row (row 5, 0-indexed: 4)
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and row[0] == "Order ID":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Orders: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))

        order_id = safe_str(d.get("Order ID"))
        order_key = safe_str(d.get("Order Key"))
        if not order_key:
            # Try to build it
            finished_sku = safe_str(d.get("Finished SKU"))
            if order_id and finished_sku:
                order_key = f"{order_id}|{finished_sku}"
            else:
                skipped += 1
                continue

        try:
            # Parse sales status
            sales_status_en = safe_str(d.get("Sales Status_EN") or d.get("Eff_Status_EN") or d.get("Order State"))
            if sales_status_en:
                sales_status_en = sales_status_en.lower().replace(" ", "_")

            is_canceled_val = d.get("Local_IsCanceled") or d.get("Eff_IsCanceled")
            is_canceled = 1 if is_canceled_val in (True, 1, "1", "TRUE", "True") else 0

            cur.execute(
                """INSERT OR REPLACE INTO orders
                   (order_id, order_key, order_date, customer_name, customer_phone, customer_email,
                    shipping_address, order_total, pet_breed, pet_age, pet_weight_kg,
                    finished_sku, eff_finished_sku, qty, eff_qty,
                    sales_status_en, sales_status_ar, wms_status_ar,
                    shortage_flag, shortage_notes,
                    ready_posted_at, ship_posted_at, fg_alloc_posted_at,
                    qty_fg_allocated, qty_to_produce, stock_ok,
                    is_manual_line, parent_order_id, local_finished_sku,
                    local_is_canceled, local_edit_notes, last_action_at,
                    import_source, woo_line_item_id)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    order_id,
                    order_key,
                    excel_date_to_iso(d.get("Date")),
                    safe_str(d.get("Customer_Name")),
                    safe_str(d.get("Customer_Phone")),
                    safe_str(d.get("Customer_Email")),
                    safe_str(d.get("Shipping_Address")),
                    safe_float(d.get("Order_Total")),
                    safe_str(d.get("Pet_Breed")),
                    safe_str(d.get("Pet_Age")),
                    safe_float(d.get("Pet_Weight_kg")),
                    safe_str(d.get("Finished SKU")),
                    safe_str(d.get("Eff_Finished_SKU") or d.get("Finished SKU")),
                    safe_float(d.get("Qty")),
                    safe_float(d.get("Eff_Qty") or d.get("Qty")),
                    sales_status_en,
                    safe_str(d.get("Sales Status_AR")),
                    safe_str(d.get("WMS_Status_AR")),
                    safe_str(d.get("Shortage_Flag") or "NO"),
                    safe_str(d.get("Shortage_Notes")),
                    excel_date_to_iso(d.get("Ready_Posted_At")),
                    excel_date_to_iso(d.get("Ship_Posted_At")),
                    excel_date_to_iso(d.get("FG_Alloc_Posted_At")),
                    safe_float(d.get("Qty_FG_Allocated")),
                    safe_float(d.get("Qty_To_Produce")),
                    safe_str(d.get("Stock OK")),
                    1 if d.get("Is_Manual_Line") in (True, 1, "1", "TRUE", "True") else 0,
                    safe_str(d.get("Parent_Order_ID")),
                    safe_str(d.get("Local_Finished_SKU")),
                    is_canceled,
                    safe_str(d.get("Local_Edit_Notes")),
                    excel_date_to_iso(d.get("Last Action At")),
                    safe_str(d.get("Import_Source")),
                    safe_str(d.get("Woo_LineItem_ID")),
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Orders row error for {order_key}: {e}")

    conn.commit()
    print(f"  Orders: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_inventory_transactions(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    # Header row contains 'Txn ID'
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and row[0] == "Txn ID":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Inventory Transactions: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))

        sku = safe_str(d.get("SKU"))
        if not sku:
            skipped += 1
            continue

        # Generate txn_id if missing
        txn_id = safe_str(d.get("Txn ID"))

        try:
            qty = safe_float(d.get("Qty (+/-)") or d.get("Qty"))
            date_val = excel_date_to_iso(d.get("Date"))
            year_val = safe_int(d.get("Year"))
            if not year_val and date_val:
                try:
                    year_val = int(date_val[:4])
                except Exception:
                    year_val = datetime.now().year

            unit_price = safe_float(d.get("Unit_Price"))
            invoice_total = safe_float(d.get("Invoice_Total"))
            landed_unit_cost = safe_float(d.get("Landed_Unit_Cost"))

            # If txn_id is None, generate a temporary one
            if not txn_id:
                # Use sequence counter
                cur.execute("SELECT value FROM config WHERE key='NextTxnSeq'")
                seq_row = cur.fetchone()
                seq = int(seq_row[0]) if seq_row and seq_row[0] else 1
                txn_id = f"TXN-MIGR-{seq:08d}"
                cur.execute("UPDATE config SET value=? WHERE key='NextTxnSeq'", (str(seq + 1),))

            cur.execute(
                """INSERT OR IGNORE INTO inventory_transactions
                   (txn_id, order_key, date, sku, name, qty, txn_type, reference, user, notes,
                    year, vendor_name, invoice_no, unit_price, invoice_total, landed_unit_cost)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    txn_id,
                    safe_str(d.get("Order Key")),
                    date_val,
                    sku,
                    safe_str(d.get("Name")),
                    qty,
                    safe_str(d.get("Type")),
                    safe_str(d.get("Reference")),
                    safe_str(d.get("User")),
                    safe_str(d.get("Notes")),
                    year_val,
                    safe_str(d.get("Vendor_Name")),
                    safe_str(d.get("Invoice_No")),
                    unit_price,
                    invoice_total,
                    landed_unit_cost,
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Txn row error for {sku}: {e}")

    conn.commit()
    print(f"  Inventory Transactions: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_reservation_log(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and safe_str(row[0]) == "Res ID":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Reservation Log: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]
    seq_counter = [1]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))

        res_id = safe_str(d.get("Res ID"))
        order_key = safe_str(d.get("Order Key"))
        if not order_key:
            skipped += 1
            continue

        try:
            if not res_id:
                res_id = f"RES-MIGR-{seq_counter[0]:08d}"
                seq_counter[0] += 1

            action = safe_str(d.get("Action"))
            # Map legacy Excel action names to canonical names
            ACTION_MAP = {
                "RELEASE": "UNRESERVE",
                "RELEASE_FG": "UNALLOC_FG",
            }
            action = ACTION_MAP.get(action, action)
            if action not in ("RESERVE", "UNRESERVE", "ALLOC_FG", "UNALLOC_FG"):
                skipped += 1
                continue

            date_val = excel_date_to_iso(d.get("Date"))
            year_val = safe_int(d.get("Year"))
            if not year_val and date_val:
                try:
                    year_val = int(date_val[:4])
                except Exception:
                    year_val = datetime.now().year

            cur.execute(
                """INSERT OR IGNORE INTO reservation_log
                   (res_id, order_id, order_key, action, component_sku, reserved_qty, date, notes, year, line_type)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    res_id,
                    safe_str(d.get("Order ID")),
                    order_key,
                    action,
                    safe_str(d.get("Component SKU")),
                    safe_float(d.get("Reserved Qty")),
                    date_val,
                    safe_str(d.get("Notes")),
                    year_val,
                    safe_str(d.get("Line Type")),
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Reservation row error for {order_key}: {e}")

    # Update NextResSeq config
    cur.execute("SELECT value FROM config WHERE key='NextResSeq'")
    seq_row = cur.fetchone()
    cur_seq = int(seq_row[0]) if seq_row and seq_row[0] else 1
    if seq_counter[0] > cur_seq:
        cur.execute("UPDATE config SET value=? WHERE key='NextResSeq'", (str(seq_counter[0]),))

    conn.commit()
    print(f"  Reservation Log: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_scrap_waste(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and safe_str(row[0]) == "Date":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Scrap/Waste: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))

        sku = safe_str(d.get("SKU"))
        if not sku:
            skipped += 1
            continue

        try:
            cur.execute(
                """INSERT INTO scrap_waste_log
                   (date, sku, name, qty, reason, order_id, approved_by, posted_txn_id, posted_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    excel_date_to_iso(d.get("Date")),
                    sku,
                    safe_str(d.get("Name")),
                    safe_float(d.get("Qty (-)") or d.get("Qty")),
                    safe_str(d.get("Reason")),
                    safe_str(d.get("Order ID (optional)")),
                    safe_str(d.get("Approved By")),
                    safe_str(d.get("Posted_TxnID")),
                    excel_date_to_iso(d.get("Posted_At")),
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Scrap row error for {sku}: {e}")

    conn.commit()
    print(f"  Scrap/Waste: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_shortage_log(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and safe_str(row[0]) == "Time":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Shortage Log: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))
        order_key = safe_str(d.get("Order Key"))
        if not order_key:
            skipped += 1
            continue

        try:
            date_val = excel_date_to_iso(d.get("Time"))
            year_val = safe_int(d.get("Year"))
            if not year_val and date_val:
                try:
                    year_val = int(date_val[:4])
                except Exception:
                    year_val = datetime.now().year

            cur.execute(
                """INSERT INTO shortage_log
                   (time, order_key, fg_sku, component_sku, name, required, available, missing, notes, year)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    date_val,
                    order_key,
                    safe_str(d.get("FG SKU")),
                    safe_str(d.get("Component SKU")),
                    safe_str(d.get("Name")),
                    safe_float(d.get("Required")),
                    safe_float(d.get("Available")),
                    safe_float(d.get("Missing")),
                    safe_str(d.get("Notes")),
                    year_val,
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Shortage row error for {order_key}: {e}")

    conn.commit()
    print(f"  Shortage Log: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_price_history(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and safe_str(row[0]) == "Date":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Price History: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))
        sku = safe_str(d.get("SKU"))
        if not sku:
            skipped += 1
            continue

        try:
            cur.execute(
                """INSERT INTO price_history
                   (date, sku, qty, unit_price, invoice_total, landed_unit_cost, vendor_name, invoice_no, user, notes)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    excel_date_to_iso(d.get("Date")),
                    sku,
                    safe_float(d.get("Qty")),
                    safe_float(d.get("Unit_Price")),
                    safe_float(d.get("Invoice_Total")),
                    safe_float(d.get("Landed_Unit_Cost")),
                    safe_str(d.get("Vendor_Name")),
                    safe_str(d.get("Invoice_No")),
                    safe_str(d.get("User")),
                    safe_str(d.get("Notes")),
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  Price History row error for {sku}: {e}")

    conn.commit()
    print(f"  Price History: {imported} imported, {errors} errors, {skipped} skipped")


def migrate_monthly_opening_balance(ws, conn):
    cur = conn.cursor()
    imported = errors = skipped = 0

    rows = list(ws.iter_rows(values_only=True))
    header_row_idx = None
    for i, row in enumerate(rows):
        if row and safe_str(row[0]) == "Month":
            header_row_idx = i
            break

    if header_row_idx is None:
        print("  Monthly Opening Balance: header row not found")
        return

    headers = [str(h).strip() if h else f"_c{i}" for i, h in enumerate(rows[header_row_idx])]

    for row in rows[header_row_idx + 1:]:
        if not any(v is not None for v in row):
            continue
        d = dict(zip(headers, row))
        sku = safe_str(d.get("SKU"))
        month = safe_str(d.get("Month"))
        if not sku or not month:
            skipped += 1
            continue

        try:
            cur.execute(
                """INSERT OR REPLACE INTO monthly_opening_balance
                   (month, month_start, sku, name, type, opening_qty)
                   VALUES(?,?,?,?,?,?)""",
                (
                    month,
                    excel_date_to_iso(d.get("Month_Start")),
                    sku,
                    safe_str(d.get("Name")),
                    safe_str(d.get("Type")),
                    safe_float(d.get("Opening_Qty")) or 0,
                ),
            )
            imported += 1
        except Exception as e:
            errors += 1
            print(f"  MOB row error for {sku}/{month}: {e}")

    conn.commit()
    print(f"  Monthly Opening Balance: {imported} imported, {errors} errors, {skipped} skipped")


def update_sequences_from_data(conn):
    """Update NextTxnSeq and NextResSeq based on existing data to avoid conflicts."""
    cur = conn.cursor()

    # Find max numeric seq from txn_id
    cur.execute("SELECT txn_id FROM inventory_transactions WHERE txn_id LIKE 'TXN-%'")
    txn_ids = [r[0] for r in cur.fetchall()]
    max_txn = 0
    for tid in txn_ids:
        parts = tid.split("-")
        if len(parts) >= 3:
            try:
                max_txn = max(max_txn, int(parts[-1]))
            except ValueError:
                pass

    cur.execute("SELECT res_id FROM reservation_log WHERE res_id LIKE 'RES-%'")
    res_ids = [r[0] for r in cur.fetchall()]
    max_res = 0
    for rid in res_ids:
        parts = rid.split("-")
        if len(parts) >= 3:
            try:
                max_res = max(max_res, int(parts[-1]))
            except ValueError:
                pass

    if max_txn > 0:
        cur.execute("UPDATE config SET value=? WHERE key='NextTxnSeq'", (str(max_txn + 1),))
        print(f"  NextTxnSeq set to {max_txn + 1}")

    if max_res > 0:
        cur.execute("UPDATE config SET value=? WHERE key='NextResSeq'", (str(max_res + 1),))
        print(f"  NextResSeq set to {max_res + 1}")

    conn.commit()


def run_migration(excel_path=None):
    if excel_path is None:
        excel_path = DEFAULT_EXCEL

    if not os.path.exists(excel_path):
        print(f"ERROR: Excel file not found: {excel_path}")
        print("Usage: python migrate_from_excel.py [path_to_excel]")
        sys.exit(1)

    print(f"Starting migration from: {excel_path}")
    print()

    # Initialize database
    print("Initializing database...")
    database.init_db()
    conn = database.get_connection()

    try:
        print(f"Opening Excel file...")
        wb = openpyxl.load_workbook(
            excel_path,
            read_only=True,
            keep_vba=False,
            data_only=True,
        )
        print(f"Sheets found: {wb.sheetnames}")
        print()

        print("Migrating Config...")
        if "Config" in wb.sheetnames:
            migrate_config(wb["Config"], conn)
        else:
            print("  Config sheet not found, skipping")

        print("Migrating SKU Master...")
        if "Master_SKU" in wb.sheetnames:
            migrate_sku_master(wb["Master_SKU"], conn)
        else:
            print("  Master_SKU sheet not found, skipping")

        print("Migrating BOM...")
        if "BOM" in wb.sheetnames:
            migrate_bom(wb["BOM"], conn)
        else:
            print("  BOM sheet not found, skipping")

        print("Migrating Inventory Transactions...")
        if "Inventory_Transactions" in wb.sheetnames:
            migrate_inventory_transactions(wb["Inventory_Transactions"], conn)
        else:
            print("  Inventory_Transactions sheet not found, skipping")

        print("Migrating Reservation Log...")
        if "Reservation_Log" in wb.sheetnames:
            migrate_reservation_log(wb["Reservation_Log"], conn)
        else:
            print("  Reservation_Log sheet not found, skipping")

        print("Migrating Orders...")
        if "Orders" in wb.sheetnames:
            migrate_orders(wb["Orders"], conn)
        else:
            print("  Orders sheet not found, skipping")

        print("Migrating Scrap/Waste Log...")
        if "Scrap&Waste_Log" in wb.sheetnames:
            migrate_scrap_waste(wb["Scrap&Waste_Log"], conn)
        else:
            print("  Scrap&Waste_Log sheet not found, skipping")

        print("Migrating Shortage Log...")
        if "Shortage_Log" in wb.sheetnames:
            migrate_shortage_log(wb["Shortage_Log"], conn)
        else:
            print("  Shortage_Log sheet not found, skipping")

        print("Migrating Price History...")
        if "Price_History" in wb.sheetnames:
            migrate_price_history(wb["Price_History"], conn)
        else:
            print("  Price_History sheet not found, skipping")

        print("Migrating Monthly Opening Balance...")
        if "Monthly_Opening_Balance" in wb.sheetnames:
            migrate_monthly_opening_balance(wb["Monthly_Opening_Balance"], conn)
        else:
            print("  Monthly_Opening_Balance sheet not found, skipping")

        print()
        print("Updating sequence counters...")
        update_sequences_from_data(conn)

        print()
        print("Migration completed successfully!")
        print(f"Database saved to: {database.DB_PATH}")

    except Exception as e:
        print(f"\nFATAL ERROR during migration: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    excel_path = sys.argv[1] if len(sys.argv) > 1 else None
    run_migration(excel_path)
