import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from services.inventory_service import get_all_balances
from services.order_service import get_order_summary, get_action_lines, get_shortage_orders
from services.purchase_service import get_purchase_suggestions


def show_dashboard():
    st.title("لوحة التحكم")
    st.markdown("---")

    # ---- KPI Cards ----
    summary = get_order_summary()
    balances = get_all_balances()
    low_stock = [b for b in balances if b["status"] in ("LOW", "NEGATIVE")]
    shortage_orders = get_shortage_orders()
    ready_for_prod = summary.get("ready_for_production", 0)

    total_active = sum(
        v for k, v in summary.items()
        if k not in ("ready_for_production", "shortage")
        and k in ("processing", "on_hold", "ready", "pending_payment", "pending")
    )

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("الطلبات النشطة", total_active, help="processing + on_hold + ready + pending")
    with col2:
        st.metric("جاهز للإنتاج", ready_for_prod, help="Orders with wms_status = جاهز للإنتاج")
    with col3:
        st.metric("أصناف منخفضة المخزون", len(low_stock), help="LOW or NEGATIVE status")
    with col4:
        st.metric("طلبات بها نقص", len(shortage_orders), help="shortage_flag = YES")

    st.markdown("---")

    # ---- Orders Needing Action ----
    st.subheader("الطلبات التي تحتاج إجراء")
    action_lines = get_action_lines()
    if action_lines:
        df_actions = pd.DataFrame(action_lines)
        cols_show = [c for c in ["order_key", "customer_name", "eff_finished_sku", "eff_qty",
                                  "sales_status_en", "wms_status_ar", "shortage_flag", "order_date"]
                     if c in df_actions.columns]
        df_display = df_actions[cols_show].rename(columns={
            "order_key": "مفتاح الطلب",
            "customer_name": "العميل",
            "eff_finished_sku": "المنتج",
            "eff_qty": "الكمية",
            "sales_status_en": "الحالة (EN)",
            "wms_status_ar": "حالة المخزن",
            "shortage_flag": "نقص",
            "order_date": "تاريخ الطلب",
        })
        st.dataframe(df_display, use_container_width=True)
    else:
        st.info("لا توجد طلبات تحتاج إجراء حالياً")

    st.markdown("---")

    # ---- Low / Negative Stock ----
    st.subheader("الأصناف منخفضة المخزون")
    if low_stock:
        df_low = pd.DataFrame(low_stock)
        cols_show = [c for c in ["sku", "name", "type", "on_hand", "reserved", "available", "min_stock", "unit", "status"]
                     if c in df_low.columns]
        df_display = df_low[cols_show].rename(columns={
            "sku": "الكود",
            "name": "الاسم",
            "type": "النوع",
            "on_hand": "الرصيد الفعلي",
            "reserved": "المحجوز",
            "available": "المتاح",
            "min_stock": "الحد الأدنى",
            "unit": "الوحدة",
            "status": "الحالة",
        })

        def color_status(val):
            if val == "NEGATIVE":
                return "background-color: #ffcccc"
            elif val == "LOW":
                return "background-color: #fff3cc"
            return ""

        st.dataframe(
            df_display.style.applymap(color_status, subset=["الحالة"]),
            use_container_width=True,
        )
    else:
        st.success("جميع الأصناف بمستوى مخزون مناسب")

    st.markdown("---")

    # ---- Top Purchase Suggestions ----
    st.subheader("أفضل 10 اقتراحات شراء")
    suggestions = get_purchase_suggestions()[:10]
    if suggestions:
        df_sugg = pd.DataFrame(suggestions)
        cols_show = [c for c in ["sku", "name", "available", "min_stock", "target", "suggested_qty", "reason"]
                     if c in df_sugg.columns]
        df_display = df_sugg[cols_show].rename(columns={
            "sku": "الكود",
            "name": "الاسم",
            "available": "المتاح",
            "min_stock": "الحد الأدنى",
            "target": "الهدف",
            "suggested_qty": "الكمية المقترحة",
            "reason": "السبب",
        })
        st.dataframe(df_display, use_container_width=True)
    else:
        st.success("لا توجد اقتراحات شراء حالياً")

    # ---- Status Breakdown ----
    st.markdown("---")
    st.subheader("توزيع الطلبات حسب الحالة")
    status_data = {k: v for k, v in summary.items()
                   if k not in ("ready_for_production", "shortage") and v > 0}
    if status_data:
        df_status = pd.DataFrame(
            list(status_data.items()), columns=["الحالة", "العدد"]
        )
        st.bar_chart(df_status.set_index("الحالة"))
