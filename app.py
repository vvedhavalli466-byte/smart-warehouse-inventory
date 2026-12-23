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

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


@st.cache_data
def load_data():

    if not DB_PATH.exists():
        st.error("Database file not found!")
        st.write([p.name for p in BASE_DIR.iterdir()])
        st.stop()

    with sqlite3.connect(str(DB_PATH)) as con:

        tables = pd.read_sql_query(
            """SELECT name FROM sqlite_master
            WHERE type='table'
            AND name NOT LIKE 'sqlite_%'""",
            con
        )

        if tables.empty:
            st.error("No database tables found!")
            st.stop()

        details = []

        for table in tables["name"]:
            count = pd.read_sql_query(
                f'SELECT COUNT(*) AS total FROM "{table}"',
                con
            ).iloc[0]["total"]

            details.append((table, count))

        table_name, _ = max(details, key=lambda x: x[1])

        data = pd.read_sql_query(
            f'SELECT * FROM "{table_name}"',
            con
        )

    if data.empty:
        st.error("Database is empty!")
        st.stop()

    st.sidebar.success(f"Records loaded: {len(data):,}")
    st.sidebar.info(f"Selected table: {table_name}")

    return data


df = load_data()


# Flexible column detection
def find_column(possible_names):

    cleaned = {
        clean_name(c): c for c in df.columns
    }

    for name in possible_names:
        key = clean_name(name)

        if key in cleaned:
            return cleaned[key]

    for name in possible_names:
        key = clean_name(name)

        for actual, original in cleaned.items():
            if key and (key in actual or actual in key):
                return original

    return None


qty_col = find_column([
    "Quantity", "Qty", "Stock Quantity"
])

age_col = find_column([
    "Ageindays", "Age In Days", "Stock Age",
    "Inventory Age", "Age"
])

expiry_col = find_column([
    "Exp date", "Expiry Date", "Expiration Date",
    "Expiry", "ExpDate"
])

warehouse_col = find_column([
    "Warehouse", "Warehouse Name",
    "Warehouse ID", "WarehouseID"
])


def numeric_data(column):
    if column:
        return pd.to_numeric(
            df[column], errors="coerce"
        ).fillna(0)

    return pd.Series(0, index=df.index)


qty = numeric_data(qty_col)
age = numeric_data(age_col)


def expiry_data():

    if not expiry_col:
        return None

    values = df[expiry_col].astype(str).str.strip()

    return pd.to_datetime(
        values,
        errors="coerce",
        dayfirst=True
    )


st.title("📦 Smart Warehouse Inventory Intelligence")
st.caption("Warehouse Inventory Analytics and Risk Analysis System")

st.sidebar.title("Navigation")

page = st.sidebar.radio(
    "Select Dashboard",
    [
        "Inventory Overview",
        "Stock Level Analysis",
        "Stock Aging Analysis",
        "Expiry Risk Analysis",
        "Warehouse Analysis",
        "FEFO Recommendation",
        "Health Score Analysis",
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
        labels = ["0-30 days", "31-60 days",
                  "61-90 days", "Above 90 days"]

        aging = pd.cut(age, bins=bins, labels=labels)

        st.bar_chart(
            aging.value_counts().reindex(labels, fill_value=0)
        )

        st.dataframe(
            df.assign(Stock_Age_Days=age),
            use_container_width=True
        )

    else:
        st.warning("Stock age column not found.")


elif page == "Expiry Risk Analysis":

    st.header("Expiry Risk Analysis")

    expiry = expiry_data()

    if expiry is not None:

        today = pd.Timestamp.today().normalize()
        days = (expiry - today).dt.days

        a, b, c = st.columns(3)

        a.metric(
            "Expiring Within 30 Days",
            int(((days >= 0) & (days <= 30)).sum())
        )

        b.metric(
            "Already Expired",
            int((days < 0).sum())
        )

        c.metric("Invalid Dates", int(days.isna().sum()))

        result = df.copy()
        result["Days_To_Expiry"] = days

        st.dataframe(result, use_container_width=True)

    else:
        st.warning("Expiry date column not found.")
        st.write("Available columns:", df.columns.tolist())


elif page == "Warehouse Analysis":

    st.header("Warehouse-wise Stock Analysis")

    if warehouse_col:

        result = df.copy()
        result["_Quantity"] = qty

        summary = result.groupby(
            warehouse_col,
            dropna=False
        )["_Quantity"].agg(
            Product_Records="count",
            Total_Quantity="sum"
        ).reset_index()

        st.dataframe(summary, use_container_width=True)

        st.bar_chart(
            summary.set_index(warehouse_col)["Total_Quantity"]
        )

    else:
        st.warning("Warehouse column not found.")
        st.write("Available columns:", df.columns.tolist())


elif page == "FEFO Recommendation":

    st.header("FEFO Recommendation")

    expiry = expiry_data()

    if expiry is not None:

        result = df.copy()
        result["Expiry_Date"] = expiry

        result = result.sort_values(
            "Expiry_Date",
            na_position="last"
        )

        st.info(
            "Products are sorted by earliest available expiry date."
        )

        st.dataframe(result, use_container_width=True)

    else:
        st.warning("Expiry date information not found.")
        st.write("Available columns:", df.columns.tolist())


elif page == "Health Score Analysis":

    st.header("Inventory Health Score")

    result = df.copy()

    result["Health_Score"] = (
        (qty > 0).astype(int) * 50
        + (age <= 90).astype(int) * 50
    )

    result["Health_Priority"] = result["Health_Score"].apply(
        lambda x: "Healthy" if x == 100 else "Needs Review"
    )

    st.metric(
        "Average Inventory Health Score",
        f"{result['Health_Score'].mean():.2f}"
    )

    st.caption(
        "Illustrative score based on stock availability and age; "
        "not a validated operational score."
    )

    st.dataframe(result, use_container_width=True)


elif page == "Search & Filter":

    st.header("Search Inventory")

    search = st.text_input("Search Product, ASIN or SKU")

    filtered = df.copy()

    if search:
        mask = filtered.astype(str).apply(
            lambda col: col.str.contains(
                search, case=False, na=False
            )
        ).any(axis=1)

        filtered = filtered[mask]

    st.write("Matching Records:", len(filtered))
    st.dataframe(filtered, use_container_width=True)


elif page == "Complete Inventory":

    st.header("Complete Inventory Data")

    st.write("Total Records:", len(df))

    st.dataframe(df, use_container_width=True)

    st.download_button(
        label="Download Inventory CSV",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name="warehouse_inventory.csv",
        mime="text/csv"
    )
