import streamlit as st
import pandas as pd
import sqlite3
import re
import hmac
from pathlib import Path
from datetime import datetime

# --------------------------------------------------
# PAGE SETTINGS
# --------------------------------------------------
st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


# --------------------------------------------------
# LOGIN
# --------------------------------------------------
def login():
    try:
        username = st.secrets["login"]["username"]
        password = st.secrets["login"]["password"]
    except Exception:
        st.error("Login settings missing. Add username and password in Streamlit Secrets.")
        st.stop()

    if st.session_state.get("authenticated", False):
        return

    st.title("📦 Smart Warehouse Intelligence")
    st.subheader("Login")

    with st.form("login_form"):
        entered_user = st.text_input("Username")
        entered_password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Login")

    if submitted:
        if (
            hmac.compare_digest(entered_user, str(username))
            and hmac.compare_digest(entered_password, str(password))
        ):
            st.session_state["authenticated"] = True
            st.session_state["login_username"] = entered_user
            st.rerun()
        else:
            st.error("Incorrect username or password.")

    st.stop()


login()


# --------------------------------------------------
# DATABASE
# --------------------------------------------------
def connect():
    if not DB_PATH.exists():
        st.error("Database file not found: " + DB_PATH.name)
        st.stop()
    return sqlite3.connect(str(DB_PATH), timeout=30)


def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def find_column(data, names):
    columns = {clean_name(c): c for c in data.columns}

    for name in names:
        key = clean_name(name)
        if key in columns:
            return columns[key]

    for name in names:
        key = clean_name(name)
        for actual, original in columns.items():
            if key and key in actual:
                return original

    return None


def show_table(data):
    st.dataframe(
        data,
        use_container_width=True,
        hide_index=True
    )


def get_inventory_table(con):
    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master WHERE type='table'",
        con
    )["name"].tolist()

    if "inventory" in tables:
        return "inventory"

    raise ValueError("Inventory table not found in database.")


def load_inventory():
    with connect() as con:
        table = get_inventory_table(con)
        data = pd.read_sql_query(
            f"SELECT rowid AS _rowid_, * FROM {quote(table)}",
            con
        )
    return data, table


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


# --------------------------------------------------
# LOAD DATA
# --------------------------------------------------
try:
    df, inventory_table = load_inventory()
except Exception as error:
    st.error(f"Database error: {error}")
    st.stop()

qty_col = find_column(df, ["Quantity", "Qty"])
product_col = find_column(df, ["ProductTitle", "Product Title", "Product"])
asin_col = find_column(df, ["ASIN"])
warehouse_col = find_column(df, ["WarehouseId", "Warehouse"])
location_col = find_column(df, ["LocationId", "Location"])
age_col = find_column(df, ["AgeInDays", "Age"])
sku_col = find_column(df, ["FcSku", "FnSku", "SKU"])
expiry_col = find_column(
    df,
    ["ExpirationDate", "ExpiryDate", "Earliest_Expiry"]
)
expiry_map_col = find_column(df, ["ExpirationDateQuantityMap"])

if qty_col is None:
    st.error("Quantity column not found.")
    st.stop()

df[qty_col] = pd.to_numeric(
    df[qty_col],
    errors="coerce"
).fillna(0)


def get_value(row, col):
    if col is None:
        return ""
    value = row[col]
    return "" if pd.isna(value) else str(value)


def get_product_name(row):
    name = get_value(row, product_col)
    if name:
        return name
    return get_value(row, asin_col) or "Unknown Product"


def product_label(row):
    return (
        f"{get_product_name(row)} | "
        f"ASIN: {get_value(row, asin_col)} | "
        f"Location: {get_value(row, location_col)} | "
        f"Record: {int(row['_rowid_'])}"
    )


# --------------------------------------------------
# EXPIRY DATA
# --------------------------------------------------
def expiry_from_map(item):
    if pd.isna(item):
        return pd.NaT

    dates = re.findall(r"\d{4}-\d{2}-\d{2}", str(item))

    if not dates:
        return pd.NaT

    return pd.to_datetime(dates, errors="coerce").min()


if expiry_col:
    expiry_dates = pd.to_datetime(
        df[expiry_col],
        errors="coerce"
    )
