import streamlit as st
import pandas as pd
import sqlite3
import re
import hmac
from pathlib import Path
from datetime import datetime

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


# ---------------- LOGIN ----------------

def check_login_settings():
    try:
        username = st.secrets["login"]["username"]
        password = st.secrets["login"]["password"]
        if not username or not password:
            raise ValueError("Empty login details")
        return str(username), str(password)
    except Exception:
        st.error("Login settings are missing.")
        st.info("""
Add this in Streamlit Cloud → Settings → Secrets:

[login]
username = "warehouse"
password = "YOUR_OWN_PASSWORD"

Replace the example password with your own password.
""")
        st.stop()


def login_screen():
    saved_username, saved_password = check_login_settings()

    if st.session_state.get("authenticated", False):
        return

    st.markdown("""
    <div style="text-align:center;padding:35px 10px;">
        <div style="font-size:52px;">📦</div>
        <h1>Smart Warehouse</h1>
        <p>Inventory Intelligence & Risk Analysis</p>
    </div>
    """, unsafe_allow_html=True)

    left, center, right = st.columns([1, 1.2, 1])

    with center:
        with st.form("warehouse_login_form"):
            st.subheader("Login")
            entered_username = st.text_input("Username")
            entered_password = st.text_input(
                "Password", type="password"
            )
            submitted = st.form_submit_button(
                "Login", use_container_width=True
            )

        if submitted:
            user_ok = hmac.compare_digest(
                entered_username, saved_username
            )
            pass_ok = hmac.compare_digest(
                entered_password, saved_password
            )

            if user_ok and pass_ok:
                st.session_state["authenticated"] = True
                st.session_state["login_username"] = entered_username
                st.rerun()
            else:
                st.error("Incorrect username or password.")

    st.stop()


login_screen()


# ---------------- DATABASE HELPERS ----------------

def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def connect():
    if not DB_PATH.exists():
        st.error(f"Database file not found: {DB_PATH.name}")
        st.stop()
    return sqlite3.connect(str(DB_PATH), timeout=30)


