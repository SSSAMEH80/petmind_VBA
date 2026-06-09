import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.purchase_service import (
    get_purchase_suggestions,
    record_purchase_receipt,
    get_price_history,
    get_all_vendors,
)


def show_purchasing():
    st.title("إدارة المشتريات")

    tabs = st.tabs(["اقتراحات الشراء", "تسجيل استلام", "تاريخ الأسعار"])

    with tabs[0]:
        _show_purchase_suggestions()

    with tabs[1]:
        _show_record_purchase()

    with tabs[2]:
        _show_price_history()


def _show_purchase_suggestions():
    st.subheader("اقتراحات الشراء")

    suggestions = get_purchase_suggestions()
    if not suggestions:
        st.success("المخزون بمستوى جيد، لا توجد اقتراحات شراء حالياً")
        return

    st.warning(f"يوجد **{len(suggestions)}** صنف يحتاج شراء")

    df = pd.DataFrame(suggestions)
    col_rename = {
        "sku": "الكود",
        "name": "الاسم",
        "unit": "الوحدة",
        "on_hand": "الرصيد الفعلي",
        "reserved": "المحجوز",
        "available": "المتاح",
        "min_stock": "الحد الأدنى",
        "extra_qty": "كمية إضافية",
        "target": "الهدف",
        "suggested_qty": "الكمية المقترحة",
        "reason": "السبب",
        "lead_time_days": "أيام الاستلام",
        "status": "الحالة",
    }
    show_cols = [c for c in col_rename.keys() if c in df.columns]
    df_display = df[show_cols].rename(columns=col_rename)

    def color_reason(val):
        if val == "Below MinStock":
            return "background-color: #ffcccc"
        elif val == "Below MinStock + Extra Qty":
            return "background-color: #fff3cc"
        return ""

    st.dataframe(
        df_display.style.applymap(color_reason, subset=["السبب"]),
        use_container_width=True,
    )

    # Quick summary
    st.markdown("---")
    col1, col2 = st.columns(2)
    with col1:
        below_min = sum(1 for s in suggestions if s["reason"] == "Below MinStock")
        st.metric("أصناف أقل من الحد الأدنى", below_min)
    with col2:
        total_value_est = sum(s["suggested_qty"] for s in suggestions)
        st.metric("إجمالي الكميات المقترحة", f"{total_value_est:,.1f}")


def _show_record_purchase():
    st.subheader("تسجيل استلام مشتريات")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT sku, name, unit FROM sku_master WHERE type='COMP' AND active='Yes' ORDER BY sku")
    comp_rows = cur.fetchall()
    conn.close()
    sku_options = [f"{r['sku']} - {r['name']}" for r in comp_rows]

    # Get suggestions to pre-fill
    suggestions = get_purchase_suggestions()
    sugg_skus = [s["sku"] for s in suggestions]

    vendors = get_all_vendors()
    vendor_options = [""] + vendors

    with st.form("purchase_receipt_form"):
        col1, col2 = st.columns(2)
        with col1:
            selected_sku = st.selectbox(
                "الصنف *",
                sku_options if sku_options else ["لا توجد أصناف"],
                help="يُنصح بالشراء من قائمة الاقتراحات"
            )
            qty = st.number_input("الكمية المستلمة *", min_value=0.01, value=1.0, step=1.0)
            vendor_name = st.text_input("اسم المورد")
        with col2:
            invoice_no = st.text_input("رقم الفاتورة")
            unit_price = st.number_input("سعر الوحدة", min_value=0.0, value=0.0, step=0.01)
            overhead_total = st.number_input("تكاليف إضافية (شحن / جمارك)", min_value=0.0, value=0.0, step=0.01)

        notes = st.text_area("ملاحظات")
        user_input = st.text_input("المستخدم", value="System")

        # Show landed cost preview
        if unit_price > 0 and qty > 0:
            total_cost = (unit_price * qty) + overhead_total
            landed = total_cost / qty
            st.info(f"التكلفة المحمولة للوحدة = {landed:.4f} (إجمالي الفاتورة: {unit_price * qty:.2f} + عام: {overhead_total:.2f})")

        submitted = st.form_submit_button("تسجيل الاستلام")
        if submitted:
            if not selected_sku or selected_sku == "لا توجد أصناف":
                st.error("يرجى اختيار صنف")
            elif qty <= 0:
                st.error("الكمية يجب أن تكون أكبر من صفر")
            else:
                sku = selected_sku.split(" - ")[0]
                txn_id = record_purchase_receipt(
                    sku=sku,
                    qty=qty,
                    vendor_name=vendor_name,
                    invoice_no=invoice_no,
                    unit_price=unit_price if unit_price > 0 else None,
                    overhead_total=overhead_total if overhead_total > 0 else None,
                    user=user_input,
                    notes=notes,
                )
                if txn_id:
                    st.success(f"تم تسجيل الاستلام بنجاح. رقم المعاملة: {txn_id}")
                    st.rerun()
                else:
                    st.error("فشل تسجيل الاستلام")


def _show_price_history():
    st.subheader("تاريخ الأسعار")

    col1, col2 = st.columns(2)
    with col1:
        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT sku FROM price_history ORDER BY sku")
        hist_skus = ["الكل"] + [r["sku"] for r in cur.fetchall()]
        conn.close()
        selected_sku = st.selectbox("الصنف", hist_skus, key="ph_sku_filter")
    with col2:
        limit = st.number_input("عدد الصفوف", min_value=10, max_value=1000, value=100, step=10, key="ph_limit")

    sku_filter = None if selected_sku == "الكل" else selected_sku
    history = get_price_history(sku=sku_filter, limit=int(limit))

    if not history:
        st.info("لا توجد سجلات أسعار")
        return

    st.write(f"عدد السجلات: **{len(history)}**")
    df = pd.DataFrame(history)
    col_rename = {
        "date": "التاريخ",
        "sku": "الكود",
        "qty": "الكمية",
        "unit_price": "سعر الوحدة",
        "invoice_total": "إجمالي الفاتورة",
        "landed_unit_cost": "التكلفة المحمولة",
        "vendor_name": "المورد",
        "invoice_no": "رقم الفاتورة",
        "user": "المستخدم",
        "notes": "ملاحظات",
    }
    show_cols = [c for c in col_rename.keys() if c in df.columns]
    df_display = df[show_cols].rename(columns=col_rename)
    st.dataframe(df_display, use_container_width=True)

    # Show price trend if single SKU selected
    if sku_filter and len(history) > 1:
        st.markdown("---")
        st.subheader(f"اتجاه سعر {sku_filter}")
        df_trend = df[["date", "landed_unit_cost"]].dropna().sort_values("date")
        if not df_trend.empty:
            st.line_chart(df_trend.set_index("date")["landed_unit_cost"])
