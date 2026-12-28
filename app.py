import streamlit as st
import pandas as pd
import sqlite3
import re
import hmac
from pathlib import Path
from datetime import datetime

# ==================================================
# 1. SETTINGS
# ==================================================

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


# ==================================================
# 2. DATABASE CONNECTION
# ==================================================

def connect():
    if not DB_PATH.exists():
        st.error("Database file not found: " + DB_PATH.name)
        st.stop()

    return sqlite3.connect(str(DB_PATH), timeout=30)


def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def find_column(data, possible_names):
    columns = {
        clean_name(col): col
        for col in data.columns
    }

    for name in possible_names:
        key = clean_name(name)
        if key in columns:
            return columns[key]

    for name in possible_names:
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


# ==================================================
# 3. LOGIN
# ==================================================

def login():

    if st.session_state.get("authenticated", False):
        return

    st.title("📦 Smart Warehouse Intelligence")
    st.subheader("User Login")

    try:
        username = st.secrets["login"]["username"]
        password = st.secrets["login"]["password"]
    except Exception:
        st.error("Please configure login details in Streamlit Secrets.")
        st.stop()

    with st.form("login_form"):
        entered_user = st.text_input("Username")
        entered_password = st.text_input(
            "Password",
            type="password"
        )
        submit = st.form_submit_button("Login")

    if submit:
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


# ==================================================
# 4. LOAD INVENTORY
# ==================================================

try:
    with connect() as con:
        tables = pd.read_sql_query(
            "SELECT name FROM sqlite_master WHERE type='table'",
            con
        )["name"].tolist()

        if "inventory" not in tables:
            st.error("Inventory table not found.")
            st.stop()

        df = pd.read_sql_query(
            'SELECT rowid AS _rowid_, * FROM "inventory"',
            con
        )

except Exception as error:
    st.error(f"Database loading error: {error}")
    st.stop()


qty_col = find_column(df, ["Quantity", "Qty"])
product_col = find_column(df, ["ProductTitle", "Product"])
warehouse_col = find_column(df, ["WarehouseId", "Warehouse"])
location_col = find_column(df, ["LocationId", "Location"])
asin_col = find_column(df, ["ASIN"])
age_col = find_column(df, ["AgeInDays", "Age"])
sku_col = find_column(df, ["FcSku", "FnSku", "SKU"])

expiry_col = find_column(
    df,
    ["ExpirationDate", "ExpiryDate"]
)

expiry_map_col = find_column(
    df,
    ["ExpirationDateQuantityMap"]
)

if qty_col is None:
    st.error("Quantity column not found.")
    st.stop()

df[qty_col] = pd.to_numeric(
    df[qty_col],
    errors="coerce"
).fillna(0)


def value(row, column):
    if column is None:
        return ""

    item = row[column]

    if pd.isna(item):
        return ""

    return str(item)


def product_name(row):
    name = value(row, product_col)

    if name:
        return name

    name = value(row, asin_col)

    return name if name else "Unknown Product"


def product_label(row):
    return (
        f"{product_name(row)} | "
        f"ASIN: {value(row, asin_col)} | "
        f"Location: {value(row, location_col)} | "
        f"Record: {row['_rowid_']}"
    )


# ==================================================
# 5. EXPIRY INFORMATION
# ==================================================

def extract_expiry(item):

    if pd.isna(item):
        return pd.NaT

    dates = re.findall(
        r"\d{4}-\d{2}-\d{2}",
        str(item)
    )

    if not dates:
        return pd.NaT

    parsed = pd.to_datetime(
        dates,
        errors="coerce"
    )

    return parsed.min()


if expiry_col:
    expiry_dates = pd.to_datetime(
        df[expiry_col],
        errors="coerce"
    )

elif expiry_map_col:
    expiry_dates = df[expiry_map_col].apply(
        extract_expiry
    )

else:
    expiry_dates = None


# ==================================================
# 6. TRANSACTION TABLE
# ==================================================

def create_transaction_table():

    with connect() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS app_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_date TEXT,
                transaction_type TEXT,
                product_name TEXT,
                asin TEXT,
                warehouse TEXT,
                location TEXT,
                quantity INTEGER,
                balance INTEGER
            )
        """)


create_transaction_table()


# ==================================================
# 7. STOCK UPDATE FUNCTION
# ==================================================

def update_stock(row, amount, transaction_type):

    amount = int(amount)

    if amount <= 0:
        raise ValueError("Quantity must be greater than zero.")

    row_id = int(row["_rowid_"])

    with connect() as con:

        current = con.execute(
            f'SELECT {quote(qty_col)} FROM "inventory" WHERE rowid=?',
            (row_id,)
        ).fetchone()

        if current is None:
            raise ValueError("Product not found.")

        old_quantity = int(current[0] or 0)

        if transaction_type == "STOCK_OUT":
            if amount > old_quantity:
                raise ValueError("Insufficient stock.")

            new_quantity = old_quantity - amount

        else:
            new_quantity = old_quantity + amount

        con.execute(
            f'UPDATE "inventory" SET {quote(qty_col)}=? WHERE rowid=?',
            (new_quantity, row_id)
        )

        con.execute("""
            INSERT INTO app_transactions
            (
                transaction_date,
                transaction_type,
                product_name,
                asin,
                warehouse,
                location,
                quantity,
                balance
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            transaction_type,
            product_name(row),
            value(row, asin_col),
            value(row, warehouse_col),
            value(row, location_col),
            amount,
            new_quantity
        ))

    return new_quantity