elif expiry_map_col:
    expiry_dates = df[expiry_map_col].apply(expiry_from_map)
else:
    expiry_dates = None


# --------------------------------------------------
# STOCK UPDATE
# --------------------------------------------------
def update_stock(row, amount, tx_type):
    amount = int(amount)

    if amount <= 0:
        raise ValueError("Quantity must be greater than zero.")

    rowid = int(row["_rowid_"])

    with connect() as con:
        ensure_transactions(con)

        current = con.execute(
            f"SELECT {quote(qty_col)} FROM {quote(inventory_table)} WHERE rowid=?",
            (rowid,)
        ).fetchone()

        if current is None:
            raise ValueError("Product not found.")

        available = int(current[0] or 0)

        if tx_type == "STOCK_OUT" and amount > available:
            raise ValueError(
                f"Insufficient stock. Available: {available}"
            )

        if tx_type == "STOCK_IN":
            new_quantity = available + amount
        else:
            new_quantity = available - amount

        con.execute(
            f"UPDATE {quote(inventory_table)} "
            f"SET {quote(qty_col)}=? WHERE rowid=?",
            (new_quantity, rowid)
        )

        con.execute("""
            INSERT INTO transactions
            (timestamp, tx_type, warehouse_id, location_id, asin, quantity)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            tx_type,
            get_value(row, warehouse_col),
            get_value(row, location_col),
            get_value(row, asin_col),
            amount
        ))

    return new_quantity


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------
st.title("📦 Smart Warehouse Inventory Intelligence")

st.sidebar.success(
    f"Logged in: {st.session_state.get('login_username', 'User')}"
)

st.sidebar.metric("Total Records", f"{len(df):,}")

if st.sidebar.button("Logout"):
    st.session_state["authenticated"] = False
    st.session_state.pop("login_username", None)
    st.rerun()


# --------------------------------------------------
# NAVIGATION
# --------------------------------------------------
pages = [
    "Inventory Overview & Complete Inventory",
    "Stock Level & Zero Stock",
    "Stock Aging Analysis",
    "Expiry Risk & Expiry Alert",
    "Warehouse Analysis",
    "Warehouse Space Optimization",
    "FEFO Recommendation",
    "Health Score Analysis",
    "Search & Filter",
    "Stock In / Stock Out",
    "Transaction History"
]

page = st.sidebar.radio("Select Dashboard", pages)


# --------------------------------------------------
# 1. INVENTORY OVERVIEW
# --------------------------------------------------
if page == "Inventory Overview & Complete Inventory":

    st.header("Inventory Overview")

    a, b, c, d = st.columns(4)

    a.metric("Total Records", f"{len(df):,}")
    b.metric("Total Quantity", f"{int(df[qty_col].sum()):,}")
    c.metric("Zero Stock", int((df[qty_col] == 0).sum()))
    d.metric("Average Quantity", f"{df[qty_col].mean():.2f}")

    if warehouse_col:
        summary = (
            df.groupby(warehouse_col, dropna=False)[qty_col]
            .sum()
            .reset_index()
        )

        st.subheader("Warehouse Stock Summary")
        show_table(summary)
        st.bar_chart(summary.set_index(warehouse_col))

    st.subheader("Complete Inventory")
    show_table(df.drop(columns=["_rowid_"]))

    st.download_button(
        "Download Inventory CSV",
        df.drop(columns=["_rowid_"]).to_csv(index=False).encode("utf-8"),
        "warehouse_inventory.csv",
        "text/csv"
    )


# --------------------------------------------------
# 2. STOCK LEVEL & ZERO STOCK
# --------------------------------------------------
elif page == "Stock Level & Zero Stock":

    st.header("Stock Level & Zero Stock")

    zero = df[df[qty_col] == 0].copy()
    low = df[(df[qty_col] > 0) & (df[qty_col] <= 5)].copy()
    normal = df[df[qty_col] > 5].copy()

    a, b, c = st.columns(3)
    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Normal Stock", len(normal))

    st.subheader("Zero Stock Products")

    if zero.empty:
        st.success("No zero-stock products.")
    else:
        show_table(zero.drop(columns=["_rowid_"]))

        labels = [product_label(row) for _, row in zero.iterrows()]
        selected = st.selectbox("Select product to refill", labels)
        selected_row = zero.iloc[labels.index(selected)]

        refill = st.number_input(
            "Refill Quantity",
            min_value=1,
            step=1
        )

        if st.button("Refill Stock"):
            try:
                new_qty = update_stock(
                    selected_row,
                    refill,
                    "STOCK_IN"
                )
                st.success(f"Refill successful. New stock: {new_qty}")
                st.rerun()
            except Exception as error:
                st.error(str(error))

    st.subheader("Low Stock Products")
    show_table(low.drop(columns=["_rowid_"]))

    st.subheader("Normal Stock Products")
    show_table(normal.drop(columns=["_rowid_"]))


# --------------------------------------------------
# 3. STOCK AGING
# --------------------------------------------------
elif page == "Stock Aging Analysis":

    st.header("Stock Aging Analysis")

    if age_col:
        result = df.copy()
        result["Stock Age Days"] = pd.to_numeric(
            result[age_col],
            errors="coerce"
        ).fillna(0)

        result["Age Category"] = pd.cut(
            result["Stock Age Days"],
            bins=[-1, 30, 60, 90, float("inf")],
            labels=[
                "0-30 Days",
                "31-60 Days",
                "61-90 Days",
                "Above 90 Days"
            ]
        )

        st.bar_chart(result["Age Category"].value_counts())
        show_table(result.drop(columns=["_rowid_"]))
    else:
        st.warning("Stock age column not found.")


# --------------------------------------------------
# 4. EXPIRY RISK
# --------------------------------------------------
elif page == "Expiry Risk & Expiry Alert":

    st.header("Expiry Risk & Expiry Alert")

    if expiry_dates is None:
        st.warning("Expiry date information not found.")
    else:
        days = (
            expiry_dates -
            pd.Timestamp.today().normalize()
        ).dt.days

        result = df.copy()
        result["Expiry Date"] = expiry_dates
        result["Days To Expiry"] = days

        def expiry_status(day):
            if pd.isna(day):
                return "Unknown"
            if day < 0:
                return "Expired"
            if day <= 7:
                return "Critical"
            if day <= 30:
                return "Warning"
            return "Safe"

        result["Expiry Status"] = days.apply(expiry_status)

        st.subheader("Expiry Summary")
        st.bar_chart(result["Expiry Status"].value_counts())

        st.subheader("Product-wise Expiry Details")
        show_table(result.drop(columns=["_rowid_"]))


# --------------------------------------------------
# 5. WAREHOUSE ANALYSIS
# --------------------------------------------------
elif page == "Warehouse Analysis":

    st.header("Warehouse Analysis")

    if warehouse_col:
        result = (
            df.groupby(warehouse_col, dropna=False)[qty_col]
            .agg(["count", "sum", "mean"])
            .reset_index()
        )

        result.columns = [
            "Warehouse",
            "Product Records",
            "Total Quantity",
            "Average Quantity"
        ]

        show_table(result)
        st.bar_chart(result.set_index("Warehouse")["Total Quantity"])
    else:
        st.warning("Warehouse column not found.")


# --------------------------------------------------
# 6. WAREHOUSE SPACE OPTIMIZATION
# --------------------------------------------------
elif page == "Warehouse Space Optimization":

    st.header("📦 Warehouse Space Optimization")
    st.caption("Bin capacity and warehouse space utilization analysis.")

    try:
        with connect() as con:
            capacity = pd.read_sql_query(
                "SELECT location_id, max_capacity FROM bin_capacity",
                con
            )

        if capacity.empty:
            st.warning("Bin capacity table is empty.")

        elif location_col is None:
            st.warning("Inventory Location ID column not found.")

        else:
            capacity["max_capacity"] = pd.to_numeric(
                capacity["max_capacity"],
                errors="coerce"
            ).fillna(0)

            stock = (
                df.dropna(subset=[location_col])
                .groupby(location_col)[qty_col]
                .sum()
                .reset_index()
            )

            stock.columns = [
                "location_id",
                "used_quantity"
            ]

            capacity["location_id"] = (
                capacity["location_id"].astype(str)
            )

            stock["location_id"] = (
                stock["location_id"].astype(str)
            )

            space = capacity.merge(
                stock,
                on="location_id",
                how="left"
            )

            space["used_quantity"] = (
                space["used_quantity"].fillna(0)
            )

            space["available_space"] = (
                space["max_capacity"] -
                space["used_quantity"]
            )

            space["utilization_percent"] = space.apply(
                lambda row: (
                    row["used_quantity"] /
                    row["max_capacity"] * 100
                ) if row["max_capacity"] > 0 else 0,
                axis=1
            )

            def space_status(row):
                if row["max_capacity"] <= 0:
                    return "Capacity Missing"
                if row["used_quantity"] <= 0:
                    return "Empty"
                if row["utilization_percent"] >= 100:
                    return "Overloaded"
                if row["utilization_percent"] >= 95:
                    return "Critical"
                if row["utilization_percent"] >= 80:
                    return "Warning"
                return "Available"

            space["Space Status"] = space.apply(
                space_status,
                axis=1
            )

            a, b, c, d, e = st.columns(5)

            a.metric("Total Bins", len(space))
            b.metric(
                "Empty Bins",
                int((space["Space Status"] == "Empty").sum())
            )
            c.metric(
                "Warning Bins",
                int((space["Space Status"] == "Warning").sum())
            )
            d.metric(
                "Critical Bins",
                int((space["Space Status"] == "Critical").sum())
            )
            e.metric(
                "Overloaded Bins",
                int((space["Space Status"] == "Overloaded").sum())
            )

            valid = space[space["max_capacity"] > 0]

            if not valid.empty and valid["max_capacity"].sum() > 0:
                overall = (
                    valid["used_quantity"].sum() /
                    valid["max_capacity"].sum()
                ) * 100
            else:
                overall = 0

            st.metric(
                "Overall Space Utilization",
                f"{overall:.2f}%"
            )

            st.progress(
                min(max(overall / 100, 0), 1)
            )

            st.subheader("Space Status Chart")
            st.bar_chart(space["Space Status"].value_counts())

            st.subheader("Bin-wise Space Details")

            status_options = [
                "Empty",
                "Available",
                "Warning",
                "Critical",
                "Overloaded",
                "Capacity Missing"
            ]

            selected_status = st.multiselect(
                "Filter Space Status",
                status_options,
                default=status_options
            )

            display = space[
                space["Space Status"].isin(selected_status)
            ].copy()

            display = display.rename(columns={
                "location_id": "Location ID",
                "max_capacity": "Maximum Capacity",
                "used_quantity": "Used Quantity",
                "available_space": "Available Space",
                "utilization_percent": "Utilization (%)"
            })

            display["Utilization (%)"] = (
                display["Utilization (%)"].round(2)
            )

            def colour_status(row):
                status = row["Space Status"]

                if status == "Overloaded":
                    colour = "background-color: #ff9999"
                elif status == "Critical":
                    colour = "background-color: #ffb3b3"
                elif status == "Warning":
                    colour = "background-color: #ffe066"
                elif status == "Empty":
                    colour = "background-color: #b7e4c7"
                else:
                    colour = ""

                return [colour] * len(row)

            st.dataframe(
                display.style.apply(colour_status, axis=1),
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download Space Optimization Report",
                display.to_csv(index=False).encode("utf-8"),
                "warehouse_space_optimization.csv",
                "text/csv"
            )

    except Exception as error:
        st.error(f"Space Optimization Error: {error}")


# --------------------------------------------------
# 7. FEFO RECOMMENDATION
# --------------------------------------------------
elif page == "FEFO Recommendation":

    st.header("FEFO Recommendation")

    if expiry_dates is None:
        st.warning("Expiry date information not found.")
    else:
        result = df.copy()
        result["Expiry Date"] = expiry_dates

        result = result[result[qty_col] > 0]
        result = result.sort_values(
            "Expiry Date",
            na_position="last"
        )

        st.info(
            "FEFO: Products with earliest known expiry are listed first."
        )

        show_table(result.drop(columns=["_rowid_"]))


# --------------------------------------------------
# 8. HEALTH SCORE
# --------------------------------------------------
elif page == "Health Score Analysis":


                    



                   
 
            
