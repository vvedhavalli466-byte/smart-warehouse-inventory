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


# DATABASE CONNECTION
def get_connection():
    if not DB_PATH.exists():
        st.error("Database file not found: " + DB_PATH.name)
        st.stop()
    return sqlite3.connect(str(DB_PATH), timeout=30)


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def get_inventory_table(con):
    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
        con
    )["name"].tolist()

    if "inventory" in tables:
        return "inventory"

    if not tables:
        raise ValueError("No database tables found")

    counts = []
    for table in tables:
        count = con.execute(
            'SELECT COUNT(*) FROM "' + table.replace('"', '""') + '"'
        ).fetchone()[0]
        counts.append((table, count))

    return max(counts, key=lambda x: x[1])[0]


def load_data():
    with get_connection() as con:
        table = get_inventory_table(con)
        data = pd.read_sql_query(
            'SELECT rowid AS _rowid_, * FROM "' +
            table.replace('"', '""') + '"',
            con
        )
    return data, table


try:
    df, inventory_table = load_data()
except Exception as e:
    st.error("Database loading error: " + str(e))
    st.stop()


def find_column(names):
    columns = {clean_name(c): c for c in df.columns}

    for name in names:
        key = clean_name(name)
        if key in columns:
            return columns[key]

    for name in names:
        key = clean_name(name)
        for actual, original in columns.items():
            if key in actual:
                return original

    return None


qty_col = find_column(["Quantity", "Qty"])
product_col = find_column(["ProductTitle", "Product Title"])
asin_col = find_column(["ASIN"])
warehouse_col = find_column(["WarehouseId", "Warehouse"])
location_col = find_column(["LocationId", "Location"])
age_col = find_column(["AgeInDays", "Age"])
sku_col = find_column(["FcSku", "FnSku", "SKU"])
expiry_col = find_column(["Earliest_Expiry", "ExpiryDate", "ExpirationDate"])
expiry_map_col = find_column(["ExpirationDateQuantityMap"])

if qty_col is None:
    st.error("Quantity column not found")
    st.stop()

df[qty_col] = pd.to_numeric(df[qty_col], errors="coerce").fillna(0)


def product_name(row):
    if product_col and pd.notna(row[product_col]):
        return str(row[product_col])
    if asin_col:
        return str(row[asin_col])
    return "Unknown Product"


def value(row, column):
    if column is None or pd.isna(row[column]):
        return ""
    return str(row[column])


def expiry_from_map(item):
    if pd.isna(item):
        return pd.NaT
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", str(item))
    if not dates:
        return pd.NaT
    return pd.to_datetime(dates, errors="coerce").min()


if expiry_col:
    expiry_dates = pd.to_datetime(df[expiry_col], errors="coerce")
elif expiry_map_col:
    expiry_dates = df[expiry_map_col].apply(expiry_from_map)
else:
    expiry_dates = None


# TRANSACTION TABLE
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


