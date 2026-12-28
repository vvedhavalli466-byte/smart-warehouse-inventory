import streamlit as st
import pandas as pd
import sqlite3
import re
from pathlib import Path
from datetime import datetime

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


# ---------------- DATABASE ----------------

def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def get_tables(con):
    return pd.read_sql_query(
        """SELECT name FROM sqlite_master
        WHERE type='table' AND name NOT LIKE 'sqlite_%'""",
        con
    )["name"].tolist()


def get_inventory_table(con):
    tables = get_tables(con)

    if not tables:
        return None

    details = []

    for table in tables:
        count = con.execute(
            f"SELECT COUNT(*) FROM {quote(table)}"
        ).fetchone()[0]

        details.append((table, count))

    return max(details, key=lambda x: x[1])[0]


@st.cache_data
def load_data():

    if not DB_PATH.exists():
        st.error("Database file not found!")
        st.write([p.name for p in BASE_DIR.iterdir()])
        st.stop()

    with sqlite3.connect(str(DB_PATH)) as con:

        table_name = get_inventory_table(con)

        if not table_name:
            st.error("No database table found!")
            st.stop()

        data = pd.read_sql_query(
            f"SELECT rowid AS _rowid, * FROM {quote(table_name)}",
            con
        )

    if data.empty:
        st.error("Inventory database is empty!")
        st.stop()

    st.sidebar.success(f"Records loaded: {len(data):,}")
    st.sidebar.info(f"Selected table: {table_name}")

    return data, table_name


df, inventory_table = load_data()


# ---------------- COLUMN DETECTION ----------------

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
            if key and key in actual:
                return original

    return None


qty_col = find_column([
    "Quantity", "Qty", "Stock Quantity"
])

age_col = find_column([
    "AgeInDays", "Age In Days", "Stock Age", "Age"
])

warehouse_col = find_column([
    "WarehouseId", "Warehouse ID", "Warehouse"
])

name_col = find_column([
    "ProductTitle", "Product Name", "Product"
])

asin_col = find_column([
    "ASIN", "Product ID"
])

location_col = find_column([
    "LocationId", "Location ID", "Location"
])

expiry_col = find_column([
    "Earliest_Expiry",
    "Expiry Date",
    "Expiration Date",
    "Exp Date"
])

expiry_map_col = find_column([
    "ExpirationDateQuantityMap"
])


def numeric_data(column):

    if column:
        return pd.to_numeric(
            df[column], errors="coerce"
        ).fillna(0)

    return pd.Series(0, index=df.index)


qty = numeric_data(qty_col)
age = numeric_data(age_col)


# ---------------- EXPIRY DATE ----------------

def expiry_data():

    if expiry_col:
        dates = pd.to_datetime(
            df[expiry_col],
            errors="coerce"
        )

        if dates.notna().any():
            return dates

    if expiry_map_col:

        def extract_date(value):

            match = re.search(
                r"\d{4}-\d{2}-\d{2}",
                str(value)
            )

            if match:
                return match.group(0)

            return None

        values = df[expiry_map_col].apply(extract_date)

        return pd.to_datetime(
            values,
            errors="coerce"
        )

    return None


expiry = expiry_data()


# ---------------- TRANSACTION DATABASE ----------------