# ==================================================
# 8. SIDEBAR
# ==================================================

st.title("📦 Smart Warehouse Inventory Intelligence")

st.sidebar.success(
    "Logged in: " +
    st.session_state.get("login_username", "User")
)

st.sidebar.metric(
    "Total Inventory Records",
    f"{len(df):,}"
)

if st.sidebar.button("Logout"):
    st.session_state["authenticated"] = False
    st.session_state.pop("login_username", None)
    st.rerun()


# ==================================================
# 9. NAVIGATION
# ==================================================

pages = [
    "Inventory Overview",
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

page = st.sidebar.radio(
    "Select Dashboard",
    pages
)


# ==================================================
# 10. INVENTORY OVERVIEW
# ==================================================

if page == "Inventory Overview":

    st.header("📊 Inventory Overview")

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

        st.bar_chart(
            summary.set_index(warehouse_col)
        )

    st.subheader("Complete Inventory")

    show_table(
        df.drop(columns=["_rowid_"])
    )

    st.download_button(
        "Download Inventory",
        df.drop(columns=["_rowid_"]).to_csv(
            index=False
        ).encode("utf-8"),
        "warehouse_inventory.csv",
        "text/csv"
    )


# ==================================================
# 11. STOCK LEVEL & ZERO STOCK
# ==================================================

elif page == "Stock Level & Zero Stock":

    st.header("📦 Stock Level & Zero Stock")

    zero = df[df[qty_col] == 0].copy()

    low = df[
        (df[qty_col] > 0) &
        (df[qty_col] <= 5)
    ].copy()

    normal = df[df[qty_col] > 5].copy()

    a, b, c = st.columns(3)

    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Normal Stock", len(normal))

    st.subheader("Zero Stock Products")

    if zero.empty:
        st.success("No zero-stock products.")

    else:

        show_table(
            zero.drop(columns=["_rowid_"])
        )

        labels = [
            product_label(row)
            for _, row in zero.iterrows()
        ]

        selected = st.selectbox(
            "Select product for refill",
            labels
        )

        selected_row = zero.iloc[
            labels.index(selected)
        ]

        refill_qty = st.number_input(
            "Refill Quantity",
            min_value=1,
            step=1
        )

        if st.button("Refill Zero Stock"):

            try:
                new_qty = update_stock(
                    selected_row,
                    refill_qty,
                    "STOCK_IN"
                )

                st.success(
                    f"Stock refilled successfully. New quantity: {new_qty}"
                )

                st.rerun()

            except Exception as error:
                st.error(str(error))

    st.subheader("Low Stock Products")
    show_table(low.drop(columns=["_rowid_"]))

    st.subheader("Normal Stock Products")
    show_table(normal.drop(columns=["_rowid_"]))


# ==================================================
# 12. STOCK AGING
# ==================================================

elif page == "Stock Aging Analysis":

    st.header("⏳ Stock Aging Analysis")

    if age_col is None:

        st.warning("Stock age column not found.")

    else:

        result = df.copy()

        result["Stock Age"] = pd.to_numeric(
            result[age_col],
            errors="coerce"
        ).fillna(0)

        result["Age Category"] = pd.cut(
            result["Stock Age"],
            bins=[-1, 30, 60, 90, float("inf")],
            labels=[
                "0-30 Days",
                "31-60 Days",
                "61-90 Days",
                "Above 90 Days"
            ]
        )

        st.bar_chart(
            result["Age Category"].value_counts()
        )

        show_table(
            result.drop(columns=["_rowid_"])
        )


# ==================================================
# 13. EXPIRY RISK
# ==================================================

elif page == "Expiry Risk & Expiry Alert":

    st.header("⚠️ Expiry Risk & Expiry Alert")

    if expiry_dates is None:

        st.warning("Expiry information not available.")

    else:

        result = df.copy()

        result["Expiry Date"] = expiry_dates

        today = pd.Timestamp.today().normalize()

        result["Days To Expiry"] = (
            result["Expiry Date"] - today
        ).dt.days

        def expiry_status(days):

            if pd.isna(days):
                return "Unknown"

            if days < 0:
                return "Expired"

            if days <= 7:
                return "Critical"

            if days <= 30:
                return "Warning"

            return "Safe"

        result["Expiry Status"] = (
            result["Days To Expiry"].apply(expiry_status)
        )

        st.bar_chart(
            result["Expiry Status"].value_counts()
        )

        st.subheader("Expiry Product Details")

        show_table(
            result.drop(columns=["_rowid_"])
        )


# ==================================================
# 14. WAREHOUSE ANALYSIS
# ==================================================

elif page == "Warehouse Analysis":

    st.header("🏭 Warehouse Analysis")

    if warehouse_col is None:

        st.warning("Warehouse column not found.")

    else:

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

        st.bar_chart(
            result.set_index("Warehouse")["Total Quantity"]
        )


# ==================================================
# 15. WAREHOUSE SPACE OPTIMIZATION
# ==================================================

elif page == "Warehouse Space Optimization":

    st.header("📦 Warehouse Space Optimization")

    st.caption(
        "Warehouse location capacity and space utilization analysis."
    )

    try:

        with connect() as con:

            tables = pd.read_sql_query(
                "SELECT name FROM sqlite_master WHERE type='table'",
                con
            )["name"].tolist()

            if "bin_capacity" not in tables:

                st.warning("Bin capacity table not found.")

            else:

                capacity = pd.read_sql_query(
                    'SELECT * FROM "bin_capacity"',
                    con
                )

                capacity_location = find_column(
                    capacity,
                    [
                        "location_id",
                        "LocationId",
                        "Location_ID",
                        "Location"
                    ]
                )

                capacity_max = find_column(
                    capacity,
                    [
                        "max_capacity",
                        "MaxCapacity",
                        "Capacity",
                        "Max_Capacity"
                    ]
                )

                if capacity_location is None or capacity_max is None:

                    st.warning(
                        "Location or capacity column not found in bin_capacity."
                    )

                    show_table(capacity.head(100))

                elif location_col is None:

                    st.warning(
                        "Inventory location column not found."
                    )

                else:

                    capacity_view = capacity[
                        [capacity_location, capacity_max]
                    ].copy()

                    capacity_view.columns = [
                        "Location_ID",
                        "Max_Capacity"
                    ]

                    capacity_view["Location_ID"] = (
                        capacity_view["Location_ID"].astype(str)
                    )

                    capacity_view["Max_Capacity"] = pd.to_numeric(
                        capacity_view["Max_Capacity"],
                        errors="coerce"
                    ).fillna(0)

                    stock = (
                        df.groupby(location_col, dropna=False)[qty_col]
                        .sum()
                        .reset_index()
                    )

                    stock.columns = [
                        "Location_ID",
                        "Used_Quantity"
                    ]

                    stock["Location_ID"] = (
                        stock["Location_ID"].astype(str)
                    )

                    result = capacity_view.merge(
                        stock,
                        on="Location_ID",
                        how="left"
                    )

                    result["Used_Quantity"] = (
                        result["Used_Quantity"].fillna(0)
                    )

                    result["Available_Space"] = (
                        result["Max_Capacity"] -
                        result["Used_Quantity"]
                    )

                    result["Utilization_Percent"] = result.apply(
                        lambda row: (
                            row["Used_Quantity"] /
                            row["Max_Capacity"] * 100
                        ) if row["Max_Capacity"] > 0 else 0,
                        axis=1
                    )

                    def space_status(row):

                        if row["Max_Capacity"] <= 0:
                            return "Capacity Missing"

                        if row["Used_Quantity"] <= 0:
                            return "Empty"

                        if row["Utilization_Percent"] >= 100:
                            return "Overloaded"

                        if row["Utilization_Percent"] >= 95:
                            return "Critical"

                        if row["Utilization_Percent"] >= 80:
                            return "Warning"

                        return "Available"

                    result["Space_Status"] = result.apply(
                        space_status,
                        axis=1
                    )

                    a, b, c, d = st.columns(4)

                    a.metric(
                        "Total Locations",
                        len(result)
                    )

                    b.metric(
                        "Empty Locations",
                        int((result["Space_Status"] == "Empty").sum())
                    )

                    c.metric(
                        "Warning Locations",
                        int((result["Space_Status"] == "Warning").sum())
                    )

                    d.metric(
                        "Overloaded Locations",
                        int((result["Space_Status"] == "Overloaded").sum())
                    )

                    valid = result[
                        result["Max_Capacity"] > 0
                    ]

                    if not valid.empty:

                        total_capacity = valid["Max_Capacity"].sum()

                        if total_capacity > 0:

                            overall = (
                                valid["Used_Quantity"].sum() /
                                total_capacity
                            ) * 100

                        else:
                            overall = 0

                    else:
                        overall = 0

                    st.metric(
                        "Overall Space Utilization",
                        f"{overall   
                
        


                    



                   
 
            
