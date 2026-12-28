import streamlit as st
import pandas as pd
import sqlite3
import re
import hmac
from pathlib import Path
from datetime import datetime

# =====================================================
# 1. APP SETTINGS
# =====================================================

st.set_page_config(
    page_title="Smart Warehouse Intelligence",
    page_icon="📦",
    layout="wide"
)

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "warehouse (3) (3).db"


# =====================================================
# 2. DATABASE FUNCTIONS
# =====================================================

def connect():
    if not DB_PATH.exists():
        st.error("Database file not found. Check database filename.")
        st.stop()

    return sqlite3.connect(str(DB_PATH), timeout=30)


def clean_name(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def find_column(data, names):
    lookup = {
        clean_name(col): col
        for col in data.columns
    }

    for name in names:
        key = clean_name(name)
        if key in lookup:
            return lookup[key]

    for name in names:
        key = clean_name(name)
        for actual, original in lookup.items():
            if key and actual.startswith(key):
                return original

    return None


def show_table(data):
    st.dataframe(
        data,
        use_container_width=True,
        hide_index=True
    )


def safe_text(value):
    if pd.isna(value):
        return ""
    return str(value)


# =====================================================
# 3. LOGIN
# =====================================================

def login():

    if st.session_state.get("authenticated", False):
        return

    st.title("📦 Smart Warehouse Intelligence")
    st.subheader("User Login")

    try:
        correct_user = str(st.secrets["login"]["username"])
        correct_password = str(st.secrets["login"]["password"])

    except Exception:
        st.error("Login details missing. Configure Streamlit Secrets.")
        st.stop()

    with st.form("login_form"):

        username = st.text_input("Username")
        password = st.text_input(
            "Password",
            type="password"
        )

        submitted = st.form_submit_button("Login")

    if submitted:

        user_ok = hmac.compare_digest(
            username,
            correct_user
        )

        password_ok = hmac.compare_digest(
            password,
            correct_password
        )

        if user_ok and password_ok:

            st.session_state["authenticated"] = True
            st.session_state["login_username"] = username
            st.rerun()

        else:
            st.error("Invalid username or password.")

    st.stop()


login()


# =====================================================
# 4. LOAD DATABASE
# =====================================================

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

    st.error(f"Database Error: {error}")
    st.stop()


# =====================================================
# 5. COLUMN DETECTION
# =====================================================

qty_col = find_column(
    df,
    ["Quantity", "Qty"]
)

product_col = find_column(
    df,
    ["ProductTitle", "Product"]
)

warehouse_col = find_column(
    df,
    ["WarehouseId", "Warehouse"]
)

location_col = find_column(
    df,
    ["LocationId", "Location"]
)

asin_col = find_column(
    df,
    ["ASIN"]
)

sku_col = find_column(
    df,
    ["FcSku", "FnSku", "SKU"]
)

age_col = find_column(
    df,
    ["AgeInDays", "Age"]
)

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


# =====================================================
# 6. PRODUCT FUNCTIONS
# =====================================================

def get_value(row, column):

    if column is None:
        return ""

    return safe_text(row.get(column, ""))


def get_product_name(row):

    name = get_value(row, product_col)

    if name:
        return name

    name = get_value(row, asin_col)

    if name:
        return name

    if sku_col is not None:
        name = get_value(row, sku_col)

        if name:
            return name

    return "Unknown Product"


def get_product_label(row):

    return (
        get_product_name(row)
        + " | ASIN: "
        + get_value(row, asin_col)
        + " | Location: "
        + get_value(row, location_col)
        + " | Record: "
        + str(row["_rowid_"])
    )


# =====================================================
# 7. EXPIRY DATE FUNCTIONS
# =====================================================

def extract_expiry(value):

    if pd.isna(value):
        return pd.NaT

    text_value = str(value)

    patterns = [
        r"\d{4}-\d{2}-\d{2}",
        r"\d{2}/\d{2}/\d{4}",
        r"\d{4}/\d{2}/\d{2}"
    ]

    found_dates = []

    for pattern in patterns:

        matches = re.findall(
            pattern,
            text_value
        )

        for item in matches:

            parsed = pd.to_datetime(
                item,
                errors="coerce"
            )

            if not pd.isna(parsed):
                found_dates.append(parsed)

    if not found_dates:
        return pd.NaT

    return min(found_dates)


if expiry_col is not None:

    expiry_dates = pd.to_datetime(
        df[expiry_col],
        errors="coerce"
    )

elif expiry_map_col is not None:

    expiry_dates = df[expiry_map_col].apply(
        extract_expiry
    )

else:

    expiry_dates = None


# =====================================================
# 8. TRANSACTION TABLE
# =====================================================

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


# =====================================================
# 9. STOCK UPDATE FUNCTION
# =====================================================

def update_stock(row, amount, transaction_type):

    amount = int(amount)

    if amount <= 0:
        raise ValueError("Quantity must be greater than zero.")

    row_id = int(row["_rowid_"])

    with connect() as con:

        current = con.execute(
            f'SELECT "{qty_col}" FROM "inventory" WHERE rowid=?',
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
            f'UPDATE "inventory" SET "{qty_col}"=? WHERE rowid=?',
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
            get_product_name(row),
            get_value(row, asin_col),
            get_value(row, warehouse_col),
            get_value(row, location_col),
            amount,
            new_quantity
        ))

    return new_quantity