def ensure_transactions(con):

    con.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            tx_id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            tx_type TEXT,
            warehouse_id TEXT,
            location_id TEXT,
            asin TEXT,
            quantity INTEGER
        )
    """)

    con.commit()


def get_transaction_history():

    with sqlite3.connect(str(DB_PATH)) as con:

        ensure_transactions(con)

        return pd.read_sql_query(
            "SELECT * FROM transactions ORDER BY tx_id DESC",
            con
        )


# ---------------- PRODUCT LABEL ----------------

def product_label(row):

    name = (
        str(row[name_col])
        if name_col else "Unknown Product"
    )

    asin = (
        str(row[asin_col])
        if asin_col else "No ASIN"
    )

    warehouse = (
        str(row[warehouse_col])
        if warehouse_col else "No Warehouse"
    )

    location = (
        str(row[location_col])
        if location_col else "No Location"
    )

    quantity = (
        int(pd.to_numeric(row[qty_col], errors="coerce") or 0)
        if qty_col else 0
    )

    return (
        f"{name} | {asin} | {warehouse} | "
        f"{location} | Stock: {quantity}"
    )


# ---------------- SIDEBAR ----------------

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
        "Complete Inventory",

        "Expiry Alert",
        "Zero Stock Products",
        "Stock In / Stock Out",
        "Transaction History"
    ]
)


# ==================================================
# 1. INVENTORY OVERVIEW
# ==================================================

if page == "Inventory Overview":

    st.header("Inventory Overview")

    a, b, c, d = st.columns(4)

    a.metric("Total Records", f"{len(df):,}")
    b.metric("Total Quantity", f"{int(qty.sum()):,}")
    c.metric("Zero Stock", f"{int((qty == 0).sum()):,}")
    d.metric("Average Quantity", f"{qty.mean():.2f}")

    st.subheader("Inventory Dataset Preview")

    st.dataframe(
        df.drop(columns=["_rowid"], errors="ignore").head(100),
        use_container_width=True
    )


# ==================================================
# 2. STOCK LEVEL ANALYSIS
# ==================================================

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
        {
            "Products": [
                len(zero),
                len(low),
                len(normal)
            ]
        },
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
        selected.drop(columns=["_rowid"], errors="ignore"),
        use_container_width=True
    )


# ==================================================
# 3. STOCK AGING ANALYSIS
# ==================================================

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

        result = df.copy()
        result["Stock_Age_Days"] = age

        st.dataframe(
            result.drop(columns=["_rowid"], errors="ignore"),
            use_container_width=True
        )

    else:
        st.warning("Stock age column not found.")


# ==================================================
# 4. EXPIRY RISK ANALYSIS
# ==================================================

elif page == "Expiry Risk Analysis":

    st.header("Expiry Risk Analysis")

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

        c.metric(
            "Invalid Dates",
            int(days.isna().sum())
        )

        result = df.copy()
        result["Days_To_Expiry"] = days

        st.dataframe(
            result.drop(columns=["_rowid"], errors="ignore"),
            use_container_width=True
        )

    else:
        st.warning("Expiry date column not found.")


# ==================================================
# 5. WAREHOUSE ANALYSIS
# ==================================================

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

        st.dataframe(
            summary,
            use_container_width=True
        )

        st.bar_chart(
            summary.set_index(warehouse_col)["Total_Quantity"]
        )

    else:
        st.warning("Warehouse column not found.")


# ==================================================
# 6. FEFO RECOMMENDATION
# ==================================================

elif page == "FEFO Recommendation":

    st.header("FEFO Recommendation")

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

        st.dataframe(
            result.drop(columns=["_rowid"], errors="ignore"),
            use_container_width=True
        )

    else:
        st.warning("Expiry date information not found.")


# ==================================================
# 7. HEALTH SCORE ANALYSIS
# ==================================================

elif page == "Health Score Analysis":

    st.header("Inventory Health Score")

    result = df.copy()

    result["Health_Score"] = (
        (qty > 0).astype(int) * 50
        + (age <= 90).astype(int) * 50
    )

    result["Health_Priority"] = result[
        "Health_Score"
    ].apply(
        lambda x: (
            "Healthy" if x == 100
            else "Needs Review"
        )
    )

    st.metric(
        "Average Inventory Health Score",
        f"{result['Health_Score'].mean():.2f}"
    )

    st.caption(
        "Illustrative score based on stock availability and age."
    )

    st.dataframe(
        result.drop(columns=["_rowid"], errors="ignore"),
        use_container_width=True
    )


# ==================================================
# 8. SEARCH AND FILTER
# ==================================================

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

    st.write("Matching Records:", len(filtered))

    st.dataframe(
        filtered.drop(columns=["_rowid"], errors="ignore"),
        use_container_width=True
    )


# ==================================================
# 9. COMPLETE INVENTORY
# ==================================================

elif page == "Complete Inventory":

    st.header("Complete Inventory Data")

    st.write("Total Records:", len(df))

    st.dataframe(
        df.drop(columns=["_rowid"], errors="ignore"),
        use_container_width=True
    )

    st.download_button(
        label="Download Inventory CSV",
        data=df.drop(
            columns=["_rowid"],
            errors="ignore"
        ).to_csv(index=False).encode("utf-8"),
        file_name="warehouse_inventory.csv",
        mime="text/csv"
    )


# ==================================================
# 10. EXPIRY ALERT
# ==================================================

elif page == "Expiry Alert":

    st.header("🚨 Product Expiry Alert")

    if expiry is not None:

        result = df.copy()

        result["Expiry_Date"] = expiry

        today = pd.Timestamp.today().normalize()

        result["Days_To_Expiry"] = (
            result["Expiry_Date"] - today
        ).dt.days

        def expiry_status(days):

            if pd.isna(days):
                return "Unknown"

            if days < 0:
                return "Expired"

            elif days <= 30:
                return "Critical"

            elif days <= 60:
                return "Warning"

            else:
                return "Safe"

        result["Expiry_Status"] = (
            result["Days_To_Expiry"].apply(expiry_status)
        )

        a, b, c = st.columns(3)

        a.metric(
            "Expired",
            int((result["Expiry_Status"] == "Expired").sum())
        )

        b.metric(
            "Critical (0-30 Days)",
            int((result["Expiry_Status"] == "Critical").sum())
        )

        c.metric(
            "Warning (31-60 Days)",
            int((result["Expiry_Status"] == "Warning").sum())
        )

        choice = st.selectbox(
            "Select Expiry Category",
            [
                "All",
                "Expired",
                "Critical",
                "Warning",
                "Safe",
                "Unknown"
            ]
        )

        if choice != "All":
            result = result[
                result["Expiry_Status"] == choice
            ]

        def colour_expiry(row):

            status = row["Expiry_Status"]

            if status == "Expired":
                colour = "background-color: #ffcccc"

            elif status == "Critical":
                colour = "background-color: #ffe0b2"

            elif status == "Warning":
                colour = "background-color: #fff2b2"

            elif status == "Safe":
                colour = "background-color: #d9f2d9"

            else:
                colour = ""

            return [colour] * len(row)

        display = result.drop(
            columns=["_rowid"],
            errors="ignore"
        )

        st.dataframe(
            display.style.apply(
                colour_expiry,
                axis=1
            ),
            use_container_width=True
        )

    else:
        st.warning(
            "Expiry date information is not available."
        )


# ==================================================
# 11. ZERO STOCK PRODUCTS
# ==================================================

elif page == "Zero Stock Products":

    st.header("⚠️ Zero Stock Products")

    zero = df[qty <= 0].copy()

    st.metric(
        "Products with Zero or Negative Stock",
        len(zero)
    )

    if name_col:
        st.subheader("Product Names")

        st.dataframe(
            zero[
                [
                    c for c in [
                        name_col,
                        asin_col,
                        warehouse_col,
                        location_col,
                        qty_col
                    ]
                    if c is not None
                ]
            ].drop_duplicates(),
            use_container_width=True
        )

    else:
        st.warning("Product name column not found.")

    st.subheader("Complete Zero Stock List")

    st.dataframe(
        zero.drop(columns=["_rowid"], errors="ignore"),
        use_container_width=True
    )


# ==================================================
# 12. STOCK IN / STOCK OUT
# ==================================================

elif page == "Stock In / Stock Out":

    st.header("📦 Stock In / Stock Out Management")

    if not qty_col or not asin_col:
        st.error(
            "Quantity or ASIN column not found. "
            "Stock movement cannot be performed."
        )

    else:

        product_options = {}

        for _, row in df.iterrows():
            product_options[product_label(row)] = int(
                row["_rowid"]
            )

        labels = list(product_options.keys())

        if not labels:
            st.warning("No products available.")
        else:

            selected_label = st.selectbox(
                "Select Product (Name + ASIN + Warehouse + Location)",
                labels
            )

            selected_rowid = product_options[selected_label]

            selected_product = df[
                df["_rowid"] == selected_rowid
            ].iloc[0]

            available_qty = int(
                pd.to_numeric(
                    selected_product[qty_col],
                    errors="coerce"
                ) or 0
            )

            st.metric(
                "Available Stock",
                available_qty
            )

            movement = st.radio(
                "Select Transaction Type",
                ["Stock In", "Stock Out"],
                horizontal=True
            )

            quantity_to_move = st.number_input(
                "Enter Quantity",
                min_value=1,
                step=1
            )

            if st.button(
                "Submit Stock Transaction",
                type="primary"
            ):

                if movement == "Stock Out" and quantity_to_move > available_qty:

                    st.error(
                        "Stock Out Failed! "
                        "Requested quantity is greater than available stock."
                    )

                else:

                    new_qty = (
                        available_qty + quantity_to_move
                        if movement == "Stock In"
                        else available_qty - quantity_to_move
                    )

                    warehouse_value = (
                        str(selected_product[warehouse_col])
                        if warehouse_col else ""
                    )

                    location_value = (
                        str(selected_product[location_col])
                        if location_col else ""
                    )

                    asin_value = str(
                        selected_product[asin_col]
                    )

                    tx_type = (
                        "STOCK_IN"
                        if movement == "Stock In"
                        else "STOCK_OUT"
                    )

                    try:

                        with sqlite3.connect(
                            str(DB_PATH)
                        ) as con:

                            ensure_transactions(con)

                            con.execute(
                                f"""
                                UPDATE {quote(in
