import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.order_service import (
    get_orders,
    get_order_by_key,
    update_order_status,
    add_manual_line,
    get_shortage_orders,
)

ALL_STATUSES = [
    "processing", "on_hold", "pending_payment", "pending", "shipped",
    "completed", "cancelled", "failed", "draft", "refunded", "cancel_request", "ready",
]


def show_orders():
    st.title("إدارة الطلبات")

    tabs = st.tabs(["قائمة الطلبات", "إضافة أمر يدوي", "الطلبات ذات النقص"])

    with tabs[0]:
        _show_orders_list()

    with tabs[1]:
        _show_add_manual_line()

    with tabs[2]:
        _show_shortage_orders()


def _show_orders_list():
    st.subheader("قائمة الطلبات")

    col1, col2, col3 = st.columns([2, 2, 2])
    with col1:
        status_options = ["الكل"] + ALL_STATUSES
        selected_status = st.selectbox("فلترة بالحالة", status_options, key="order_status_filter")
    with col2:
        search_text = st.text_input("بحث (رقم الطلب / اسم العميل)", key="order_search")
    with col3:
        show_canceled = st.checkbox("إظهار الملغية", value=False, key="show_canceled")

    status_filter = None if selected_status == "الكل" else selected_status
    orders = get_orders(status_filter=status_filter, active_only=not show_canceled)

    if search_text:
        search_lower = search_text.lower()
        orders = [
            o for o in orders
            if search_lower in str(o.get("order_id", "")).lower()
            or search_lower in str(o.get("order_key", "")).lower()
            or search_lower in str(o.get("customer_name", "")).lower()
        ]

    if not orders:
        st.info("لا توجد طلبات مطابقة للفلتر")
        return

    st.write(f"عدد الطلبات: **{len(orders)}**")

    display_cols = [
        "order_key", "customer_name", "eff_finished_sku", "eff_qty",
        "sales_status_en", "wms_status_ar", "shortage_flag", "order_date", "last_action_at"
    ]
    col_rename = {
        "order_key": "مفتاح الطلب",
        "customer_name": "العميل",
        "eff_finished_sku": "المنتج",
        "eff_qty": "الكمية",
        "sales_status_en": "الحالة (EN)",
        "wms_status_ar": "حالة المخزن",
        "shortage_flag": "نقص",
        "order_date": "تاريخ الطلب",
        "last_action_at": "آخر إجراء",
    }

    df = pd.DataFrame(orders)
    show_cols = [c for c in display_cols if c in df.columns]
    df_display = df[show_cols].rename(columns=col_rename)
    st.dataframe(df_display, use_container_width=True)

    st.markdown("---")
    st.subheader("تحديث حالة الطلب")

    order_keys = [o["order_key"] for o in orders]
    selected_key = st.selectbox("اختر مفتاح الطلب", order_keys, key="sel_order_key")

    if selected_key:
        order = get_order_by_key(selected_key)
        if order:
            col1, col2 = st.columns(2)
            with col1:
                st.write(f"**العميل:** {order.get('customer_name', 'N/A')}")
                st.write(f"**المنتج:** {order.get('eff_finished_sku', 'N/A')} × {order.get('eff_qty', 1)}")
                st.write(f"**الحالة الحالية:** {order.get('sales_status_en', 'N/A')}")
            with col2:
                st.write(f"**حالة المخزن:** {order.get('wms_status_ar', 'N/A')}")
                st.write(f"**نقص:** {order.get('shortage_flag', 'NO')}")
                if order.get("shortage_notes"):
                    st.write(f"**ملاحظات النقص:** {order.get('shortage_notes')}")

            new_status = st.selectbox(
                "الحالة الجديدة",
                ALL_STATUSES,
                key="new_status_select"
            )
            user_input = st.text_input("المستخدم", value="System", key="status_user")

            if st.button("تحديث الحالة", key="btn_update_status"):
                success, message = update_order_status(selected_key, new_status, user=user_input)
                if success:
                    st.success(f"تم التحديث: {message}")
                    st.rerun()
                else:
                    st.error(f"فشل التحديث: {message}")

            st.markdown("---")
            st.subheader("إضافة ملاحظة")
            note_text = st.text_area("الملاحظة", key="order_note_text")
            if st.button("حفظ الملاحظة", key="btn_save_note"):
                if note_text.strip():
                    conn = database.get_connection()
                    cur = conn.cursor()
                    cur.execute(
                        "UPDATE orders SET local_edit_notes=? WHERE order_key=?",
                        (note_text.strip(), selected_key),
                    )
                    conn.commit()
                    conn.close()
                    st.success("تم حفظ الملاحظة")
                    st.rerun()
                else:
                    st.warning("يرجى كتابة ملاحظة أولاً")