# =====================================================
# 10. SIDEBAR
# =====================================================

st.title("📦 Smart Warehouse Inventory Intelligence")

st.sidebar.success(
    "Logged in: "
    + st.session_state.get("login_username", "User")
)

st.sidebar.metric(
    "Inventory Records",
    f"{len(df):,}"
)

if st.sidebar.button("Logout"):

    st.session_state["authenticated"] = False
    st.session_state.pop("login_username", None)
    st.rerun()


# =====================================================
# 11. NAVIGATION
# =====================================================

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


# =====================================================
# 12. INVENTORY OVERVIEW
# =====================================================

if page == "Inventory Overview":

    st.header("📊 Inventory Overview")

    a, b, c, d = st.columns(4)

    a.metric(
        "Total Records",
        f"{len(df):,}"
    )

    b.metric(
        "Total Quantity",
        f"{int(df[qty_col].sum()):,}"
    )

    c.metric(
        "Zero Stock",
        int((df[qty_col] == 0).sum())
    )

    d.metric(
        "Average Quantity",
        f"{df[qty_col].mean():.2f}"
    )

    if warehouse_col is not None:

        summary = (
            df.groupby(
                warehouse_col,
                dropna=False
            )[qty_col]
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
        df.drop(columns=["_rowid_"])
        .to_csv(index=False)
        .encode("utf-8"),
        "warehouse_inventory.csv",
        "text/csv"
    )


# =====================================================
# 13. STOCK LEVEL AND ZERO STOCK
# =====================================================

elif page == "Stock Level & Zero Stock":

    st.header("📦 Stock Level & Zero Stock")

    zero = df[df[qty_col] == 0].copy()

    low = df[
        (df[qty_col] > 0)
        & (df[qty_col] <= 5)
    ].copy()

    normal = df[df[qty_col] > 5].copy()

    a, b, c = st.columns(3)

    a.metric("Zero Stock", len(zero))
    b.metric("Low Stock", len(low))
    c.metric("Normal Stock", len(normal))

    st.subheader("Zero Stock Products")

    if zero.empty:

        st.success("No zero stock products.")

    else:

        show_table(
            zero.drop(columns=["_rowid_"])
        )

        labels = [
            get_product_label(row)
            for _, row in zero.iterrows()
        ]

        selected = st.selectbox(
            "Select Product for Refill",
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
                    f"Refill successful. New quantity: {new_qty}"
                )

                st.rerun()

            except Exception as error:
                st.error(str(error))

    st.subheader("Low Stock Products")
    show_table(low.drop(columns=["_rowid_"]))

    st.subheader("Normal Stock Products")
    show_table(normal.drop(columns=["_rowid_"]))


# =====================================================
# 14. STOCK AGING ANALYSIS
# =====================================================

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
            bins=[
                -1,
                30,
                60,
                90,
                float("inf")
            ],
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


