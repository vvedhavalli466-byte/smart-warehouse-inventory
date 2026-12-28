import streamlit as st
import pandas as pd
import sqlite3
import re
from pathlib import Path
from datetime import datetime

st.set_page_config(page_title="Smart Warehouse Intelligence", page_icon="📦", layout="wide")

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def connect():
    if not DB_PATH.exists():
        st.error(f"Database file not found: {DB_PATH.name}")
        st.stop()
    return sqlite3.connect(str(DB_PATH), timeout=30)


def get_table(con):
    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
        con
    )["name"].tolist()
    if "inventory" in tables:
        return "inventory"
    if not tables:
        raise ValueError("No tables found")
    return max(
        tables,
        key=lambda t: con.execute(
            f"SELECT COUNT(*) FROM {quote(t)}"
        ).fetchone()[0]
    )


def load_data():
    with connect() as con:
        table = get_table(con)
        data = pd.read_sql_query(
            f"SELECT rowid AS _rowid_, * FROM {quote(table)}",
            con
        )
    return data, table


try:
    df, inventory_table = load_data()
except Exception as e:
    st.error(f"Database error: {e}")
    st.stop()


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def find_column(names):
    lookup = {clean_name(c): c for c in df.columns}
    for name in names:
        if clean_name(name) in lookup:
            return lookup[clean_name(name)]
    for name in names:
        key = clean_name(name)
        for actual, original in lookup.items():
            if key and key in actual:
                return original
    return None


qty_col = find_column(["Quantity", "Qty"])
product_col = find_column(["ProductTitle", "Product Title", "Product"])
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


def val(row, column):
    if column is None:
        return ""
    value = row[column]
    return "" if pd.isna(value) else str(value)


def product_name(row):
    if product_col and pd.notna(row[product_col]):
        return str(row[product_col])
    return val(row, asin_col) or "Unknown Product"


def expiry_from_map(item):
    if pd.isna(item):
        return pd.NaT
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", str(item))
    if not dates:
        return pd.NaT
    parsed = pd.to_datetime(dates, errors="coerce")
    return parsed.min()


if expiry_col:
    expiry_dates = pd.to_datetime(df[expiry_col], errors="coerce")
elif expiry_map_col:
    expiry_dates = df[expiry_map_col].apply(expiry_from_map)
