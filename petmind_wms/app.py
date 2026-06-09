import streamlit as st
import sys
import os

# Ensure the package root is on the path
sys.path.insert(0, os.path.dirname(__file__))

import database

st.set_page_config(page_title="Petmind WMS", layout="wide", page_icon="🐾")

# Arabic RTL CSS
st.markdown(
    """
    <style>
    body {
        direction: rtl;
        font-family: 'Arial', 'Segoe UI', sans-serif;
    }
    .stDataFrame {
        direction: rtl;
    }
    .stSelectbox > label, .stTextInput > label, .stNumberInput > label,
    .stTextArea > label, .stCheckbox > label {
        direction: rtl;
        text-align: right;
    }
    .stMetric {
        text-align: center;
    }
    .stSidebar .stRadio > label {
        direction: rtl;
    }
    div[data-testid="stSidebarNav"] {
        direction: rtl;
    }
    h1, h2, h3, h4, h5 {
        direction: rtl;
        text-align: right;
    }
    .stAlert {
        direction: rtl;
        text-align: right;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Initialize database on startup
@st.cache_resource
def initialize_db():
    database.init_db()
    return True

initialize_db()

# Sidebar navigation
st.sidebar.image("https://via.placeholder.com/200x80?text=Petmind+WMS", width=200)
st.sidebar.title("نظام إدارة المخزن")
st.sidebar.markdown("---")

pages = {
    "لوحة التحكم": "dashboard",
    "الطلبات": "orders",
    "المخزون": "inventory",
    "الإنتاج": "production",
    "المشتريات": "purchasing",
    "البيانات الأساسية": "master_data",
}

if "current_page" not in st.session_state:
    st.session_state.current_page = "لوحة التحكم"

for page_label in pages.keys():
    if st.sidebar.button(page_label, key=f"nav_{page_label}", use_container_width=True):
        st.session_state.current_page = page_label

st.sidebar.markdown("---")
st.sidebar.caption("Petmind WMS v1.0")
st.sidebar.caption("نظام إدارة المخزن - بيتمايند")

# Route to selected page
current = st.session_state.current_page

if current == "لوحة التحكم":
    from ui.dashboard import show_dashboard
    show_dashboard()

elif current == "الطلبات":
    from ui.orders_ui import show_orders
    show_orders()

elif current == "المخزون":
    from ui.inventory_ui import show_inventory
    show_inventory()

elif current == "الإنتاج":
    from ui.production_ui import show_production
    show_production()

elif current == "المشتريات":
    from ui.purchasing_ui import show_purchasing
    show_purchasing()

elif current == "البيانات الأساسية":
    from ui.master_data_ui import show_master_data
    show_master_data()

else:
    st.error(f"صفحة غير معروفة: {current}")