def get_table(con):
    tables = pd.read_sql_query(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%'",
        con
    )["name"].tolist()

    if "inventory" in tables:
        return "inventory"

    if not tables:
        raise ValueError("No tables found.")

    return max(
        tables,
        key=lambda name: con.execute(
            f"SELECT COUNT(*) FROM {quote(name)}"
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


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def find_column(data, names):
    lookup = {clean_name(col): col for col in data.columns}

    for name in names:
        key = clean_name(name)
        if key in lookup:
            return lookup[key]

    for name in names:
        key = clean_name(name)
        for actual, original in lookup.items():
            if key and key in actual:
                return original

    return None


def value(row, column):
    if column is None:
        return ""
    item = row[column]
    return "" if pd.isna(item) else str(item)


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


def show_table(data):
    st.dataframe(
        data,
        use_container_width=True,
        hide_index=True
    )


# ---------------- LOAD INVENTORY ----------------

try:
    df, inventory_table = load_data()
except Exception as error:
    st.error(f"Database error: {error}")
    st.stop()


qty_col = find_column(df, ["Quantity", "Qty"])
product_col = find_column(
    df, ["ProductTitle", "Product Title", "Product"]
)
asin_col = find_column(df, ["ASIN"])
warehouse_col = find_column(
    df, ["WarehouseId", "Warehouse"]
)
location_col = find_column(
    df, ["LocationId", "Location"]
)
age_col = find_column(df, ["AgeInDays", "Age"])
sku_col = find_column(df, ["FcSku", "FnSku", "SKU"])
expiry_col = find_column(
    df, ["Earliest_Expiry", "ExpiryDate", "ExpirationDate"]
)
expiry_map_col = find_column(
    df, ["ExpirationDateQuantityMap"]
)

if qty_col is None:
    st.error("Quantity column not found.")
    st.stop()

df[qty_col] = pd.to_numeric(
    df[qty_col], errors="coerce"
).fillna(0)


def product_name(row):
    if product_col and pd.notna(row[product_col]):
        name = str(row[product_col]).strip()
        if name and name.lower() != "nan":
            return name
    return value(row, asin_col) or "Unknown Product"


def expiry_from_map(item):
    if pd.isna(item):
        return pd.NaT

    dates = re.findall(r"\d{4}-\d{2}-\d{2}", str(item))

    if not dates:
        return pd.NaT

    parsed = pd.to_datetime(dates, errors="coerce")
    return parsed.min()


if expiry_col:
    expiry_dates = pd.to_datetime(
        df[expiry_col], errors="coerce"
    )
elif expiry_map_col:
    expiry_dates = df[expiry_map_col].apply(expiry_from_map)
else:
    expiry_dates = None


def product_label(row):
    return (
        f"{product_name(row)} | "
        f"ASIN: {value(row, asin_col)} | "
        f"Warehouse: {value(row, warehouse_col)} | "
        f"Location: {value(row, location_col)} | "
        f"Record: {int(row['_rowid_'])}"
    )


# ---------------- STOCK UPDATE ----------------

def update_stock(row, amount, transaction_type):
    amount = int(amount)

    if amount <= 0:
        raise ValueError("Quantity must be greater than zero.")

    rowid = int(row["_rowid_"])

    with connect() as con:
        ensure_transactions(con)

        current = con.execute(
            f"SELECT {quote(qty_col)} "
            f"FROM {quote(inventory_table)} WHERE rowid=?",
            (rowid,)
        ).fetchone()

        if current is None:
            raise ValueError("Product record not found.")

        available = int(current[0] or 0)

        if transaction_type == "STOCK_OUT" and amount > available:
            raise ValueError(
                f"Insufficient stock. Available: {available}"
            )

        if transaction_type == "STOCK_IN":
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
            (timestamp, tx_type, warehouse_id,
             location_id, asin, quantity)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            transaction_type,
            value(row, warehouse_col),
            value(row, location_col),
            value(row, asin_col),
            amount
        ))

    return new_quantity


# ---------------- SIDEBAR ----------------

st.title("📦 Smart Warehouse Inventory Intelligence")

st.sidebar.success(
    f"Logged in: {st.session_state.get('login_username', 'User')}"
)

st.sidebar.metric("Total Records", f"{len(df):,}")
st.sidebar.caption(f"Database: {DB_PATH.name}")

if st.sidebar.button("Logout", use_container_width=True):
    st.session_state["authenticated"] = False
    st.session_state.pop("login_username", None)
    st.rerun()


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


# ---------------- 1. INVENTORY OVERVIEW ----------------

if page == "Inventory Overview & Complete Inventory":

    st.header("Inventory Overview & Complete Inventory")

    tab1, tab2 = st.tabs([
        "Overview",
        "Complete Inventory"
    ])

    with tab1:
        a, b, c, d = st.columns(4)

        a.metric("Total Records", f"{len(df):,}")
        b.metric(
            "Total Quantity",
            f"{int(df[qty_col].sum()):,}"
        )
        c.metric(
            "Zero Stock Records",
            int((df[qty_col] == 0).sum())
        )
        d.metric(
            "Average Quantity",
            f"{df[qty_col].mean():.2f}"
        )

        if warehouse_col:
            summary = (
                df.groupby(
                    warehouse_col, dropna=False
                )[qty_col]
                .sum()
                .reset_index()
                .rename(columns={
                    qty_col: "Total Quantity"
                })
            )

            st.subheader("Warehouse Stock Summary")
            show_table(summary)
            st.bar_chart(summary.set_index(warehouse_col))

        st.subheader("Recent Inventory Records")
        show_table(df.drop(columns=["_rowid_"]).head(100))

    with tab2:
        st.subheader("Complete Inventory Records")

        complete = df.drop(columns=["_rowid_"])
        show_table(complete)

        st.download_button(
            "Download Complete Inventory CSV",
            complete.to_csv(index=False).encode("utf-8"),
            "warehouse_inventory.csv",
            "text/csv"
        )


