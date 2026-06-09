import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database
from services.production_service import (
    get_production_queue,
    post_production,
    post_scrap,
    get_production_log,
    get_scrap_log,
)
from services.inventory_service import get_all_balances


def show_production():
    st.title("إدارة الإنتاج")

    tabs = st.tabs(["قائمة الإنتاج", "سجل الإنتاج", "الهوالك والتالف"])

    with tabs[0]:
        _show_production_queue()

    with tabs[1]:
        _show_production_log()

    with tabs[2]:
        _show_scrap_waste()


def _show_production_queue():
    st.subheader("قائمة الإنتاج - الطلبات الجاهزة")

    queue = get_production_queue()
    if not queue:
        st.info("لا توجد طلبات جاهزة للإنتاج حالياً")
        return

    st.write(f"عدد الطلبات الجاهزة: **{len(queue)}**")

    for idx, order in enumerate(queue):
        order_key = order.get("order_key", "")
        fg_sku = order.get("eff_finished_sku") or order.get("finished_sku", "")
        qty = float(order.get("eff_qty") or order.get("qty") or 1)
        customer = order.get("customer_name", "N/A")
        fg_name = order.get("fg_name", fg_sku)

        with st.expander(f"📦 {order_key} | {customer} | {fg_sku} × {qty}"):
            col1, col2 = st.columns(2)
            with col1:
                st.write(f"**مفتاح الطلب:** {order_key}")
                st.write(f"**العميل:** {customer}")
                st.write(f"**المنتج:** {fg_name} ({fg_sku})")
                st.write(f"**الكمية:** {qty}")
            with col2:
                st.write(f"**تاريخ الطلب:** {order.get('order_date', 'N/A')}")
                st.write(f"**حالة المخزن:** {order.get('wms_status_ar', 'N/A')}")
                st.write(f"**نقص:** {order.get('shortage_flag', 'NO')}")

            # Show BOM requirements
            conn = database.get_connection()
            cur = conn.cursor()
            cur.execute(
                """SELECT b.component_sku, s.name, b.qty_per_unit * ? AS required_qty,
                          COALESCE(ib.available, 0) AS available,
                          b.uom_code
                   FROM bom b
                   LEFT JOIN sku_master s ON s.sku = b.component_sku
                   LEFT JOIN inventory_balance ib ON ib.sku = b.component_sku
                   WHERE b.product_sku = ?""",
                (qty, fg_sku),
            )
            bom_rows = [dict(r) for r in cur.fetchall()]
            conn.close()

            if bom_rows:
                st.markdown("**مكونات الإنتاج:**")
                df_bom = pd.DataFrame(bom_rows)
                df_bom["كافي؟"] = df_bom.apply(
                    lambda r: "✅" if r["available"] >= r["required_qty"] else "❌", axis=1
                )
                df_bom = df_bom.rename(columns={
                    "component_sku": "كود المكون",
                    "name": "الاسم",
                    "required_qty": "الكمية المطلوبة",
                    "available": "المتاح",
                    "uom_code": "الوحدة",
                })
                st.dataframe(df_bom, use_container_width=True)

            all_ok = all(r["available"] >= r["required_qty"] for r in bom_rows) if bom_rows else True

            notes_key = f"prod_notes_{idx}"
            user_key = f"prod_user_{idx}"
            btn_key = f"btn_post_prod_{idx}"

            prod_notes = st.text_input("ملاحظات الإنتاج", key=notes_key)
            prod_user = st.text_input("المستخدم", value="System", key=user_key)

            if not all_ok:
                st.warning("تحذير: بعض المكونات غير كافية في المخزون")

            if st.button("تسجيل الإنتاج", key=btn_key):
                success, message = post_production(order_key, user=prod_user, notes=prod_notes)
                if success:
                    st.success(message)
                    st.rerun()
                else:
                    st.error(message)


