import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.inventory_service import get_all_balances, add_transaction, get_transactions


def show_inventory():
    st.title("إدارة المخزون")

    tabs = st.tabs(["رصيد المخزون", "استلام مشتريات", "تسوية مخزون", "سجل المعاملات"])

    with tabs[0]:
        _show_balance_table()

    with tabs[1]:
        _show_stock_receipt()

    with tabs[2]:
        _show_stock_adjustment()

    with tabs[3]:
        _show_transaction_history()


def _show_balance_table():
    st.subheader("رصيد المخزون")

    col1, col2 = st.columns(2)
    with col1:
        type_filter = st.selectbox("نوع الصنف", ["الكل", "COMP", "FG"], key="inv_type_filter")
    with col2:
        status_filter = st.selectbox("الحالة", ["الكل", "OK", "LOW", "NEGATIVE"], key="inv_status_filter")

    balances = get_all_balances()

    if type_filter != "الكل":
        balances = [b for b in balances if b.get("type") == type_filter]
    if status_filter != "الكل":
        balances = [b for b in balances if b.get("status") == status_filter]

    if not balances:
        st.info("لا توجد بيانات مخزون مطابقة للفلتر")
        return

    st.write(f"عدد الأصناف: **{len(balances)}**")

    df = pd.DataFrame(balances)
    col_rename = {
        "sku": "الكود",
        "name": "الاسم",
        "type": "النوع",
        "on_hand": "الرصيد الفعلي",
        "reserved": "المحجوز",
        "available": "المتاح",
        "min_stock": "الحد الأدنى",
        "unit": "الوحدة",
        "status": "الحالة",
    }
    show_cols = [c for c in ["sku", "name", "type", "on_hand", "reserved", "available", "min_stock", "unit", "status"]
                 if c in df.columns]
    df_display = df[show_cols].rename(columns=col_rename)

    def highlight_status(row):
        status = row.get("الحالة", "")
        if status == "NEGATIVE":
            return ["background-color: #ffcccc"] * len(row)
        elif status == "LOW":
            return ["background-color: #fff3cc"] * len(row)
        else:
            return ["background-color: #ccffcc"] * len(row)

    styled_df = df_display.style.apply(highlight_status, axis=1)
    st.dataframe(styled_df, use_container_width=True)

    # Summary metrics
    st.markdown("---")
    col1, col2, col3 = st.columns(3)
    neg = sum(1 for b in get_all_balances() if b["status"] == "NEGATIVE")
    low = sum(1 for b in get_all_balances() if b["status"] == "LOW")
    ok = sum(1 for b in get_all_balances() if b["status"] == "OK")
    with col1:
        st.metric("رصيد سالب", neg)
    with col2:
        st.metric("منخفض", low)
    with col3:
        st.metric("جيد", ok)


def _show_stock_receipt():
    st.subheader("استلام مشتريات جديدة")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT sku, name FROM sku_master WHERE active='Yes' ORDER BY type, sku")
    sku_options = [f"{r['sku']} - {r['name']}" for r in cur.fetchall()]
    conn.close()

    with st.form("stock_receipt_form"):
        col1, col2 = st.columns(2)
        with col1:
            selected_sku = st.selectbox("الصنف *", sku_options if sku_options else ["لا توجد أصناف"])
            qty = st.number_input("الكمية *", min_value=0.01, value=1.0, step=1.0)
            vendor_name = st.text_input("اسم المورد")
        with col2:
            invoice_no = st.text_input("رقم الفاتورة")
            unit_price = st.number_input("سعر الوحدة", min_value=0.0, value=0.0, step=0.01)
            overhead_total = st.number_input("تكلفة إضافية (شحن/جمارك)", min_value=0.0, value=0.0, step=0.01)
        notes = st.text_area("ملاحظات")
        user_input = st.text_input("المستخدم", value="System")

        submitted = st.form_submit_button("تسجيل الاستلام")
        if submitted:
            if not selected_sku or selected_sku == "لا توجد أصناف":
                st.error("يرجى اختيار صنف")
            elif qty <= 0:
                st.error("الكمية يجب أن تكون أكبر من صفر")
            else:
                sku = selected_sku.split(" - ")[0]
                txn_id = add_transaction(
                    sku=sku,
                    qty=qty,
                    txn_type="Purchase Receipt",
                    user=user_input,
                    notes=notes or f"Purchase from {vendor_name}",
                    vendor_name=vendor_name,
                    invoice_no=invoice_no,
                    unit_price=unit_price if unit_price > 0 else None,
                    overhead_total=overhead_total if overhead_total > 0 else None,
                )
                if txn_id:
                    st.success(f"تم تسجيل الاستلام بنجاح. رقم المعاملة: {txn_id}")
                    st.rerun()
                else:
                    st.error("فشل تسجيل الاستلام")