# ---------------- 2. STOCK LEVEL AND ZERO STOCK ----------------

elif page == "Stock Level & Zero Stock":

    st.header("Stock Level Analysis & Zero Stock Products")

    zero = df[df[qty_col] == 0].copy()
    low = df[
        (df[qty_col] > 0) & (df[qty_col] <= 5)
    ].copy()
    normal = df[df[qty_col] > 5].copy()

    a, b, c = st.columns(3)

    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock (1-5)", len(low))
    c.metric("Normal Stock (>5)", len(normal))

    summary = pd.DataFrame({
        "Category": [
            "Zero Stock",
            "Low Stock",
            "Normal Stock"
        ],
        "Records": [
            len(zero),
            len(low),
            len(normal)
        ]
    })

    st.bar_chart(summary.set_index("Category"))

    tab1, tab2, tab3 = st.tabs([
        "Zero Stock Products",
        "Low Stock",
        "Normal Stock"
    ])

    zero_columns = [
        col for col in [
            product_col,
            asin_col,
            sku_col,
            warehouse_col,
            location_col,
            qty_col
        ] if col is not None
    ]

    with tab1:
        st.subheader("Zero Stock Products")
        st.write("Products currently having quantity zero.")

        show_table(zero[zero_columns].drop_duplicates())

        if not zero.empty:
            labels = [
                product_label(row)
                for _, row in zero.iterrows()
            ]

            selected = st.selectbox(
                "Select product to refill",
                labels
            )

            selected_row = zero.iloc[labels.index(selected)]

            refill_qty = st.number_input(
                "Refill quantity",
                min_value=1,
                step=1,
                key="zero_refill_quantity"
            )

            if st.button("Refill Stock", type="primary"):
                try:
                    new_qty = update_stock(
                        selected_row,
                        refill_qty,
                        "STOCK_IN"
                    )
                    st.success(
                        f"Stock refill successful. New quantity: {new_qty}"
                    )
                    st.rerun()
                except Exception as error:
                    st.error(str(error))
        else:
            st.success("No zero-stock products found.")

    with tab2:
        st.subheader("Low Stock Products")
        show_table(low.drop(columns=["_rowid_"]))

    with tab3:
        st.subheader("Normal Stock Products")
        show_table(normal.drop(columns=["_rowid_"]))


# ---------------- 3. STOCK AGING ----------------