# =====================================================
# 15. EXPIRY RISK AND COLOUR ALERT
# =====================================================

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
            result["Days To Expiry"].apply(
                expiry_status
            )
        )

        a, b, c, d = st.columns(4)

        a.metric(
            "Expired",
            int(
                (result["Expiry Status"] == "Expired").sum()
            )
        )

        b.metric(
            "Critical",
            int(
                (result["Expiry Status"] == "Critical").sum()
            )
        )

        c.metric(
            "Warning",
            int(
                (result["Expiry Status"] == "Warning").sum()
            )
        )

        d.metric(
            "Safe",
            int(
                (result["Expiry Status"] == "Safe").sum()
            )
        )

        st.subheader("Expiry Status Chart")

        st.bar_chart(
            result["Expiry Status"].value_counts()
        )

        def expiry_colour(row):

            status = row["Expiry Status"]

            if status == "Expired":
                colour = "background-color: #ff9999"

            elif status == "Critical":
                colour = "background-color: #ffb366"

            elif status == "Warning":
                colour = "background-color: #fff2a8"

            elif status == "Safe":
                colour = "background-color: #b7e4c7"

            else:
                colour = ""

            return [colour] * len(row)

        st.subheader("Product-wise Expiry Alert")

        st.caption(
            "🔴 Expired | 🟠 Critical | 🟡 Warning | 🟢 Safe"
        )

        display = result.drop(
            columns=["_rowid_"]
        )

        st.dataframe(
            display.style.apply(
                expiry_colour,
                axis=1
            ),
            use_container_width=True,
            hide_index=True
        )

        st.download_button(
            "Download Expiry Report",
            display.to_csv(index=False).encode("utf-8"),
            "expiry_report.csv",
            "text/csv"
        )


# =====================================================
# 16. WAREHOUSE ANALYSIS
# =====================================================

elif page == "Warehouse Analysis":

    st.header("🏭 Warehouse Analysis")

    if warehouse_col is None:

        st.warning("Warehouse column not found.")

    else:

        result = (
            df.groupby(
                warehouse_col,
                dropna=False
            )[qty_col]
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
            result.set_index("Warehouse")[
                "Total Quantity"
            ]
        )


# =====================================================
# 17. WAREHOUSE SPACE OPTIMIZATION
# =====================================================
def space_status(row):
                        if row["Max_Capacity"] <= 0:
                            return "Capacity Missing"
                        elif row["Used_Quantity"] <= 0:
                            return "Empty"
                        elif row["Utilization_Percent"] >= 100:
                            return "Overloaded"
                        elif row["Utilization_Percent"] >= 95:
                            return "Critical"
                        elif row["Utilization_Percent"] >= 80:
                            return "Nearly Full"
                        else:
                            return "Available"

                    result["Space_Status"] = result.apply(
                        space_status,
                        axis=1
                    )

                    a, b, c, d = st.columns(4)

                    a.metric("Total Locations", len(result))
                    b.metric(
                        "Total Capacity",
                        int(result["Max_Capacity"].sum())
                    )
                    c.metric(
                        "Used Space",
                        int(result["Used_Quantity"].sum())
                    )
                    d.metric(
                        "Available Space",
                        int(result["Available_Space"].clip(lower=0).sum())
                    )

                    st.subheader("Location-wise Space Utilization")

                    def colour_space(row):
                        status = row["Space_Status"]
                        if status == "Overloaded":
                            colour = "background-color: #ff9999"
                        elif status == "Critical":
                            colour = "background-color: #ffb366"
                        elif status == "Nearly Full":
                            colour = "background-color: #ffe066"
                        elif status in ["Available", "Empty"]:
                            colour = "background-color: #b7e4c7"
                        else:
                            colour = ""
                        return [colour] * len(row)

                    st.dataframe(
                        result.style.apply(colour_space, axis=1),
                        use_container_width=True,
                        hide_index=True
                    )

                    st.subheader("Space Utilization Chart")

                    chart_data = result[
                        ["Location_ID", "Utilization_Percent"]
                    ].set_index("Location_ID")

                    st.bar_chart(chart_data)

                    st.subheader("Locations Needing Space Review")

                    risk = result[
                        result["Space_Status"].isin(
                            ["Overloaded", "Critical", "Nearly Full"]
                        )
                    ]

                    if risk.empty:
                        st.success("No high-risk locations found.")
                    else:
                        st.warning(
                            f"{len(risk)} locations need space review."
                        )
                        st.dataframe(
                            risk,
                            use_container_width=True,
                            hide_index=True
                        )

                    st.download_button(
                        "Download Space Optimization Report",
                        result.to_csv(index=False).encode("utf-8"),
                        "warehouse_space_optimization.csv",
                        "text/csv"
                    )

    except Exception as error:
        st.error(f"Warehouse Space Optimization Error: {error}")

        

           
       

    

       

               
                        

                    

                
            
                    
                       

                        


                    



                   
 
            
