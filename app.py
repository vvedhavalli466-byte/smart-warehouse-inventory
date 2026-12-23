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
        st.write("Available files:", [p.name for p in BASE_DIR.iterdir()])
        st.stop()

    try:
        with sqlite3.connect(str(DB_PATH)) as con:

            tables = pd.read_sql_query(
                """
                SELECT name FROM sqlite_master
                WHERE type='table'
                AND name NOT LIKE 'sqlite_%'
                """,
                con
            )

            if tables.empty:
                st.error("No tables found in database!")
                st.stop()

            table_details = []

            for table in tables["name"]:
                count = pd.read_sql_query(
                    f'SELECT COUNT(*) AS total FROM "{table}"',
                    con
                ).iloc[0]["total"]

                table_details.append((table, count))

            table_name, count = max(
                table_details,
                key=lambda x: x[1]
            )

            data = pd.read_sql_query(
                f'SELECT * FROM "{table_name}"',
                con
            )

        if data.empty:
            st.error("Database table is empty!")
            st.stop()

        st.sidebar.success(
            f"Records loaded: {len(data):,}"
        )

        st.sidebar.info(
            f"Selected table: {table_name}"
        )

        return data

    except Exception as e:
        st.error(f"Database loading error: {e}")
        st.stop()


df = load_data()

columns = {
    clean_name(c): c for c in df.columns
}


def get_col(name):
    return columns.get(clean_name(name))


def number_col(name):
    col = get_col(name)

    if col:
        return pd.to_numeric(
            df[col], errors="coerce"
        ).fillna(0)

    return pd.Series(0, index=df.index)


qty = number_col("Quantity")
age = number_col("Ageindays")

age_col = get_col("Ageindays")
expiry_col = get_col("Exp date")
warehouse_col = get_col("Warehouse")


st.title("📦 Smart Warehouse Inventory Intelligence")
st.caption(
    "Warehouse Inventory Analytics and Risk Analysis System"
)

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

    st.dataframe(
        df.head(100),
        use_container_width=True
    )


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
        index=[
            "Zero Stock",
            "Low Stock",
            "Stock Above 5"
        ]
    )

    st.bar_chart(summary)

    choice = st.selectbox(
        "Choose Stock Category",
        [
            "Zero Stock",
            "Low Stock",
            "Stock Above 5"
        ]
    )

    selected = {
        "Zero Stock": zero,
        "Low Stock": low,
        "Stock Above 5": normal
    }[choice]

    st.dataframe(
        selected,
        use_container_width=True
    )


elif page == "Stock Aging Analysis":

    st.header("Stock Aging Analysis")

    if age_col:

        st.metric(
            "Average Stock Age",
            f"{age.mean():.1f} days"
        )

        bins = [-1, 30, 60, 90, float("inf")]

        labels = [
            "0-30 days",
            "31-60 days",
            "61-90 days",
            "Above 90 days"
        ]

        aging = pd.cut(
            age,
            bins=bins,
            labels=labels
        )

        st.bar_chart(
            aging.value_counts().reindex(
                labels,
                fill_value=0
            )
        )

        st.dataframe(
            df.assign(Stock_Age_Days=age),
            use_container_width=True
        )

    else:
        st.warning("Stock age column not found.")


elif page == "Expiry Risk Analysis":

    st.header("Expiry Risk Analysis")

    if expiry_col:

        expiry = pd.to_datetime(
            df[expiry_col],
            errors="coerce"
        )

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

        c.metric(
            "Invalid Dates",
            int(days.isna().sum())
        )

        result = df.copy()
        result["Days_To_Expiry"] = days

        st.dataframe(
            result,
            use_container_width=True
        )

    else:
        st.warning("Expiry date column not found.")


elif page == "Warehouse Analysis":

    st.header("Warehouse-wise Stock Analysis")

    if warehouse_col:

        summary = df.assign(
            Quantity=qty
        ).groupby(
            warehouse_col,
            dropna=False
        )["Quantity"].agg(
            ["count", "sum"]
        ).reset_index()

        summary.columns = [
            "Warehouse",
            "Product Records",
            "Total Quantity"
        ]

        st.dataframe(
            summary,
            use_container_width=True
        )

        st.bar_chart(
            summary.set_index(
                "Warehouse"
            )["Total Quantity"]
        )

    else:
        st.warning("Warehouse column not found.")


elif page == "FEFO Recommendation":

    st.header("FEFO Recommendation")

    if expiry_col:

        result = df.copy()

        result["Expiry_Date"] = pd.to_datetime(
            result[expiry_col],
            errors="coerce"
        )

        result = result.sort_values(
            "Expiry_Date",
            na_position="last"
        )

        st.info(
            "Products sorted by earliest expiry date."
        )

        st.dataframe(
            result,
            use_container_width=True
        )

    else:
        st.warning(
            "Expiry date information not found."
        )


elif page == "Health Score Analysis":

    st.header("Inventory Health Score")

    result = df.copy()

    result["Health_Score"] = (
        (qty > 0).astype(int) * 50
        + (age <= 90).astype(int) * 50
    )

    result["Health_Priority"] = (
        result["Health_Score"].apply(
            lambda x:
            "Healthy" if x == 100
            else "Needs Review"
        )
    )

    st.metric(
        "Average Inventory Health Score",
        f"{result['Health_Score'].mean():.2f}"
    )

    st.dataframe(
        result,
        use_container_width=True
    )


elif page == "Search & Filter":

    st.header("Search Inventory")

    search = st.text_input(
        "Search Product, ASIN or SKU"
    )

    filtered = df.copy()

    if search:

        mask = filtered.astype(str).apply(
            lambda col: col.str.contains(
                search,
                case=False,
                na=False
            )
        ).any(axis=1)

        filtered = filtered[mask]

    st.write(
        "Matching Records:",
        len(filtered)
    )

    st.dataframe(
        filtered,
        use_container_width=True
    )


elif page == "Complete Inventory":

    st.header("Complete Inventory Data")

    st.write(
        "Total Records:",
        len(df)
    )

    st.dataframe(
        df,
        use_container_width=True
    )

    st.download_button(
        label="Download Inventory CSV",
        data=df.to_csv(
            index=False
        ).encode("utf-8"),
        file_name="warehouse_inventory.csv",
        mime="text/csv"
    )