elif page == "Stock Aging Analysis":

    st.header("Stock Aging Analysis")

    if age_col:
        age = pd.to_numeric(
            df[age_col], errors="coerce"
        ).fillna(0)

        result = df.copy()
        result["Stock Age Days"] = age

        result["Age Category"] = pd.cut(
            age,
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


# ---------------- 4. EXPIRY RISK AND ALERT ----------------

elif page == "Expiry Risk & Expiry Alert":

    st.header("Expiry Risk Analysis & Product-wise Expiry Alert")

    if expiry_dates is None:
        st.warning("Expiry date information not found.")

    else:
        days = (
            expiry_dates - pd.Timestamp.today().normalize()
        ).dt.days

        result = df.copy()
        result["Expiry_Date"] = expiry_dates.dt.strftime("%Y-%m-%d")
        result["Days_To_Expiry"] = days

        def expiry_status(day_count):
            if pd.isna(day_count):
                return "Unknown"
            if day_count < 0:
                return "Expired"
            if day_count <= 7:
                return "Critical"
            if day_count <= 30:
                return "Warning"
            return "Safe"

        result["Expiry_Status"] = days.apply(expiry_status)

        expired_count = int((days < 0).sum())
        critical_count = int(
            ((days >= 0) & (days <= 7)).sum()
        )
        warning_count = int(
            ((days > 7) & (days <= 30)).sum()
        )
        safe_count = int((days > 30).sum())
        unknown_count = int(days.isna().sum())

        a, b, c, d, e = st.columns(5)

        a.metric("Expired", expired_count)
        b.metric("Critical (0-7 days)", critical_count)
        c.metric("Warning (8-30 days)", warning_count)
        d.metric("Safe", safe_count)
        e.metric("Unknown Date", unknown_count)

        st.caption(
            "Red = expired/critical | Yellow = warning | "
            "Green = safe | Grey = unknown"
        )

        display_columns = [
            col for col in [
                product_col,
                asin_col,
                warehouse_col,
                location_col,
                qty_col,
                "Expiry_Date",
                "Days_To_Expiry",
                "Expiry_Status"
            ]
            if col is not None and col in result.columns
        ]

        def expiry_colour(row):
            status = str(row.get("Expiry_Status", "Unknown"))

            if status in ["Expired", "Critical"]:
                colour = "background-color: #ff9999; color: #111111"
            elif status == "Warning":
                colour = "background-color: #ffe066; color: #111111"
            elif status == "Safe":
                colour = "background-color: #b7e4c7; color: #111111"
            else:
                colour = "background-color: #dddddd; color: #111111"

            return pd.Series(
                [colour] * len(row),
                index=row.index
            )

        st.subheader("Product-wise Expiry Details")

        try:
            styled = result[display_columns].style.apply(
                expiry_colour, axis=1
            )
            st.dataframe(
                styled,
                use_container_width=True,
                hide_index=True
            )
        except Exception:
            st.info("Showing expiry table without colours.")
            show_table(result[display_columns])

        st.subheader("Expiry Risk Summary")

        risk_summary = pd.DataFrame({
            "Expiry Status": [
                "Expired",
                "Critical",
                "Warning",
                "Safe",
                "Unknown"
            ],
            "Product Records": [
                expired_count,
                critical_count,
                warning_count,
                safe_count,
                unknown_count
            ]
        })

        st.bar_chart(risk_summary.set_index("Expiry Status"))


# ---------------- 5. WAREHOUSE ANALYSIS ----------------

elif page == "Warehouse Analysis":

    st.header("Warehouse Analysis")

    if warehouse_col:
        result = (
            df.groupby(
                warehouse_col, dropna=False
            )[qty_col]
            .agg(["count", "sum", "mean"])
            .reset_index()
            .rename(columns={
                "count": "Product Records",
                "sum": "Total Quantity",
                "mean": "Average Quantity"
            })
        )

        show_table(result)
        st.bar_chart(
            result.set_index(warehouse_col)["Total Quantity"]
        )
    else:
        st.warning("Warehouse column not found.")


# ---------------- 6. WAREHOUSE SPACE OPTIMIZATION ----------------

elif page == "Warehouse Space Optimization":

    st.header("Warehouse Space Optimization")

    st.caption(
        "Storage bin capacity monitoring using the bin_capacity table."
    )

    try:
        with connect() as con:
            capacity = pd.read_sql_query(
                "SELECT location_id, max_capacity FROM bin_capacity",
                con
            )

        if capacity.empty:
            st.warning("Bin capacity table is empty.")

        elif location_col is None:
            st.warning("Location ID column not found.")

        else:
            capacity["max_capacity"] = pd.to_numeric(
                capacity["max_capacity"],
                errors="coerce"
            ).fillna(0)

            inventory_by_bin = (
                df.dropna(subset=[location_col])
                .groupby(location_col, dropna=False)[qty_col]
                .sum()
                .reset_index()
                .rename(columns={
                    location_col: "location_id",
                    qty_col: "used_quantity"
                })
            )

            space = capacity.merge(
                inventory_by_bin,
                on="location_id",
                how="left"
            )

            space["used_quantity"] = pd.to_numeric(
                space["used_quantity"],
                errors="coerce"
            ).fillna(0)

            space["available_space"] = (
                space["max_capacity"] - space["used_quantity"]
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
