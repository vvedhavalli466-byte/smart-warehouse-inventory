import streamlit as st
import pandas as pd
import sqlite3
import re
from pathlib import Path

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

DB_PATH = Path(__file__).parent / "Warehouse (3) (1).db"


@st.cache_data
def load_data():
    if not DB_PATH.exists():
        st.error("Database file not found.")
        st.stop()

    con = sqlite3.connect(str(DB_PATH))

    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master WHERE type='table'",
        con
    )

    if tables.empty:
        con.close()
        st.error("No table found in database.")
        st.stop()

    table_name = tables.iloc[0]["name"]

    data = pd.read_sql_query(
        f'SELECT * FROM "{table_name}"',
        con
    )

    con.close()
    return data


df = load_data()


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


columns = {clean_name(c): c for c in df.columns}


def get_col(name):
    return columns.get(clean_name(name))


def number_col(name):
    col = get_col(name)
    if col:
        return pd.to_numeric(df[col], errors="coerce").fillna(0)
    return pd.Series(0, index=df.index)


qty = number_col("Quantity")
age = number_col("Ageindays")

product_col = get_col("ProductTitle")
warehouse_col = get_col("Warehouse")
age_col = get_col("Ageindays")

st.title("📦 Smart Warehouse Inventory Intelligence")
st.caption("Automated Inventory Risk Analysis and Decision Support System")

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Select Dashboard",
    [
        "Inventory Overview",
        "Stock Level Analysis",
        "Stock Aging Analysis",
        "Warehouse Analysis",
        "Search & Filter",
        "Complete Inventory"
    ]
)

if page == "Inventory Overview":
    st.header("Inventory Overview")

    a, b, c, d = st.columns(4)

    a.metric("Total Records", f"{len(df):,}")
    b.metric("Total Quantity", f"{int(qty.sum()):,}")
    c.metric("Zero Stock", f"{int((qty == 0).sum()):,}")
    d.metric("Average Quantity", f"{qty.mean():.2f}")

    st.subheader("Inventory Dataset Preview")
    st.dataframe(df.head(100), use_container_width=True)

elif page == "Stock Level Analysis":
    st.header("Stock Level Analysis")

    zero = df[qty == 0]
    low = df[(qty > 0) & (qty <= 5)]
    normal = df[qty > 5]

    a, b, c = st.columns(3)

    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Stock Above 5", len(normal))

    summary = pd.DataFrame(
        {"Products": [len(zero), len(low), len(normal)]},
        index=["Zero Stock", "Low Stock", "Stock Above 5"]
    )

    st.bar_chart(summary)

    choice = st.selectbox(
        "Choose Stock Category",
        ["Zero Stock", "Low Stock", "Stock Above 5"]
    )

    selected = {
        "Zero Stock": zero,
        "Low Stock": low,
        "Stock Above 5": normal
    }[choice]

    st.dataframe(selected, use_container_width=True)

elif page == "Stock Aging Analysis":
    st.header("Stock Aging Analysis")

    if age_col:
        st.metric("Average Stock Age", f"{age.mean():.1f} days")

        bins = [-1, 30, 60, 90, float("inf")]
        labels = ["0–30 days", "31–60 days", "61–90 days", "Above 90 days"]

        aging = pd.cut(age, bins=bins, labels=labels)

        st.bar_chart(
            aging.value_counts().reindex(labels, fill_value=0)
        )

        st.dataframe(df, use_container_width=True)
    else:
        st.warning("Stock age column not found.")

elif page == "Warehouse Analysis":
    st.header("Warehouse-wise Stock Analysis")

    if warehouse_col:
        summary = df.assign(
            Quantity=qty
        ).groupby(
            warehouse_col, dropna=False
        )["Quantity"].agg(
            ["count", "sum"]
        ).reset_index()

        summary.columns = [
            "Warehouse", "Product Records", "Total Quantity"
        ]

        st.dataframe(summary, use_container_width=True)
        st.bar_chart(summary.set_index("Warehouse")["Total Quantity"])
    else:
        st.warning("Warehouse column not found.")

elif page == "Search & Filter":
    st.header("Search Inventory")

    search = st.text_input("Search product, ASIN or SKU")

    filtered = df.copy()

    if search:
        mask = filtered.astype(str).apply(
            lambda col: col.str.contains(
                search, case=False, na=False
            )
        ).any(axis=1)

        filtered = filtered[mask]

    st.write("Matching records:", len(filtered))
    st.dataframe(filtered, use_container_width=True)

elif page == "Complete Inventory":
    st.header("Complete Inventory Data")

    st.write("Total records:", len(df))
    st.dataframe(df, use_container_width=True)

    st.download_button(
        "Download Inventory CSV",
        df.to_csv(index=False).encode("utf-8"),
        "warehouse_inventory.csv",
        "text/csv"
    )


