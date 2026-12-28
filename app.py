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


# =============== DATABASE ===============

def get_connection():
    return sqlite3.connect(str(DB_PATH))


def quote_identifier(name):
    return '"' + str(name).replace('"', '""') + '"'


def get_inventory_table(con):
    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%'",
        con
    )["name"].tolist()

    if "inventory" in tables:
        return "inventory"

    if not tables:
        raise ValueError("No database tables found.")

    counts = []
    for table in tables:
        count = con.execute(
            "SELECT COUNT(*) FROM " + quote_identifier(table)
        ).fetchone()[0]
        counts.append((table, count))

    return max(counts, key=lambda x: x[1])[0]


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


def load_data():
    if not DB_PATH.exists():
        st.error("Database file not found: " + DB_PATH.name)
        st.stop()

    with get_connection() as con:
        table = get_inventory_table(con)
        data = pd.read_sql_query(
            "SELECT rowid AS _rowid_, * FROM "
            + quote_identifier(table),
            con
        )

    if data.empty:
        st.error("Inventory table is empty.")
        st.stop()

    return data, table


df, inventory_table = load_data()


# =============== COLUMN DETECTION ===============

def clean_name(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def find_column(names):
    cleaned = {clean_name(c): c for c in df.columns}

    for name in names:
        key = clean_name(name)
        if key in cleaned:
            return cleaned[key]

    for name in names:
        key = clean_name(name)
        for actual, original in cleaned.items():
            if key and key in actual:
                return original

    return None


qty_col = find_column(["Quantity", "Qty", "Stock Quantity"])
age_col = find_column(["AgeInDays", "Age In Days", "Stock Age", "Age"])
warehouse_col = find_column(["Warehouse", "WarehouseId"])
location_col = find_column(["LocationId", "Location"])
product_col = find_column(["ProductTitle", "Product Title", "Product"])
asin_col = find_column(["ASIN"])
sku_col = find_column(["FcSku", "FnSku", "SKU"])

expiry_col = find_column([
    "Earliest_Expiry", "Expiry Date",
    "Expiration Date", "ExpDate", "Exp date"
])

expiry_map_col = find_column(["ExpirationDateQuantityMap"])

if qty_col is None:
    st.error("Quantity column not found.")
    st.stop()

qty = pd.to_numeric(df[qty_col], errors="coerce").fillna(0)

age = (
    pd.to_numeric(df[age_col], errors="coerce").fillna(0)
    if age_col else pd.Series(0, index=df.index)
)


# =============== EXPIRY DATE ===============

def get_expiry_dates():

    if expiry_col:
        return pd.to_datetime(
            df[expiry_col],
            errors="coerce"
        )

    if expiry_map_col:

        def extract_date(value):
            dates = re.findall(
                r"\d{4}-\d{2}-\d{2}",
                str(value)
            )

            if not dates:
                return pd.NaT

            return pd.to_datetime(
                min(dates),
                errors="coerce"
            )

        return df[expiry_map_col].apply(extract_date)

    return None


expiry_dates = get_expiry_dates()


# =============== HELPER FUNCTIONS ===============

def product_name(row):
    if product_col:
        value = row[product_col]
        if pd.notna(value) and str(value).strip():
            return str(value)

    if asin_col:
        return str(row[asin_col])

    return "Unknown product"


def safe_value(row, column):
    if column is None:
        return ""

    value = row[column]

    if pd.isna(value):
        return ""

    return str(value)


def get_product_label(row):
    value = pd.to_numeric(
        row[qty_col], errors="coerce"
    )

    stock = int(value) if pd.notna(value) else 0

    return (
        str(int(row["_rowid_"])) + " | "
        + product_name(row)
        + " | ASIN: " + safe_value(row, asin_col)
        + " | Stock: " + str(stock)
    )


def record_transaction(con, row, tx_type, amount):
    ensure_transactions(con)

    con.execute(
        """
        INSERT INTO transactions
        (timestamp, tx_type, warehouse_id,
         location_id, asin, quantity)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            tx_type,
            safe_value(row, warehouse_col),
            safe_value(row, location_col),
            safe_value(row, asin_col),
            int(amount)
        )
    )


def update_stock(rowid, amount, operation):

    with get_connection() as con:

        current = con.execute(
            "SELECT " + quote_identifier(qty_col)
            + " FROM " + quote_identifier(inventory_table)
            + " WHERE rowid = ?",
            (int(rowid),)
        ).fetchone()

        if current is None:
            raise ValueError("Product record not found.")

        current_value = pd.to_numeric(
            current[0], errors="coerce"
        )

        available = (
            int(current_value)
            if pd.notna(current_value) else 0
        )

        if operation == "STOCK_OUT" and amount > available:
            raise ValueError("Stock Out exceeds available quantity.")

        new_quantity = (
            available + amount
            if operation == "STOCK_IN"
            else available - amount
        )

        con.execute(
            "UPDATE " + quote_identifier(inventory_table)
            + " SET " + quote_identifier(qty_col)
            + " = ? WHERE rowid = ?",
            (new_quantity, int(rowid))
        )

        row = df[df["_rowid_"] == int(rowid)].iloc[0]

        record_transaction(
            con, row, operation, amount
        )

        con.commit()

    return new_quantity


# =============== APP HEADER ===============

st.title("📦 Smart Warehouse Inventory Intelligence")
st.caption(
    "Warehouse Inventory Analytics and Risk Analysis System"
)

st.sidebar.success(
    "Records loaded: " + format(len(df), ",")
)

st.sidebar.info("Database: " + DB_PATH.name)

pages = [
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

page = st.sidebar.radio(
    "Select Dashboard",
    pages
)


# =============== 1. INVENTORY OVERVIEW ===============

if page == "Inventory Overview":

    st.header("Inventory Overview")

    a, b, c, d = st.columns(4)

    a.metric("Total Records", f"{len(df):,}")
    b.metric("Total Quantity", f"{int(qty.sum()):,}")
    c.metric("Zero Stock", int((qty == 0).sum()))
    d.metric("Average Quantity", f"{qty.mean():.2f}")

    st.subheader("Inventory Dataset Preview")
    st.dataframe(df.head(100), use_container_width=True)


# =============== 2. STOCK LEVEL ANALYSIS ===============

elif page == "Stock Level Analysis":

    st.header("Stock Level Analysis")

    zero = df[qty == 0]
    low = df[(qty > 0) & (qty <= 5)]
    normal = df[qty > 5]

    a, b, c = st.columns(3)

    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Stock Above 5", len(normal))

    summary = pd.DataFrame({
        "Products": [len(zero), len(low), len(normal)]
    }, index=[
        "Zero Stock", "Low Stock", "Stock Above 5"
    ])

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


# =============== 3. STOCK AGING ANALYSIS ===============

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
            age, bins=bins, labels=labels
        )

        st.bar_chart(
            aging.value_counts().reindex(
                labels, fill_value=0
            )
        )

        result = df.copy()
        result["Stock_Age_Days"] = age

        st.dataframe(result, use_container_width=True)

    else:
        st.warning("Stock age column not found.")


# =============== 4. EXPIRY RISK ANALYSIS ===============

elif page == "Expiry Risk Analysis":

    st.header("Expiry Risk Analysis")

    if expiry_dates is not None:

        today = pd.Timestamp.today().normalize()
        days = (expiry_dates - today).dt.days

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

        st.dataframe(result, use_container_width=True)

    else:
        st.warning("Expiry date information not found.")


# =============== 5. WAREHOUSE ANALYSIS ===============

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
            summary.set_index(
                warehouse_col
            )["Total_Quantity"]
        )

    else:
        st.warning("Warehouse column not found.")


# =============== 6. FEFO RECOMMENDATION ===============

elif page == "FEFO Recommendation":

    st.header("FEFO Recommendation")

    if expiry_dates is not None:

        result = df.copy()
        result["Expiry_Date"] = expiry_dates
        result["Available_Quantity"] = qty

        result = result[
            result["Available_Quantity"] > 0
        ].sort_values(
            "Expiry_Date",
            na_position="last"
        )

        st.info(
            "Products are arranged by earliest available expiry date."
        )

        st.dataframe(result, use_container_width=True)

    else:
        st.warning("Expiry date information not found.")


# =============== 7. HEALTH SCORE ANALYSIS ===============

elif page == "Health Score Analysis":

    st.header("Inventory Health Score")

    result = df.copy()

    result["Health_Score"] = (
        (qty > 0).astype(int) * 50
        + (age <= 90).astype(int) * 50
    )

    result["Health_Priority"] = (
        result["Health_Score"].apply(
            lambda x: "Healthy"
            if x == 100 else "Needs Review"
        )
    )

    st.metric(
        "Average Inventory Health Score",
        f"{result['Health_Score'].mean():.2f}"
    )

    st.caption(
        "Illustrative score based on stock availability and age."
    )

    st.dataframe(result, use_container_width=True)


# =============== 8. SEARCH & FILTER ===============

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

    st.dataframe(filtered, use_container_width=True)


# =============== 9. COMPLETE INVENTORY ===============

elif page == "Complete Inventory":

    st.header("Complete Inventory Data")

    st.write("Total Records:", len(df))

    st.dataframe(df, use_container_width=True)

    st.download_button(
        "Download Inventory CSV",
        data=df.drop(
            columns=["_rowid_"],
            errors="ignore"
        ).to_csv(index=False).encode("utf-8"),
        file_name="warehouse_inventory.csv",
        mime="text/csv"
    )


# =============== 10. EXPIRY ALERT ===============

elif page == "Expiry Alert":

    st.header("🚨 Product Expiry Alert")

    if expiry_dates is None:

        st.warning("Expiry date information not found.")

    else:

        today = pd.Timestamp.today().normalize()
        days = (expiry_dates - today).dt.days

        result = df.copy()
        result["Days_To_Expiry"] = days

        def expiry_status(value):

            if pd.isna(value):
                return "Unknown"

            if value < 0:
                return "Expired"

            if value <= 7:
                return "Critical"

            if value <= 30:
                return "Warning"

            return "Safe"

        result["Expiry_Status"] = days.apply(
            expiry_status
        )

        a, b, c, d = st.columns(4)

        a.metric(
            "Expired",
            int((days < 0).sum())
        )

        b.metric(
            "Critical (0-7 days)",
            int(((days >= 0) & (days <= 7)).sum())
        )

        c.metric(
            "Warning (8-30 days)",
            int(((days > 7) & (days <= 30)).sum())
        )

        d.metric(
            "Safe",
            int((days > 30).sum())
        )

        def expiry_colour(row):

            status = row["Expiry_Status"]

            if status == "Expired":
                colour = "#ff9999"

            elif status == "Critical":
                colour = "#ffb3b3"

            elif status == "Warning":
                colour = "#fff0a6"

            elif status == "Safe":
                colour = "#b7e4c7"

            else:
                colour = "#dddddd"

            return [
                "background-color: " + colour
                + "; color: #222222"
            ] * len(row)

        st.subheader("Product-wise Expiry Details")

        st.dataframe(
            result.style.apply(
                expiry_colour,
                axis=1
            ),
            use_container_width=True
        )


# =============== 11. ZERO STOCK PRODUCTS ===============

elif page == "Zero Stock Products":

    st.header("📦 Zero Stock Products")

    zero = df[qty == 0].copy()

    st.metric(
        "Zero Stock Product Records",
        len(zero)
    )

    if zero.empty:

        st.success("No zero stock products found.")

    else:

        display_columns = [
            c for c in [
                product_col,
                asin_col,
                sku_col,
                warehouse_col,
                location_col,
                qty_col
            ] if c is not None
        ]

        st.subheader("Products Requiring Stock Refill")

        st.dataframe(
            zero[display_columns],
            use_container_width=True
        )

        st.divider()

        st.subheader("Direct Stock Refill")

        zero_labels = [
            get_product_label(row)
            for _, row in zero.iterrows()
        ]

        selected_label = st.selectbox(
            "Select Zero Stock Product",
            zero_labels,
            key="zero_refill_product"
        )

        selected_index = zero_labels.index(selected_label)
        selected_row = zero.iloc[selected_index]

        refill_quantity = st.number_input(
            "Enter Refill Quantity",
            min_value=1,
            step=1,
            key="zero_refill_quantity"
        )

        if st.button("Refill Selected Product"):

            try:

                new_quantity = update_stock(
                    selected_row["_rowid_"],
                    int(refill_quantity),
                    "STOCK_IN"
                )

                st.success(
                    "Stock refill successful! New stock: "
                    + str(new_quantity)
                )

                st.rerun()

            except Exception as error:
                st.error("Refill failed: " + str(error))


# =============== 12. STOCK IN / STOCK OUT ===============

elif page == "Stock In / Stock Out":

    st.header("Stock In / Stock Out")

    labels = [
        get_product_label(row)
        for _, row in df.iterrows()
    ]

    selected_label = st.selectbox(
        "Select Product",
        labels,
        key="stock_product"
    )

    selected_position = labels.index(selected_label)
    selected_row = df.iloc[selected_position]

    available_value = pd.to_numeric(
        selected_row[qty_col],
        errors="coerce"
    )

    available_qty = (
        int(available_value)
        if pd.notna(available_value) else 0
    )

    st.metric("Available Stock", available_qty)

    operation = st.radio(
        "Transaction Type",
        ["Stock In", "Stock Out"],
        horizontal=True
    )

    amount = st.number_input(
        "Enter Quantity",
        min_value=1,
        step=1
    )

    if st.button("Submit Transaction"):

        tx_type = (
            "STOCK_IN"
            if operation == "Stock In"
            else "STOCK_OUT"
        )

        try:

            new_quantity = update_stock(
                selected_row["_rowid_"],
                int(amount),
                tx_type
            )

            st.success(
                operation + " successful! New stock: "
                + str(new_quantity)
            )

            st.rerun()

        except Exception as error:
            st.error("Transaction failed: " + str(error))


# =============== 13. TRANSACTION HISTORY ===============

elif page == "Transaction History":

    st.header("📋 Stock Transaction History")

    try:

        with get_connection() as con:

            ensure_transactions(con)

            history = pd.read_sql_query(
                "SELECT * FROM transactions "
                "ORDER BY tx_id DESC",
                con
            )

        if history.empty:

            st.info("No transactions available.")

        else:

            choices = ["All"] + sorted(
                history["tx_type"]
                .dropna()
                .unique()
                .tolist()
            )

            selected_type = st.selectbox(
                "Filter Transaction Type",
                choices
            )

            if selected_type != "All":

                history = history[
                    history["tx_type"] == selected_type
                ]

            st.metric(
                "Displayed Transactions",
                len(history)
            )

            st.dataframe(
                history,
                use_container_width=True
            )

            st.download_button(
                "Download Transaction History",
                data=history.to_csv(
                    index=False
                ).encode("utf-8"),
                file_name="warehouse_transactions.csv",
