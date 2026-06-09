import streamlit as st
import pandas as pd
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import database


def show_master_data():
    st.title("البيانات الأساسية")

    tabs = st.tabs(["الأصناف (SKUs)", "قوائم المواد (BOM)", "الإعدادات (Config)"])

    with tabs[0]:
        _show_sku_master()

    with tabs[1]:
        _show_bom()

    with tabs[2]:
        _show_config()


def _show_sku_master():
    st.subheader("قائمة الأصناف")

    col1, col2 = st.columns(2)
    with col1:
        type_filter = st.selectbox("نوع الصنف", ["الكل", "COMP", "FG"], key="master_type_filter")
    with col2:
        active_filter = st.selectbox("الحالة", ["الكل", "Yes", "No"], key="master_active_filter")

    conn = database.get_connection()
    cur = conn.cursor()
    query = "SELECT * FROM sku_master WHERE 1=1"
    params = []
    if type_filter != "الكل":
        query += " AND type=?"
        params.append(type_filter)
    if active_filter != "الكل":
        query += " AND active=?"
        params.append(active_filter)
    query += " ORDER BY type, sku"
    cur.execute(query, params)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    if rows:
        st.write(f"عدد الأصناف: **{len(rows)}**")
        df = pd.DataFrame(rows)
        col_rename = {
            "sku": "الكود",
            "type": "النوع",
            "name": "الاسم",
            "unit": "الوحدة",
            "min_stock": "الحد الأدنى",
            "extra_qty": "كمية إضافية",
            "lead_time_days": "أيام التوريد",
            "active": "فعال",
        }
        show_cols = [c for c in col_rename.keys() if c in df.columns]
        df_display = df[show_cols].rename(columns=col_rename)
        st.dataframe(df_display, use_container_width=True)
    else:
        st.info("لا توجد أصناف")

    st.markdown("---")
    st.subheader("إضافة صنف جديد")

    with st.form("add_sku_form"):
        col1, col2, col3 = st.columns(3)
        with col1:
            new_sku = st.text_input("كود الصنف *", placeholder="PM-C050")
            new_type = st.selectbox("النوع *", ["COMP", "FG"])
            new_name = st.text_input("الاسم *")
        with col2:
            new_unit = st.text_input("الوحدة", value="EA")
            new_min_stock = st.number_input("الحد الأدنى", min_value=0.0, value=0.0, step=1.0)
            new_extra_qty = st.number_input("كمية إضافية", min_value=0.0, value=0.0, step=1.0)
        with col3:
            new_lead_time = st.number_input("أيام التوريد", min_value=0, value=0, step=1)
            new_active = st.selectbox("فعال", ["Yes", "No"])

        submitted = st.form_submit_button("إضافة الصنف")
        if submitted:
            if not new_sku.strip() or not new_name.strip():
                st.error("يرجى تعبئة كود الصنف والاسم")
            else:
                conn = database.get_connection()
                cur = conn.cursor()
                try:
                    cur.execute(
                        """INSERT INTO sku_master (sku, type, name, unit, min_stock, extra_qty, lead_time_days, active)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (new_sku.strip(), new_type, new_name.strip(), new_unit.strip(),
                         new_min_stock, new_extra_qty, int(new_lead_time), new_active),
                    )
                    conn.commit()
                    st.success(f"تم إضافة الصنف: {new_sku.strip()}")
                    st.rerun()
                except Exception as e:
                    st.error(f"فشل الإضافة: {e}")
                finally:
                    conn.close()

    # Edit existing SKU
    st.markdown("---")
    st.subheader("تعديل صنف موجود")
    if rows:
        sku_options = [r["sku"] for r in rows]
        edit_sku = st.selectbox("اختر الصنف للتعديل", sku_options, key="edit_sku_select")
        if edit_sku:
            conn = database.get_connection()
            cur = conn.cursor()
            cur.execute("SELECT * FROM sku_master WHERE sku=?", (edit_sku,))
            sku_row = dict(cur.fetchone() or {})
            conn.close()

            if sku_row:
                with st.form("edit_sku_form"):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        edit_name = st.text_input("الاسم", value=sku_row.get("name", ""))
                        edit_unit = st.text_input("الوحدة", value=sku_row.get("unit", "EA"))
                    with col2:
                        edit_min_stock = st.number_input("الحد الأدنى", min_value=0.0,
                                                          value=float(sku_row.get("min_stock") or 0), step=1.0)
                        edit_extra_qty = st.number_input("كمية إضافية", min_value=0.0,
                                                          value=float(sku_row.get("extra_qty") or 0), step=1.0)
                    with col3:
                        edit_lead_time = st.number_input("أيام التوريد", min_value=0,
                                                          value=int(sku_row.get("lead_time_days") or 0), step=1)
                        current_active = sku_row.get("active", "Yes")
                        active_idx = 0 if current_active == "Yes" else 1
                        edit_active = st.selectbox("فعال", ["Yes", "No"], index=active_idx)

                    save_edit = st.form_submit_button("حفظ التعديلات")
                    if save_edit:
                        conn = database.get_connection()
                        cur = conn.cursor()
                        cur.execute(
                            """UPDATE sku_master SET name=?, unit=?, min_stock=?, extra_qty=?, lead_time_days=?, active=?
                               WHERE sku=?""",
                            (edit_name, edit_unit, edit_min_stock, edit_extra_qty, edit_lead_time, edit_active, edit_sku),
                        )
                        conn.commit()
                        conn.close()
                        st.success(f"تم تحديث الصنف: {edit_sku}")
                        st.rerun()


def _show_bom():
    st.subheader("قوائم المواد (Bill of Materials)")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT sku, name FROM sku_master WHERE type='FG' AND active='Yes' ORDER BY sku")
    fg_rows = cur.fetchall()
    conn.close()

    if not fg_rows:
        st.info("لا توجد منتجات نهائية")
        return

    fg_options = [f"{r['sku']} - {r['name']}" for r in fg_rows]
    selected_fg = st.selectbox("اختر المنتج النهائي", fg_options, key="bom_fg_select")

    if selected_fg:
        fg_sku = selected_fg.split(" - ")[0]

        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute(
            """SELECT b.id, b.component_sku, s.name, b.qty_per_unit, b.uom_code, b.uom_factor, b.min_qty
               FROM bom b
               LEFT JOIN sku_master s ON s.sku = b.component_sku
               WHERE b.product_sku=?
               ORDER BY b.component_sku""",
            (fg_sku,),
        )
        bom_rows = [dict(r) for r in cur.fetchall()]
        conn.close()

        if bom_rows:
            st.write(f"قائمة مواد **{selected_fg}** ({len(bom_rows)} مكون):")
            df_bom = pd.DataFrame(bom_rows)
            col_rename = {
                "component_sku": "كود المكون",
                "name": "الاسم",
                "qty_per_unit": "الكمية/وحدة",
                "uom_code": "وحدة القياس",
                "uom_factor": "معامل التحويل",
                "min_qty": "الحد الأدنى",
            }
            show_cols = [c for c in ["component_sku", "name", "qty_per_unit", "uom_code", "uom_factor", "min_qty"]
                         if c in df_bom.columns]
            df_display = df_bom[show_cols].rename(columns=col_rename)
            st.dataframe(df_display, use_container_width=True)
        else:
            st.info(f"لا توجد قائمة مواد للمنتج {fg_sku}")

        st.markdown("---")
        st.subheader(f"إضافة مكون لـ {fg_sku}")

        conn = database.get_connection()
        cur = conn.cursor()
        cur.execute("SELECT sku, name FROM sku_master WHERE type='COMP' AND active='Yes' ORDER BY sku")
        comp_rows = cur.fetchall()
        conn.close()
        comp_options = [f"{r['sku']} - {r['name']}" for r in comp_rows]

        with st.form("add_bom_form"):
            col1, col2, col3 = st.columns(3)
            with col1:
                selected_comp = st.selectbox("المكون *", comp_options if comp_options else ["لا توجد مكونات"])
                qty_per_unit = st.number_input("الكمية/وحدة *", min_value=0.001, value=1.0, step=0.5)
            with col2:
                uom_code = st.text_input("وحدة القياس", value="EA")
                uom_factor = st.number_input("معامل التحويل", min_value=0.0001, value=1.0, step=0.1)
            with col3:
                min_qty = st.number_input("الحد الأدنى", min_value=0.0, value=0.0, step=0.5)

            submitted = st.form_submit_button("إضافة المكون")
            if submitted:
                if not selected_comp or selected_comp == "لا توجد مكونات":
                    st.error("يرجى اختيار مكون")
                else:
                    comp_sku = selected_comp.split(" - ")[0]
                    conn = database.get_connection()
                    cur = conn.cursor()
                    try:
                        cur.execute(
                            """INSERT INTO bom (product_sku, component_sku, qty_per_unit, uom_code, uom_factor, min_qty)
                               VALUES(?,?,?,?,?,?)""",
                            (fg_sku, comp_sku, qty_per_unit, uom_code, uom_factor, min_qty),
                        )
                        conn.commit()
                        st.success(f"تم إضافة {comp_sku} لقائمة مواد {fg_sku}")
                        st.rerun()
                    except Exception as e:
                        if "UNIQUE constraint" in str(e):
                            st.error(f"المكون {comp_sku} موجود بالفعل في قائمة المواد")
                        else:
                            st.error(f"فشل الإضافة: {e}")
                    finally:
                        conn.close()

        # Edit/Delete BOM lines
        if bom_rows:
            st.markdown("---")
            st.subheader("تعديل مكون في قائمة المواد")
            bom_options = [f"{r['component_sku']} - {r['name']}" for r in bom_rows]
            selected_bom_line = st.selectbox("اختر المكون للتعديل", bom_options, key="bom_edit_select")

            if selected_bom_line:
                comp_sku_edit = selected_bom_line.split(" - ")[0]
                bom_detail = next((r for r in bom_rows if r["component_sku"] == comp_sku_edit), None)

                if bom_detail:
                    col1, col2 = st.columns(2)
                    with col1:
                        new_qty = st.number_input(
                            "الكمية/وحدة الجديدة",
                            min_value=0.001,
                            value=float(bom_detail.get("qty_per_unit") or 1),
                            step=0.5,
                            key="bom_new_qty",
                        )
                    with col2:
                        new_uom = st.text_input("وحدة القياس الجديدة",
                                                value=bom_detail.get("uom_code", "EA"),
                                                key="bom_new_uom")

                    col_btn1, col_btn2 = st.columns(2)
                    with col_btn1:
                        if st.button("حفظ التعديل", key="btn_save_bom"):
                            conn = database.get_connection()
                            cur = conn.cursor()
                            cur.execute(
                                "UPDATE bom SET qty_per_unit=?, uom_code=? WHERE id=?",
                                (new_qty, new_uom, bom_detail["id"]),
                            )
                            conn.commit()
                            conn.close()
                            st.success("تم تحديث قائمة المواد")
                            st.rerun()
                    with col_btn2:
                        if st.button("حذف المكون", key="btn_del_bom"):
                            conn = database.get_connection()
                            cur = conn.cursor()
                            cur.execute("DELETE FROM bom WHERE id=?", (bom_detail["id"],))
                            conn.commit()
                            conn.close()
                            st.success(f"تم حذف {comp_sku_edit} من قائمة المواد")
                            st.rerun()


def _show_config():
    st.subheader("إعدادات النظام")

    conn = database.get_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM config ORDER BY key")
    config_rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    if not config_rows:
        st.info("لا توجد إعدادات")
        return

    st.write("**جميع الإعدادات:**")
    df_config = pd.DataFrame(config_rows)
    st.dataframe(df_config, use_container_width=True)

    st.markdown("---")
    st.subheader("تعديل إعداد")

    config_keys = [r["key"] for r in config_rows]
    selected_key = st.selectbox("اختر الإعداد", config_keys, key="config_key_select")

    if selected_key:
        current = next((r for r in config_rows if r["key"] == selected_key), None)
        if current:
            st.write(f"**القيمة الحالية:** {current.get('value', '')}")
            st.write(f"**الوصف:** {current.get('notes', '')}")

            new_value = st.text_input("القيمة الجديدة", value=str(current.get("value", "")), key="config_new_value")
            if st.button("حفظ الإعداد", key="btn_save_config"):
                conn = database.get_connection()
                cur = conn.cursor()
                cur.execute("UPDATE config SET value=? WHERE key=?", (new_value, selected_key))
                conn.commit()
                conn.close()
                st.success(f"تم تحديث الإعداد: {selected_key} = {new_value}")
                st.rerun()