def _show_stock_adjustment():
    st.subheader("تسوية المخزون")
    st.info("استخدم قيمة موجبة للإضافة وقيمة سالبة للخصم")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT sku, name FROM sku_master WHERE active='Yes' ORDER BY type, sku")
    sku_options = [f"{r['sku']} - {r['name']}" for r in cur.fetchall()]
    conn.close()

    with st.form("stock_adjustment_form"):
        col1, col2 = st.columns(2)
        with col1:
            selected_sku = st.selectbox("الصنف *", sku_options if sku_options else ["لا توجد أصناف"])
            qty = st.number_input("الكمية (+ إضافة / - خصم) *", value=0.0, step=1.0)
        with col2:
            reason = st.text_input("سبب التسوية *")
            user_input = st.text_input("المستخدم", value="System")
        notes = st.text_area("ملاحظات إضافية")

        submitted = st.form_submit_button("تطبيق التسوية")
        if submitted:
            if not selected_sku or selected_sku == "لا توجد أصناف":
                st.error("يرجى اختيار صنف")
            elif qty == 0:
                st.error("الكمية يجب أن تكون مختلفة عن صفر")
            elif not reason.strip():
                st.error("يرجى إدخال سبب التسوية")
            else:
                sku = selected_sku.split(" - ")[0]
                txn_id = add_transaction(
                    sku=sku,
                    qty=qty,
                    txn_type="Adjustment",
                    user=user_input,
                    notes=f"Adjustment: {reason}. {notes}".strip(),
                )
                if txn_id:
                    action = "إضافة" if qty > 0 else "خصم"
                    st.success(f"تم تطبيق التسوية ({action} {abs(qty)}). رقم المعاملة: {txn_id}")
                    st.rerun()
                else:
                    st.error("فشل تطبيق التسوية")


def _show_transaction_history():
    st.subheader("سجل معاملات المخزون")

    col1, col2, col3 = st.columns(3)
    with col1:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT sku, name FROM sku_master WHERE active='Yes' ORDER BY sku")
        sku_rows = cur.fetchall()
        conn.close()
        sku_options = ["الكل"] + [f"{r['sku']} - {r['name']}" for r in sku_rows]
        selected_sku_filter = st.selectbox("الصنف", sku_options, key="txn_sku_filter")
    with col2:
        txn_types = ["الكل", "Purchase Receipt", "Consume", "FG Production", "FG Return",
                     "Adjustment", "SCRAP", "Opening Balance"]
        selected_type = st.selectbox("نوع المعاملة", txn_types, key="txn_type_filter")
    with col3:
        limit = st.number_input("عدد الصفوف", min_value=10, max_value=1000, value=100, step=10)

    sku_filter = None
    if selected_sku_filter != "الكل":
        sku_filter = selected_sku_filter.split(" - ")[0]

    type_filter = None if selected_type == "الكل" else selected_type

    txns = get_transactions(sku=sku_filter, txn_type=type_filter, limit=int(limit))

    if not txns:
        st.info("لا توجد معاملات مطابقة")
        return

    st.write(f"عدد المعاملات: **{len(txns)}**")
    df = pd.DataFrame(txns)
    show_cols = [c for c in ["txn_id", "date", "sku", "name", "qty", "txn_type", "order_key",
                               "vendor_name", "invoice_no", "unit_price", "user", "notes"]
                 if c in df.columns]
    col_rename = {
        "txn_id": "رقم المعاملة",
        "date": "التاريخ",
        "sku": "الكود",
        "name": "الاسم",
        "qty": "الكمية",
        "txn_type": "النوع",
        "order_key": "مفتاح الطلب",
        "vendor_name": "المورد",
        "invoice_no": "رقم الفاتورة",
        "unit_price": "سعر الوحدة",
        "user": "المستخدم",
        "notes": "ملاحظات",
    }
    df_display = df[show_cols].rename(columns=col_rename)
    st.dataframe(df_display, use_container_width=True)
