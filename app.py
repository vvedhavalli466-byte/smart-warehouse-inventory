
import streamlit as st
import pandas as pd
import sqlite3
import re

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

from pathlib import Path

DB_PATH = Path(__file__).parent / "Warehouse (3) (1).db"

def clean_name(name):
    @st.cache_data
def load_data():
    con = sqlite3.connect(DB_PATH)

    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master WHERE type='table'",
        con
    )

    if tables.empty:
        con.close()
        raise ValueError("No tables found in database.")

    table_name = tables.iloc[0, 0]

    df = pd.read_sql_query(
        f'SELECT * FROM "{table_name}"',
        con
    )

    con.close()
    return df
    con.close()
    return data

df = load_data()
columns = {clean_name(c): c for c in df.columns}

def get_col(name):
    return columns.get(clean_name(name))

def number_col(name):
    col = get_col(name)
    if col:
        return pd.to_numeric(df[col], errors="coerce").fillna(0)
    return pd.Series([0] * len(df))

qty_col = get_col("quantity")
age_col = get_col("ageindays")
warehouse_col = get_col("warehouseid")
product_col = get_col("producttitle")

st.title("📦 Smart Warehouse Inventory Intelligence")
st.caption("Automated Inventory Risk Analysis and Decision Support System")

st.sidebar.title("Navigation")
page = st.sidebar.radio("Select Dashboard", [
    "Inventory Overview",
    "Stock Level Analysis",
    "Stock Aging Analysis",
    "Expiry Risk Analysis",
    "Warehouse Analysis",
    "FEFO Recommendation",
    "Health Score Analysis",
    "Search & Filter",
    "Complete Inventory"
])

qty = number_col("quantity")
age = number_col("ageindays")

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
    low = df[(qty > 0) & (qty <= 5)]
    zero = df[qty == 0]
    normal = df[qty > 5]
    a, b, c = st.columns(3)
    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Stock Above 5", len(normal))
    st.subheader("Stock Category Summary")
    st.bar_chart(pd.DataFrame({
        "Products": [len(zero), len(low), len(normal)]
    }, index=["Zero Stock", "Low Stock", "Stock Above 5"]))
    choice = st.selectbox("Choose stock category",
                          ["Zero Stock", "Low Stock", "Stock Above 5"])
    selected = {"Zero Stock": zero, "Low Stock": low,
                "Stock Above 5": normal}[choice]
    st.dataframe(selected, use_container_width=True)

elif page == "Stock Aging Analysis":
    st.header("Stock Aging Analysis")
    if age_col:
        st.metric("Average Stock Age", f"{age.mean():.1f} days")
        bins = [-1, 30, 60, 90, float("inf")]
        labels = ["0–30 days", "31–60 days", "61–90 days", "Above 90 days"]
        aging = pd.cut(age, bins=bins, labels=labels)
        st.bar_chart(aging.value_counts().reindex(labels, fill_value=0))
        st.dataframe(df.assign(Stock_Age_Days=age), use_container_width=True)
    else:
        st.warning("Stock age column not found.")

elif page == "Expiry Risk Analysis":
    st.header("Expiry Risk Analysis")
    days_col = get_col("Days_to_expiry")
    risk_col = get_col("Expiry_risk_level")
    if days_col:
        days = pd.to_numeric(df[days_col], errors="coerce")
        st.metric("Products with expiry within 30 days",
                  int(((days >= 0) & (days <= 30)).sum()))
        st.metric("Already expired records", int((days < 0).sum()))
        st.dataframe(df.assign(Days_To_Expiry=days), use_container_width=True)
    elif risk_col:
        st.dataframe(df[[risk_col]], use_container_width=True)
    else:
        st.warning("No usable expiry information found in the dataset.")

elif page == "Warehouse Analysis":
    st.header("Warehouse-wise Stock Analysis")
    if warehouse_col:
        summary = df.assign(Quantity=qty).groupby(
            warehouse_col, dropna=False
        )["Quantity"].agg(["count", "sum"]).reset_index()
        summary.columns = ["Warehouse", "Product Records", "Total Quantity"]
        st.dataframe(summary, use_container_width=True)
        st.bar_chart(summary.set_index("Warehouse")["Total Quantity"])
    else:
        st.warning("Warehouse ID column not found.")

elif page == "FEFO Recommendation":
    st.header("FEFO Recommendation")
    rank_col = get_col("FEFO_Rank")
    rec_col = get_col("FEFO_Recommendation")
    expiry_col = get_col("earliest_expiry")
    show_cols = [c for c in [product_col, expiry_col, rank_col, rec_col]
                 if c]
    if show_cols:
        st.dataframe(df[show_cols], use_container_width=True)
    else:
        st.warning("FEFO columns are not available.")

elif page == "Health Score Analysis":
    st.header("Inventory Health Score")
    score_col = get_col("Health_Score")
    priority_col = get_col("Health_priority")
    show_cols = [c for c in [product_col, score_col, priority_col] if c]
    if score_col:
        scores = pd.to_numeric(df[score_col], errors="coerce")
        st.metric("Average Health Score", f"{scores.mean():.2f}")
        st.dataframe(df[show_cols], use_container_width=True)
    else:
        st.warning("Health Score column not found.")

elif page == "Search & Filter":
    st.header("Search Inventory")
    search = st.text_input("Search product, ASIN or SKU")
    filtered = df.copy()
    if search:
        mask = filtered.astype(str).apply(
            lambda col: col.str.contains(search, case=False, na=False)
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
