import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "petmind_wms.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_connection()
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS config (
        key TEXT PRIMARY KEY,
        value TEXT,
        notes TEXT
    );

    CREATE TABLE IF NOT EXISTS sku_master (
        sku TEXT PRIMARY KEY,
        type TEXT CHECK(type IN ('COMP', 'FG')),
        name TEXT,
        unit TEXT,
        min_stock REAL DEFAULT 0,
        extra_qty REAL DEFAULT 0,
        lead_time_days INTEGER DEFAULT 0,
        active TEXT DEFAULT 'Yes'
    );

    CREATE TABLE IF NOT EXISTS bom (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_sku TEXT NOT NULL,
        component_sku TEXT NOT NULL,
        qty_per_unit REAL NOT NULL DEFAULT 1,
        uom_code TEXT,
        uom_factor REAL DEFAULT 1,
        min_qty REAL DEFAULT 0,
        UNIQUE(product_sku, component_sku)
    );

    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id TEXT,
        order_key TEXT UNIQUE NOT NULL,
        order_date TEXT,
        customer_name TEXT,
        customer_phone TEXT,
        customer_email TEXT,
        shipping_address TEXT,
        order_total REAL,
        pet_breed TEXT,
        pet_age TEXT,
        pet_weight_kg REAL,
        finished_sku TEXT,
        eff_finished_sku TEXT,
        qty REAL DEFAULT 1,
        eff_qty REAL DEFAULT 1,
        sales_status_en TEXT,
        sales_status_ar TEXT,
        wms_status_ar TEXT,
        shortage_flag TEXT DEFAULT 'NO',
        shortage_notes TEXT,
        ready_posted_at TEXT,
        ship_posted_at TEXT,
        fg_alloc_posted_at TEXT,
        qty_fg_allocated REAL DEFAULT 0,
        qty_to_produce REAL DEFAULT 0,
        stock_ok TEXT,
        is_manual_line INTEGER DEFAULT 0,
        parent_order_id TEXT,
        local_finished_sku TEXT,
        local_is_canceled INTEGER DEFAULT 0,
        local_edit_notes TEXT,
        last_action_at TEXT,
        import_source TEXT,
        woo_line_item_id TEXT
    );

    CREATE TABLE IF NOT EXISTS inventory_transactions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        txn_id TEXT UNIQUE NOT NULL,
        order_key TEXT,
        date TEXT,
        sku TEXT,
        name TEXT,
        qty REAL,
        txn_type TEXT,
        reference TEXT,
        user TEXT,
        notes TEXT,
        year INTEGER,
        vendor_name TEXT,
        invoice_no TEXT,
        unit_price REAL,
        invoice_total REAL,
        landed_unit_cost REAL
    );

    CREATE TABLE IF NOT EXISTS reservation_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        res_id TEXT UNIQUE NOT NULL,
        order_id TEXT,
        order_key TEXT,
        action TEXT CHECK(action IN ('RESERVE','UNRESERVE','ALLOC_FG','UNALLOC_FG')),
        component_sku TEXT,
        reserved_qty REAL,
        date TEXT,
        notes TEXT,
        year INTEGER,
        line_type TEXT
    );

    CREATE TABLE IF NOT EXISTS production_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        prod_id TEXT UNIQUE NOT NULL,
        order_id TEXT,
        order_key TEXT,
        finished_sku TEXT,
        qty_produced REAL,
        date TEXT,
        user TEXT,
        notes TEXT
    );

    CREATE TABLE IF NOT EXISTS production_components (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        prod_id TEXT,
        component_sku TEXT,
        used_qty REAL
    );

    CREATE TABLE IF NOT EXISTS scrap_waste_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT,
        sku TEXT,
        name TEXT,
        qty REAL,
        reason TEXT,
        order_id TEXT,
        approved_by TEXT,
        posted_txn_id TEXT,
        posted_at TEXT
    );

    CREATE TABLE IF NOT EXISTS shortage_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        time TEXT,
        order_key TEXT,
        fg_sku TEXT,
        component_sku TEXT,
        name TEXT,
        required REAL,
        available REAL,
        missing REAL,
        notes TEXT,
        year INTEGER
    );

    CREATE TABLE IF NOT EXISTS price_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT,
        sku TEXT,
        qty REAL,
        unit_price REAL,
        invoice_total REAL,
        landed_unit_cost REAL,
        vendor_name TEXT,
        invoice_no TEXT,
        user TEXT,
        notes TEXT
    );

    CREATE TABLE IF NOT EXISTS monthly_opening_balance (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        month TEXT,
        month_start TEXT,
        sku TEXT,
        name TEXT,
        type TEXT,
        opening_qty REAL,
        UNIQUE(month, sku)
    );
    """)

    # Drop and recreate inventory_balance view
    cur.execute("DROP VIEW IF EXISTS inventory_balance")
    cur.execute("""
    CREATE VIEW inventory_balance AS
    SELECT
        s.sku,
        s.name,
        s.type,
        s.min_stock,
        s.unit,
        COALESCE(SUM(t.qty), 0) AS on_hand,
        COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                  WHERE r.component_sku = s.sku AND r.action IN ('RESERVE','ALLOC_FG')),0) -
        COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                  WHERE r.component_sku = s.sku AND r.action IN ('UNRESERVE','UNALLOC_FG')),0) AS reserved,
        COALESCE(SUM(t.qty), 0) - (
            COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                      WHERE r.component_sku = s.sku AND r.action IN ('RESERVE','ALLOC_FG')),0) -
            COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                      WHERE r.component_sku = s.sku AND r.action IN ('UNRESERVE','UNALLOC_FG')),0)
        ) AS available,
        CASE
            WHEN COALESCE(SUM(t.qty), 0) < 0 THEN 'NEGATIVE'
            WHEN (COALESCE(SUM(t.qty), 0) - (
                COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                          WHERE r.component_sku = s.sku AND r.action IN ('RESERVE','ALLOC_FG')),0) -
                COALESCE((SELECT SUM(r.reserved_qty) FROM reservation_log r
                          WHERE r.component_sku = s.sku AND r.action IN ('UNRESERVE','UNALLOC_FG')),0)
            )) < s.min_stock THEN 'LOW'
            ELSE 'OK'
        END AS status
    FROM sku_master s
    LEFT JOIN inventory_transactions t ON t.sku = s.sku
    WHERE s.active = 'Yes'
    GROUP BY s.sku, s.name, s.type, s.min_stock, s.unit
    """)

    # Insert default config values if not present
    defaults = [
        ("GoLiveDate", "", "Go live date"),
        ("NextTxnSeq", "1", "Next transaction sequence number"),
        ("NextResSeq", "1", "Next reservation sequence number"),
        ("NextProdSeq", "1", "Next production sequence number"),
        ("DefaultUser", "System", "Default user name"),
        ("AllowNegativeStock", "No", "Allow negative stock"),
        ("AutoReserveOnNew", "Yes", "Auto reserve on new processing order"),
        ("WooBaseUrl", "", "WooCommerce base URL"),
        ("WooConsumerKey", "", "WooCommerce consumer key"),
        ("WooConsumerSecret", "", "WooCommerce consumer secret"),
        ("WooLastOrderID", "0", "Last imported WooCommerce order ID"),
        ("WooPerPage", "100", "WooCommerce orders per page"),
        ("ApiTimeoutSec", "30", "API timeout in seconds"),
        ("WooStatusFilter", "processing,completed,shipped", "WooCommerce status filter"),
        ("cfgIncludeClosedOrders", "No", "Include closed orders"),
        ("WooLastSyncUTC", "", "Last WooCommerce sync UTC time"),
    ]
    for key, value, notes in defaults:
        cur.execute(
            "INSERT OR IGNORE INTO config(key, value, notes) VALUES(?,?,?)",
            (key, value, notes)
        )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully.")