else:
    expiry_dates = None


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

    with connect() as con:
        ensure_transactions(con)

        current = con.execute(
            f"SELECT {quote(qty_col)} FROM {quote(inventory_table)} WHERE rowid=?",
            (rowid,)
        ).fetchone()

        if current is None:
            raise ValueError("Product record not found")

        available = int(current[0] or 0)

        if tx_type == "STOCK_OUT" and amount > available:
            raise ValueError(f"Insufficient stock. Available: {available}")

        new_qty = available + amount if tx_type == "STOCK_IN" else available - amount

        con.execute(
            f"UPDATE {quote(inventory_table)} SET {quote(qty_col)}=? WHERE rowid=?",
            (new_qty, rowid)
        )

        con.execute("""
            INSERT INTO transactions
            (timestamp, tx_type, warehouse_id, location_id, asin, quantity)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            tx_type,
            val(row, warehouse_col),
            val(row, location_col),
            val(row, asin_col),
            amount
        ))

    return new_qty


def show_table(data):
    st.dataframe(data, use_container_width=True, hide_index=True)


def product_label(row):
    return (
        f"{product_name(row)} | ASIN: {val(row, asin_col)} | "
        f"Warehouse: {val(row, warehouse_col)} | "
        f"Location: {val(row, location_col)} | "
        f"Record: {int(row['_rowid_'])}"
    )


st.title("📦 Smart Warehouse Inventory Intelligence")
st.sidebar.success(f"Total Records: {len(df):,}")
st.sidebar.info(f"Database: {DB_PATH.name}")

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
    a.metric("Total Records", f"{len(df):,}")
    b.metric("Total Quantity", f"{int(df[qty_col].sum()):,}")
    c.metric("Zero Stock", int((df[qty_col] == 0).sum()))
    d.metric("Average Quantity", f"{df[qty_col].mean():.2f}")
    show_table(df.drop(columns=["_rowid_"]).head(100))


# 2 STOCK LEVEL ANALYSIS
elif page == "Stock Level Analysis":
    st.header("Stock Level Analysis")
    zero = df[df[qty_col] == 0]
    low = df[(df[qty_col] > 0) & (df[qty_col] <= 5)]
    normal = df[df[qty_col] > 5]

    a, b, c = st.columns(3)
    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Normal Stock", len(normal))

    summary = pd.DataFrame({
        "Category": ["Zero Stock", "Low Stock", "Normal Stock"],
        "Records": [len(zero), len(low), len(normal)]
    })
    st.bar_chart(summary.set_index("Category"))

    choice = st.selectbox("Select Category", ["Zero Stock", "Low Stock", "Normal Stock"])
    result = {"Zero Stock": zero, "Low Stock": low, "Normal Stock": normal}[choice]
    show_table(result.drop(columns=["_rowid_"]))


# 3 STOCK AGING ANALYSIS
elif page == "Stock Aging Analysis":
    st.header("Stock Aging Analysis")
    if age_col:
        age = pd.to_numeric(df[age_col], errors="coerce").fillna(0)
        result = df.copy()
        result["Stock Age Days"] = age
        result["Age Category"] = pd.cut(
            age,
            bins=[-1, 30, 60, 90, float("inf")],
            labels=["0-30 Days", "31-60 Days", "61-90 Days", "Above 90 Days"]
        )
        st.bar_chart(result["Age Category"].value_counts())
        show_table(result.drop(columns=["_rowid_"]))
    else:
        st.warning("Stock age column not found")


# 4 EXPIRY RISK ANALYSIS
elif page == "Expiry Risk Analysis":
    st.header("Expiry Risk Analysis")
    if expiry_dates is None:
        st.warning("Expiry date information not found")
    else:
        days = (expiry_dates - pd.Timestamp.today().normalize()).dt.days
        result = df.copy()
        result["Expiry Date"] = expiry_dates
        result["Days To Expiry"] = days
        a, b, c = st.columns(3)
        a.metric("Expired", int((days < 0).sum()))
        b.metric("Expiring within 30 days", int(((days >= 0) & (days <= 30)).sum()))
        c.metric("Unknown Date", int(days.isna().sum()))
        show_table(result.drop(columns=["_rowid_"]))


# 5 WAREHOUSE ANALYSIS
elif page == "Warehouse Analysis":
    st.header("Warehouse Analysis")
    if warehouse_col:
        result = df.groupby(warehouse_col, dropna=False)[qty_col].agg(
            ["count", "sum", "mean"]
        ).reset_index()
        show_table(result)
        st.bar_chart(result.set_index(warehouse_col)["sum"])
    else:
        st.warning("Warehouse column not found")


# 6 FEFO RECOMMENDATION
elif page == "FEFO Recommendation":
    st.header("FEFO Recommendation")
    if expiry_dates is None:
        st.warning("Expiry date information not found")
    else:
        result = df.copy()
        result["Expiry Date"] = expiry_dates
        result = result[result[qty_col] > 0]
        result = result.sort_values("Expiry Date", na_position="last")
        show_table(result.drop(columns=["_rowid_"]))


# 7 HEALTH SCORE ANALYSIS
elif page == "Health Score Analysis":
    st.header("Health Score Analysis")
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
    show_table(result.drop(columns=["_rowid_"]))


# 8 SEARCH & FILTER
elif page == "Search & Filter":
    st.header("Search & Filter")
    search = st.text_input("Search Product Name / ASIN / SKU")
    result = df.copy()

    if search:
        mask = result.astype(str).apply(
            lambda col: col.str.contains(search, case=False, na=False, regex=False)
        ).any(axis=1)
        result = result[mask]

    st.write("Matching records:", len(result))
    show_table(result.drop(columns=["_rowid_"]))


# 9 COMPLETE INVENTORY
elif page == "Complete Inventory":
    st.header("Complete Inventory")
    result = df.drop(columns=["_rowid_"])
    show_table(result)
    st.download_button(
        "Download Inventory CSV",
        result.to_csv(index=False).encode("utf-8"),
        "warehouse_inventory.csv",
        "text/csv"
    )


# 10 EXPIRY ALERT WITH COLOURS
elif page == "Expiry Alert":
    st.header("🚨 Product-wise Expiry Alert")

    if expiry_dates is None:
        st.warning("Expiry date information not found")
    else:
        days = (expiry_dates - pd.Timestamp.today().normalize()).dt.days
        result = df.copy()
        result["Expiry_Date"] = expiry_dates.dt.strftime("%Y-%m-%d")
        result["Days_To_Expiry"] = days

        def expiry_status(x):
            if pd.isna(x):
                return "Unknown"
            if x < 0:
                return "Expired"
            if x <= 7:
                return "Critical"
            if x <= 30:
                return "Warning"
            return "Safe"

        result["Expiry_Status"] = days.apply(expiry_status)

        a, b, c, d = st.columns(4)
        a.metric("Expired", int((days < 0).sum()))
        b.metric("Critical (0-7 days)", int(((days >= 0) & (days <= 7)).sum()))
        c.metric("Warning (8-30 days)", int(((days > 7) & (days <= 30)).sum()))
        d.metric("Safe", int((days > 30).sum()))

        st.subheader("Product-wise Expiry Details")

        columns = [
            col for col in [
                product_col, asin_col, warehouse_col, location_col,
                qty_col, "Expiry_Date", "Days_To_Expiry", "Expiry_Status"
            ] if col is not None and col in result.columns
        ]

        def expiry_colour(row):
            status = str(row.get("Expiry_Status", ""))

            if status in ["Expired", "Critical"]:
                colour = "background-color: #ff9999; color: #111111"
            elif status == "Warning":
                colour = "background-color: #ffe066; color: #111111"
            elif status == "Safe":
                colour = "background-color: #b7e4c7; color: #111111"
            else:
                colour = "background-color: #dddddd; color: #111111"

            return pd.Series([colour] * len(row), index=row.index)

        try:
            styled = result[columns].style.apply(expiry_colour, axis=1)
            st.dataframe(styled, use_container_width=True, hide_index=True)
        except Exception:
            st.warning("Colour display is not supported by this Streamlit version. Showing normal table.")
            show_table(result[columns])


# 11 ZERO STOCK PRODUCTS
elif page == "Zero Stock Products":
    st.header("Zero Stock Products")
    zero = df[df[qty_col] == 0].copy()
    st.metric("Zero Stock Records", len(zero))

    columns = [
        col for col in [
            product_col, asin_col, sku_col,
            warehouse_col, location_col, qty_col
        ] if col is not None
    ]
    show_table(zero[columns])

    if not zero.empty:
        labels = [product_label(row) for _, row in zero.iterrows()]
        selected = st.selectbox("Select Product to Refill", labels)
        row = zero.iloc[labels.index(selected)]
        amount = st.number_input("Refill Quantity", min_value=1, step=1)

        if st.button("Refill Stock"):
            try:
                new_qty = update_stock(row, amount, "STOCK_IN")
                st.success(f"Stock refill successful. New quantity: {new_qty}")
                st.rerun()
            except Exception as e:
                st.error(str(e))


# 12 STOCK IN / STOCK OUT
elif page == "Stock In / Stock Out":
    st.header("Stock In / Stock Out")

    labels = [product_label(row) for _, row in df.iterrows()]
    selected = st.selectbox("Select Product Name + ASIN", labels)
    row = df.iloc[labels.index(selected)]

    available = int(row[qty_col])
    st.metric("Available Stock", available)

    operation = st.radio("Transaction Type", ["Stock In", "Stock Out"], horizontal=True)
    amount = st.number_input("Enter Quantity", min_value=1, step=1)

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
        with connect() as con:
            ensure_transactions(con)
            history = pd.read_sql_query(
                "SELECT * FROM transactions ORDER BY tx_id DESC",
                con
            )

        if history.empty:
            st.info("No transactions found")
        else:
            options = ["All"] + sorted(history["tx_type"].dropna().unique().tolist())
            selected = st.selectbox("Filter Transaction Type", options)

            if selected != "All":
                history = history[history["tx_type"] == selected]

            st.metric("Displayed Transactions", len(history))
            show_table(history)

            st.download_button(
                "Download Transaction History",
                history.to_csv(index=False).encode("utf-8"),
                "transaction_history.csv",
                "text/csv"
            )
    except Exception as e:
        st.error(f"Transaction history error: {e}")