def _show_production_log():
    st.subheader("سجل الإنتاج")

    prod_log = get_production_log(limit=200)
    if not prod_log:
        st.info("لا توجد سجلات إنتاج")
        return

    st.write(f"عدد سجلات الإنتاج: **{len(prod_log)}**")
    df = pd.DataFrame(prod_log)
    col_rename = {
        "prod_id": "رقم الإنتاج",
        "order_id": "رقم الأمر",
        "order_key": "مفتاح الطلب",
        "finished_sku": "المنتج النهائي",
        "qty_produced": "الكمية المنتجة",
        "date": "التاريخ",
        "user": "المستخدم",
        "notes": "ملاحظات",
    }
    show_cols = [c for c in col_rename.keys() if c in df.columns]
    df_display = df[show_cols].rename(columns=col_rename)
    st.dataframe(df_display, use_container_width=True)

    # Details expander
    if prod_log:
        st.markdown("---")
        prod_ids = [r["prod_id"] for r in prod_log]
        selected_prod = st.selectbox("تفاصيل سجل إنتاج", prod_ids, key="prod_detail_select")
        if selected_prod:
            conn = database.get_connection()
            cur = conn.cursor()
            cur.execute(
                """SELECT pc.component_sku, s.name, pc.used_qty
                   FROM production_components pc
                   LEFT JOIN sku_master s ON s.sku = pc.component_sku
                   WHERE pc.prod_id=?""",
                (selected_prod,),
            )
            comp_rows = [dict(r) for r in cur.fetchall()]
            conn.close()

            if comp_rows:
                st.write(f"**مكونات الإنتاج - {selected_prod}:**")
                df_comp = pd.DataFrame(comp_rows)
                df_comp = df_comp.rename(columns={
                    "component_sku": "كود المكون",
                    "name": "الاسم",
                    "used_qty": "الكمية المستخدمة",
                })
                st.dataframe(df_comp, use_container_width=True)
            else:
                st.info("لا توجد تفاصيل مكونات لهذا السجل")


def _show_scrap_waste():
    st.subheader("سجل الهوالك والتالف")

    tabs_inner = st.tabs(["السجل", "تسجيل هالك جديد"])

    with tabs_inner[0]:
        scrap_log = get_scrap_log(limit=200)
        if scrap_log:
            df = pd.DataFrame(scrap_log)
            col_rename = {
                "date": "التاريخ",
                "sku": "الكود",
                "name": "الاسم",
                "qty": "الكمية",
                "reason": "السبب",
                "order_id": "رقم الأمر",
                "approved_by": "اعتمد بواسطة",
                "posted_txn_id": "رقم المعاملة",
                "posted_at": "وقت التسجيل",
            }
            show_cols = [c for c in col_rename.keys() if c in df.columns]
            df_display = df[show_cols].rename(columns=col_rename)
            st.dataframe(df_display, use_container_width=True)
        else:
            st.info("لا توجد سجلات هوالك")

    with tabs_inner[1]:
        st.subheader("تسجيل هالك جديد")

        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT sku, name FROM sku_master WHERE active='Yes' ORDER BY sku")
        sku_rows = cur.fetchall()
        conn.close()
        sku_options = [f"{r['sku']} - {r['name']}" for r in sku_rows]

        with st.form("scrap_form"):
            col1, col2 = st.columns(2)
            with col1:
                selected_sku = st.selectbox("الصنف *", sku_options if sku_options else ["لا توجد أصناف"])
                qty = st.number_input("الكمية *", min_value=0.01, value=1.0, step=0.5)
                order_id = st.text_input("رقم الأمر (اختياري)")
            with col2:
                reason = st.text_input("سبب الهالك *")
                approved_by = st.text_input("اعتمد بواسطة *")

            submitted = st.form_submit_button("تسجيل الهالك")
            if submitted:
                if not selected_sku or selected_sku == "لا توجد أصناف":
                    st.error("يرجى اختيار صنف")
                elif qty <= 0:
                    st.error("الكمية يجب أن تكون أكبر من صفر")
                elif not reason.strip():
                    st.error("يرجى إدخال سبب الهالك")
                elif not approved_by.strip():
                    st.error("يرجى إدخال اسم المعتمد")
                else:
                    sku = selected_sku.split(" - ")[0]
                    success, message = post_scrap(
                        sku=sku,
                        qty=qty,
                        reason=reason.strip(),
                        approved_by=approved_by.strip(),
                        order_id=order_id.strip() if order_id.strip() else None,
                    )
                    if success:
                        st.success(message)
                        st.rerun()
                    else:
                        st.error(message)