def _show_add_manual_line():
    st.subheader("إضافة أمر يدوي")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT sku, name FROM sku_master WHERE type='FG' AND active='Yes' ORDER BY sku")
    fg_skus = [f"{r['sku']} - {r['name']}" for r in cur.fetchall()]
    conn.close()

    with st.form("add_manual_order_form"):
        col1, col2 = st.columns(2)
        with col1:
            order_id = st.text_input("رقم الأمر *", placeholder="مثال: MAN-001")
            selected_fg = st.selectbox("المنتج النهائي *", fg_skus if fg_skus else ["لا توجد منتجات"])
            qty = st.number_input("الكمية *", min_value=0.1, value=1.0, step=0.5)
        with col2:
            customer_name = st.text_input("اسم العميل *")
            user_input = st.text_input("المستخدم", value="System")
            notes = st.text_area("ملاحظات")

        submitted = st.form_submit_button("إنشاء الأمر")

        if submitted:
            if not order_id or not customer_name or not selected_fg:
                st.error("يرجى تعبئة جميع الحقول المطلوبة (*)")
            elif selected_fg == "لا توجد منتجات":
                st.error("لا توجد منتجات نهائية في قاعدة البيانات")
            else:
                fg_sku = selected_fg.split(" - ")[0]
                ok_key, msg = add_manual_line(
                    order_id=order_id,
                    fg_sku=fg_sku,
                    qty=qty,
                    customer_name=customer_name,
                    notes=notes,
                    user=user_input,
                )
                if ok_key:
                    st.success(f"تم إنشاء الأمر: {ok_key}")
                else:
                    st.error(f"فشل إنشاء الأمر: {msg}")


def _show_shortage_orders():
    st.subheader("الطلبات ذات النقص في المخزون")
    shortage_orders = get_shortage_orders()

    if not shortage_orders:
        st.success("لا توجد طلبات بها نقص في المخزون")
        return

    st.warning(f"يوجد **{len(shortage_orders)}** طلب بها نقص في المخزون")

    df = pd.DataFrame(shortage_orders)
    show_cols = [c for c in ["order_key", "customer_name", "eff_finished_sku", "eff_qty",
                              "wms_status_ar", "shortage_notes", "order_date"]
                 if c in df.columns]
    df_display = df[show_cols].rename(columns={
        "order_key": "مفتاح الطلب",
        "customer_name": "العميل",
        "eff_finished_sku": "المنتج",
        "eff_qty": "الكمية",
        "wms_status_ar": "حالة المخزن",
        "shortage_notes": "تفاصيل النقص",
        "order_date": "تاريخ الطلب",
    })
    st.dataframe(df_display, use_container_width=True)

    # Show shortage log
    st.markdown("---")
    st.subheader("سجل النقص التفصيلي")
    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM shortage_log ORDER BY time DESC LIMIT 100")
    shortage_rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    if shortage_rows:
        df_sl = pd.DataFrame(shortage_rows)
        st.dataframe(df_sl, use_container_width=True)
    else:
        st.info("لا توجد سجلات نقص")