def update_stock(row, amount, tx_type):
    amount = int(amount)

    if amount <= 0:
        raise ValueError("Quantity must be greater than zero")

    rowid = int(row["_rowid_"])

    with get_connection() as con:
        ensure_transactions(con)

        current = con.execute(
            'SELECT "' + qty_col.replace('"', '""') +
            '" FROM "' + inventory_table.replace('"', '""') +
            '" WHERE rowid=?',
            (rowid,)
        ).fetchone()

        if current is None:
            raise ValueError("Product not found")

        available = int(current[0] or 0)

        if tx_type == "STOCK_OUT" and amount > available:
            raise ValueError(
                "Insufficient stock. Available: " + str(available)
            )

        if tx_type == "STOCK_IN":
            new_qty = available + amount
        else:
            new_qty = available - amount

        con.execute(
            'UPDATE "' + inventory_table.replace('"', '""') +
            '" SET "' + qty_col.replace('"', '""') +
            '"=? WHERE rowid=?',
            (new_qty, rowid)
        )

        con.execute("""
            INSERT INTO transactions
            (timestamp, tx_type, warehouse_id, location_id, asin, quantity)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            tx_type,
            value(row, warehouse_col),
            value(row, location_col),
            value(row, asin_col),
            amount
        ))

    return new_qty


def show_table(data):
    st.dataframe(
        data,
        use_container_width=True,
        hide_index=True
    )


# SIDEBAR
st.title("📦 Smart Warehouse Inventory Intelligence")
st.sidebar.success("Total Records: " + str(len(df)))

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

page = st.sidebar.radio("Select Dashboard", pages)


# 1 INVENTORY OVERVIEW
if page == "Inventory Overview":
    st.header("Inventory Overview")

    a, b, c, d = st.columns(4)
    a.metric("Total Records", len(df))
    b.metric("Total Quantity", int(df[qty_col].sum()))
    c.metric("Zero Stock", int((df[qty_col] == 0).sum()))
    d.metric("Average Quantity", round(df[qty_col].mean(), 2))

    show_table(df.drop(columns=["_rowid_"], errors="ignore").head(100))


# 2 STOCK LEVEL
elif page == "Stock Level Analysis":
    st.header("Stock Level Analysis")

    zero = df[df[qty_col] == 0]
    low = df[(df[qty_col] > 0) & (df[qty_col] <= 5)]
    normal = df[df[qty_col] > 5]

    a, b, c = st.columns(3)
    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Normal Stock", len(normal))

    choice = st.selectbox(
        "Select Stock Category",
        ["Zero Stock", "Low Stock", "Normal Stock"]
    )

    result = {
        "Zero Stock": zero,
        "Low Stock": low,
        "Normal Stock": normal
    }[choice]

    show_table(result.drop(columns=["_rowid_"], errors="ignore"))


# 3 STOCK AGING
elif page == "Stock Aging Analysis":
    st.header("Stock Aging Analysis")

    if age_col:
        age = pd.to_numeric(df[age_col], errors="coerce").fillna(0)
        result = df.copy()
        result["Stock Age"] = age

        result["Age Category"] = pd.cut(
            age,
            bins=[-1, 30, 60, 90, float("inf")],
            labels=["0-30 Days", "31-60 Days", "61-90 Days", "Above 90 Days"]
        )

        st.bar_chart(result["Age Category"].value_counts())
        show_table(result.drop(columns=["_rowid_"], errors="ignore"))
    else:
        st.warning("Stock age column not found")


# 4 EXPIRY RISK
elif page == "Expiry Risk Analysis":
    st.header("Expiry Risk Analysis")

    if expiry_dates is None:
        st.warning("Expiry date column not found")
    else:
        days = (expiry_dates - pd.Timestamp.today().normalize()).dt.days
        result = df.copy()
        result["Expiry Date"] = expiry_dates
        result["Days To Expiry"] = days

        st.metric("Expired", int((days < 0).sum()))
        st.metric("Expiring within 30 days", int(((days >= 0) & (days <= 30)).sum()))
        show_table(result.drop(columns=["_rowid_"], errors="ignore"))


# 5 WAREHOUSE ANALYSIS
elif page == "Warehouse Analysis":
    st.header("Warehouse Analysis")

    if warehouse_col:
        result = df.groupby(warehouse_col)[qty_col].agg(
            ["count", "sum", "mean"]
        ).reset_index()

        show_table(result)
        st.bar_chart(result.set_index(warehouse_col)["sum"])
    else:
        st.warning("Warehouse column not found")


# 6 FEFO
elif page == "FEFO Recommendation":
    st.header("FEFO Recommendation")

    if expiry_dates is None:
        st.warning("Expiry date information not found")
    else:
        result = df.copy()
        result["Expiry Date"] = expiry_dates
        result = result[result[qty_col] > 0]
        result = result.sort_values("Expiry Date", na_position="last")

        show_table(result.drop(columns=["_rowid_"], errors="ignore"))


# 7 HEALTH SCORE
elif page == "Health Score Analysis":
    st.header("Inventory Health Score")

    result = df.copy()
    stock_score = (df[qty_col] > 0).astype(int) * 50

    if age_col:
        age = pd.to_numeric(df[age_col], errors="coerce").fillna(0)
        age_score = (age <= 90).astype(int) * 50
    else:
        age_score = pd.Series(50, index=df.index)

    result["Health Score"] = stock_score + age_score
    result["Health Status"] = result["Health Score"].apply(
        lambda x: "Healthy" if x == 100 else "Needs Review"
    )

    st.metric("Average Health Score", round(result["Health Score"].mean(), 2))
    show_table(result.drop(columns=["_rowid_"], errors="ignore"))


# 8 SEARCH
elif page == "Search & Filter":
    st.header("Search & Filter")

    search = st.text_input("Search Product Name / ASIN / SKU")

    result = df.copy()

    if search:
        mask = result.astype(str).apply(
            lambda x: x.str.contains(search, case=False, na=False, regex=False)
        ).any(axis=1)
        result = result[mask]

    st.write("Matching records:", len(result))
    show_table(result.drop(columns=["_rowid_"], errors="ignore"))


# 9 COMPLETE INVENTORY
elif page == "Complete Inventory":
    st.header("Complete Inventory")

    show_table(df.drop(columns=["_rowid_"], errors="ignore"))

    csv = df.drop(columns=["_rowid_"], errors="ignore").to_csv(index=False).encode("utf-8")

    st.download_button(
        "Download Inventory CSV",
        csv,
        "warehouse_inventory.csv",
        "text/csv"
    )


# 10 EXPIRY ALERT
elif page == "Expiry Alert":
    st.header("🚨 Product-wise Expiry Alert")

    if expiry_dates is None:
        st.warning("Expiry date information not found")
    else:
        days = (expiry_dates - pd.Timestamp.today().normalize()).dt.days

        result = df.copy()
        result["Expiry Date"] = expiry_dates.dt.strftime("%Y-%m-%d")
        result["Days To Expiry"] = days

        def expiry_status(x):
            if pd.isna(x):
                return "Unknown"
            if x < 0:
                return "🔴 Expired"
            if x <= 7:
                return "🔴 Critical"
            if x <= 30:
                return "🟡 Warning"
            return "🟢 Safe"

        result["Expiry Status"] = days.apply(expiry_status)

        a, b, c, d = st.columns(4)
        a.metric("Expired", int((days < 0).sum()))
        b.metric("Critical", int(((days >= 0) & (days <= 7)).sum()))
        c.metric("Warning", int(((days > 7) & (days <= 30)).sum()))
        d.metric("Safe", int((days > 30).sum()))

        st.subheader("Product-wise Expiry Details")

        columns = [
            x for x in [
                product_col, asin_col, warehouse_col,
                location_col, qty_col, "Expiry Date",
                "Days To Expiry", "Expiry Status"
            ] if x is not None
        ]

        show_table(result[columns])


# 11 ZERO STOCK
elif page == "Zero Stock Products":
    st.header("Zero Stock Products")

    zero = df[df[qty_col] == 0].copy()
    st.metric("Zero Stock Products", len(zero))

    columns = [
        x for x in [
            product_col, asin_col, sku_col,
            warehouse_col, location_col, qty_col
        ] if x is not None
    ]

    show_table(zero[columns])

    if not zero.empty:
        labels = [
            f"{product_name(row)} | ASIN: {value(row, asin_col)} | "
            f"Warehouse: {value(row, warehouse_col)} | "
            f"Location: {value(row, location_col)} | Record: {row['_rowid_']}"
            for _, row in zero.iterrows()
        ]

        selected = st.selectbox("Select Product to Refill", labels)
        row = zero.iloc[labels.index(selected)]

        amount = st.number_input(
            "Refill Quantity",
            min_value=1,
            step=1,
            key="zero_refill_amount"
        )

        if st.button("Refill Stock"):
            try:
                new_qty = update_stock(row, amount, "STOCK_IN")
                st.success(f"Stock updated. New quantity: {new_qty}")
                st.rerun()
            except Exception as e:
                st.error(str(e))


# 12 STOCK IN / OUT
elif page == "Stock In / Stock Out":
    st.header("Stock In / Stock Out")

    labels = [
        f"{product_name(row)} | ASIN: {value(row, asin_col)} | "
        f"Warehouse: {value(row, warehouse_col)} | "
        f"Location: {value(row, location_col)} | Record: {row['_rowid_']}"
        for _, row in df.iterrows()
    ]

    selected = st.selectbox("Select Product Name + ASIN", labels)
    row = df.iloc[labels.index(selected)]

    available = int(row[qty_col])
    st.metric("Available Stock", available)

    operation = st.radio(
        "Transaction",
        ["Stock In", "Stock Out"],
        horizontal=True
    )

    amount = st.number_input(
        "Quantity",
        min_value=1,
        step=1,
        key="stock_amount"
    )

    if st.button("Submit Transaction"):
        try:
            tx_type = "STOCK_IN" if operation == "Stock In" else "STOCK_OUT"
            new_qty = update_stock(row, amount, tx_type)

            st.success(f"{operation} successful. New stock: {new_qty}")
            st.rerun()
        except Exception as e:
            st.error(str(e))


# 13 TRANSACTION HISTORY
elif page == "Transaction History":
    st.header("Transaction History")

    try:
        with get_connection() as con:
            ensure_transactions(con)

            history = pd.read_sql_query(
                "SELECT * FROM transactions ORDER BY tx_id DESC",
                con
            )

        if history.empty:
            st.info("No transactions found")
        else:
            options = ["All"] + sorted(history["tx_type"].dropna().unique().tolist())
            selected_type = st.selectbox("Filter Transaction Type", options)

            if selected_type != "All":
                history = history[history["tx_type"] == selected_type]

            st.metric("Total Transactions", len(history))
            show_table(history)

            csv = history.to_csv(index=False).encode("utf-8")

            st.download_button(
                "Download Transaction History",
                csv,
                "transaction_history.csv",
                "text/csv"
            )

    except Exception as e:
        st.error("Transaction history error: " + str(e))
