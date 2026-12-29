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

def quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def connect():
    if not DB_PATH.exists():
        st.error("Database file not found: " + DB_PATH.name)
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
            if key and key in actual:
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


def get_value(row, column):
    if column is None:
        return ""
    return safe_text(row.get(column, ""))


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
            """
            SELECT name
            FROM sqlite_master
            WHERE type='table'
            AND name NOT LIKE 'sqlite_%'
            """,
            con
        )["name"].tolist()

        if "inventory" not in tables:
            st.error("Inventory table not found in database.")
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

qty_col = find_column(df, ["Quantity", "Qty"])

product_col = find_column(
    df,
    ["ProductTitle", "Product Title", "Product"]
)

warehouse_col = find_column(
    df,
    ["WarehouseId", "Warehouse"]
)

location_col = find_column(
    df,
    ["LocationId", "Location"]
)

asin_col = find_column(df, ["ASIN"])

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
    ["ExpirationDate", "ExpiryDate", "Earliest_Expiry"]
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

def get_product_name(row):

    name = get_value(row, product_col).strip()

    if name and name.lower() != "nan":
        return name

    name = get_value(row, asin_col).strip()

    if name:
        return name

    name = get_value(row, sku_col).strip()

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

    patterns = [
        r"\d{4}-\d{2}-\d{2}",
        r"\d{2}/\d{2}/\d{4}",
        r"\d{4}/\d{2}/\d{2}"
    ]

    found_dates = []

    for pattern in patterns:

        matches = re.findall(pattern, str(value))

        for item in matches:

            parsed = pd.to_datetime(
                item,
                errors="coerce",
                dayfirst=True
            )

            if not pd.isna(parsed):
                found_dates.append(parsed)

    if not found_dates:
        return pd.NaT

    return min(found_dates)


if expiry_col is not None:

    expiry_dates = pd.to_datetime(
        df[expiry_col],
        errors="coerce",
        dayfirst=True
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

    a.metric("Total Records", f"{len(df):,}")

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

        zero_columns = [
            col for col in [
                product_col,
                asin_col,
                sku_col,
                warehouse_col,
                location_col,
                qty_col
            ]
            if col is not None
        ]

        show_table(
            zero[zero_columns]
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
            step=1,
            key="refill_qty"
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
        )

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
        st.warning("Expiry date information is not available.")

    else:
        try:
            result = df.copy()

            # Convert expiry dates safely
            result["Expiry Date"] = pd.to_datetime(
                expiry_dates,
                errors="coerce"
            )

            # Calculate days to expiry
            today = pd.Timestamp.today().normalize()

            result["Days To Expiry"] = (
                result["Expiry Date"] - today
            ).dt.days

            # Expiry status
            def get_expiry_status(days):

                if pd.isna(days):
                    return "Unknown"

                elif days < 0:
                    return "Expired"

                elif days <= 7:
                    return "Critical"

                elif days <= 30:
                    return "Warning"

                else:
                    return "Safe"

            result["Expiry Status"] = (
                result["Days To Expiry"].apply(get_expiry_status)
            )

            # Product name
            if product_col and product_col in result.columns:
                result["Product Name"] = (
                    result[product_col]
                    .fillna("Unknown Product")
                    .astype(str)
                )
            else:
                result["Product Name"] = "Unknown Product"

            # Summary counts
            expired_count = int(
                (result["Expiry Status"] == "Expired").sum()
            )

            critical_count = int(
                (result["Expiry Status"] == "Critical").sum()
            )

            warning_count = int(
                (result["Expiry Status"] == "Warning").sum()
            )

            safe_count = int(
                (result["Expiry Status"] == "Safe").sum()
            )

            unknown_count = int(
                (result["Expiry Status"] == "Unknown").sum()
            )

            # Summary metrics
            col1, col2, col3, col4, col5 = st.columns(5)

            col1.metric("Expired", expired_count)
            col2.metric("Critical", critical_count)
            col3.metric("Warning", warning_count)
            col4.metric("Safe", safe_count)
            col5.metric("Unknown", unknown_count)

            st.caption(
                "🔴 Red = Expired / Critical | "
                "🟡 Yellow = Warning | "
                "🟢 Green = Safe | "
                "⚪ Grey = Unknown"
            )

            # Display columns
            display_columns = [
                "Product Name"
            ]

            for column in [
                asin_col,
                warehouse_col,
                location_col,
                qty_col
            ]:
                if column and column in result.columns:
                    if column not in display_columns:
                        display_columns.append(column)

            display_columns.extend([
                "Expiry Date",
                "Days To Expiry",
                "Expiry Status"
            ])

            display = result[display_columns].copy()

            # Sort by expiry risk
            status_order = {
                "Expired": 0,
                "Critical": 1,
                "Warning": 2,
                "Safe": 3,
                "Unknown": 4
            }

            display["_sort_order"] = (
                display["Expiry Status"].map(status_order)
            )

            display = display.sort_values(
                ["_sort_order", "Days To Expiry"],
                na_position="last"
            )

            display = display.drop(
                columns=["_sort_order"]
            )

            # Colour function
            def expiry_colour(row):

                status = str(row["Expiry Status"])

                if status in ["Expired", "Critical"]:
                    colour = (
                        "background-color: #ff9999; "
                        "color: #111111;"
                    )

                elif status == "Warning":
                    colour = (
                        "background-color: #ffe066; "
                        "color: #111111;"
                    )

                elif status == "Safe":
                    colour = (
                        "background-color: #b7e4c7; "
                        "color: #111111;"
                    )

                else:
                    colour = (
                        "background-color: #dddddd; "
                        "color: #111111;"
                    )

                return pd.Series(
                    [colour] * len(row),
                    index=row.index
                )

            # Product-wise expiry alert
            st.subheader("Product-wise Expiry Alert")

            # Style only limited rows to avoid Styler size errors
            styled_display = display.head(100).style.apply(
                expiry_colour,
                axis=1
            )

            try:
                st.dataframe(
                    styled_display,
                    use_container_width=True,
                    hide_index=True
                )

            except Exception:
                st.warning(
                    "Colour display is unavailable. "
                    "Showing the expiry details without styling."
                )

                st.dataframe(
                    display.head(100),
                    use_container_width=True,
                    hide_index=True
                )

            st.info(
                f"Showing first {min(100, len(display)):,} records "
                f"with colour highlighting. Total records: {len(display):,}"
            )

            # Expiry risk chart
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

            st.bar_chart(
                risk_summary.set_index("Expiry Status")
            )

            # Download full expiry report
            st.subheader("Download Expiry Report")

            download_report = display.copy()

            csv_data = download_report.to_csv(
                index=False
            ).encode("utf-8-sig")

            st.download_button(
                label="Download Full Expiry Report",
                data=csv_data,
                file_name="warehouse_expiry_report.csv",
                mime="text/csv"
            )

        except Exception as error:
            st.error(
                f"Expiry Alert Error: {error}"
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

elif page == "Warehouse Space Optimization":

    st.header("📦 Warehouse Space Optimization")

    try:

        with connect() as con:

            capacity = pd.read_sql_query(
                'SELECT * FROM "bin_capacity"',
                con
            )

        if capacity.empty:

            st.warning("Bin capacity table is empty.")

        else:

            capacity_location = find_column(
                capacity,
                ["LocationId", "Location_ID", "Location"]
            )

            capacity_max = find_column(
                capacity,
                ["MaxCapacity", "Max_Capacity", "Capacity"]
            )

            if capacity_location is None or capacity_max is None:

                st.warning(
                    "Location ID or Maximum Capacity column not found."
                )

                show_table(capacity.head(100))

            elif location_col is None:

                st.warning("Inventory Location ID column not found.")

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
                    df.groupby(
                        location_col,
                        dropna=False
                    )[qty_col]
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

                space = capacity_view.merge(
                    stock,
                    on="Location_ID",
                    how="left"
                )

                space["Used_Quantity"] = pd.to_numeric(
                    space["Used_Quantity"],
                    errors="coerce"
                ).fillna(0)

                space["Remaining_Capacity"] = (
                    space["Max_Capacity"] - space["Used_Quantity"]
                )

                space["Utilization_Percentage"] = (
                    space["Used_Quantity"]
                    / space["Max_Capacity"].replace(0, pd.NA)
                ) * 100

                space["Utilization_Percentage"] = (
                    space["Utilization_Percentage"].fillna(0)
                )

                def space_status(value):
                    if value >= 100:
                        return "Full"
                    elif value >= 80:
                        return "Nearly Full"
                    elif value >= 50:
                        return "Moderate"
                    return "Available"

                space["Space Status"] = (
                    space["Utilization_Percentage"].apply(space_status)
                )

                st.subheader("Warehouse Capacity Report")
                show_table(space)

                st.subheader("Space Utilization Chart")
                st.bar_chart(
                    space.set_index("Location_ID")[
                        "Utilization_Percentage"
                    ]
                )

    except Exception as error:
        st.error(f"Space Optimization Error: {error}")
# =====================================================
# 18. FEFO RECOMMENDATION
# =====================================================

elif page == "FEFO Recommendation":

    st.header("📅 FEFO Recommendation")
    st.info("FEFO = First Expired, First Out")

    if expiry_dates is None:
        st.warning("Expiry information not available.")

    else:
        fefo = df.copy()
        fefo["Expiry Date"] = expiry_dates

        fefo["Expiry Date"] = pd.to_datetime(
            fefo["Expiry Date"],
            errors="coerce"
        )

        fefo = fefo[
            (fefo[qty_col] > 0)
            & (fefo["Expiry Date"].notna())
        ].copy()

        fefo = fefo.sort_values("Expiry Date")

        if fefo.empty:
            st.info("No products available for FEFO recommendation.")

        else:
            fefo["Days To Expiry"] = (
                fefo["Expiry Date"]
                - pd.Timestamp.today().normalize()
            ).dt.days

            fefo["FEFO Priority"] = range(1, len(fefo) + 1)

            fefo["Recommendation"] = fefo[
                "Days To Expiry"
            ].apply(
                lambda days:
                "Use Immediately" if days <= 7
                else "Use Next" if days <= 30
                else "Normal Priority"
            )

            st.subheader("Products sorted by earliest expiry")

            show_table(
                fefo.drop(columns=["_rowid_"])
            )

            st.download_button(
                "Download FEFO Report",
                fefo.drop(columns=["_rowid_"])
                .to_csv(index=False)
                .encode("utf-8"),
                "fefo_recommendation.csv",
                "text/csv"
            )
# =====================================================
# 19. HEALTH SCORE ANALYSIS
# =====================================================

elif page == "Health Score Analysis":

    st.header("💚 Inventory Health Score")

    total_records = len(df)

    if total_records == 0:
        st.warning("No inventory records available.")

    else:
        zero_count = int((df[qty_col] == 0).sum())

        old_stock_count = 0

        if age_col is not None:
            age_values = pd.to_numeric(
                df[age_col],
                errors="coerce"
            )
            old_stock_count = int((age_values > 90).sum())

        expired_count = 0
        near_expiry_count = 0

        if expiry_dates is not None:
            days_left = (
                pd.to_datetime(expiry_dates, errors="coerce")
                - pd.Timestamp.today().normalize()
            ).dt.days

            expired_count = int((days_left < 0).sum())
            near_expiry_count = int(
                ((days_left >= 0) & (days_left <= 30)).sum()
            )

        zero_percentage = zero_count / total_records * 100
        old_percentage = old_stock_count / total_records * 100
        expired_percentage = expired_count / total_records * 100
        near_percentage = near_expiry_count / total_records * 100

        health_score = max(
            0,
            100
            - zero_percentage * 0.30
            - old_percentage * 0.20
            - expired_percentage * 0.30
            - near_percentage * 0.20
        )

        a, b, c, d = st.columns(4)

        a.metric("Inventory Health Score", f"{health_score:.1f}/100")
        b.metric("Zero Stock Records", zero_count)
        c.metric("Old Stock Records", old_stock_count)
        d.metric("Expired Products", expired_count)

        st.subheader("Inventory Health Status")

        if health_score >= 80:
            st.success("Good Inventory Health")
        elif health_score >= 60:
            st.warning("Moderate Inventory Health")
        else:
            st.error("Poor Inventory Health - Attention Required")

        st.subheader("Risk Summary")

        risk_summary = pd.DataFrame({
            "Risk Category": [
                "Zero Stock",
                "Stock Above 90 Days",
                "Expired Products",
                "Expiring Within 30 Days"
            ],
            "Record Count": [
                zero_count,
                old_stock_count,
                expired_count,
                near_expiry_count
            ]
        })

        show_table(risk_summary)

        st.bar_chart(
            risk_summary.set_index("Risk Category")
        )
# =====================================================
# 20. SEARCH AND FILTER
# =====================================================

elif page == "Search & Filter":

    st.header("🔎 Search & Filter")

    search_text = st.text_input(
        "Search Product Name / ASIN / SKU / Location"
    )

    filtered = df.copy()

    if search_text.strip():

        searchable_columns = [
            col for col in [
                product_col,
                asin_col,
                sku_col,
                warehouse_col,
                location_col
            ]
            if col is not None
        ]

        mask = pd.Series(False, index=filtered.index)

        for col in searchable_columns:
            mask = mask | filtered[col].astype(str).str.contains(
                search_text,
                case=False,
                na=False,
                regex=False
            )

        filtered = filtered[mask]

    if warehouse_col is not None:

        warehouses = sorted(
            df[warehouse_col].dropna().astype(str).unique().tolist()
        )

        selected_warehouse = st.selectbox(
            "Filter by Warehouse",
            ["All"] + warehouses
        )

        if selected_warehouse != "All":
            filtered = filtered[
                filtered[warehouse_col].astype(str)
                == selected_warehouse
            ]

    stock_filter = st.selectbox(
        "Stock Status",
        ["All", "Zero Stock", "Low Stock", "Available Stock"]
    )

    if stock_filter == "Zero Stock":
        filtered = filtered[filtered[qty_col] == 0]

    elif stock_filter == "Low Stock":
        filtered = filtered[
            (filtered[qty_col] > 0)
            & (filtered[qty_col] <= 5)
        ]

    elif stock_filter == "Available Stock":
        filtered = filtered[filtered[qty_col] > 5]

    st.metric("Matching Records", len(filtered))

    show_table(
        filtered.drop(columns=["_rowid_"])
    )

    st.download_button(
        "Download Filtered Data",
        filtered.drop(columns=["_rowid_"])
        .to_csv(index=False)
        .encode("utf-8"),
        "filtered_inventory.csv",
        "text/csv"
    )
# =====================================================
# 21. STOCK IN AND STOCK OUT
# =====================================================

elif page == "Stock In / Stock Out":

    st.header("📥 Stock In / 📤 Stock Out")

    labels = [
        get_product_label(row)
        for _, row in df.iterrows()
    ]

    if not labels:

        st.warning("No inventory products available.")

    else:

        selected = st.selectbox(
            "Select Product",
            labels,
            key="transaction_product"
        )

        selected_row = df.iloc[labels.index(selected)]

        st.subheader("Selected Product Details")

        details = pd.DataFrame({
            "Field": [
                "Product Name",
                "ASIN",
                "Warehouse",
                "Location",
                "Current Quantity"
            ],
            "Value": [
                get_product_name(selected_row),
                get_value(selected_row, asin_col),
                get_value(selected_row, warehouse_col),
                get_value(selected_row, location_col),
                int(selected_row[qty_col])
            ]
        })

        show_table(details)

        transaction_type = st.radio(
            "Transaction Type",
            ["STOCK_IN", "STOCK_OUT"],
            horizontal=True
        )

        transaction_quantity = st.number_input(
            "Enter Quantity",
            min_value=1,
            step=1,
            value=1,
            key="transaction_quantity"
        )

        if st.button("Submit Stock Transaction"):

            try:

                new_quantity = update_stock(
                    selected_row,
                    transaction_quantity,
                    transaction_type
                )

                st.success(
                    f"{transaction_type} successful! "
                    f"Updated Stock: {new_quantity}"
                )

                st.rerun()

            except Exception as error:

                st.error(f"Transaction Error: {error}")
# =====================================================
# 22. TRANSACTION HISTORY
# =====================================================

elif page == "Transaction History":

    st.header("📋 Transaction History")

    try:

        with connect() as con:

            history = pd.read_sql_query(
                """
                SELECT
                    id,
                    transaction_date,
                    transaction_type,
                    product_name,
                    asin,
                    warehouse,
                    location,
                    quantity,
                    balance
                FROM app_transactions
                ORDER BY id DESC
                """,
                con
            )

        if history.empty:

            st.info("No stock transactions recorded yet.")

        else:

            st.metric(
                "Total Transactions",
                len(history)
            )

            stock_in_count = int(
                (history["transaction_type"] == "STOCK_IN").sum()
            )

            stock_out_count = int(
                (history["transaction_type"] == "STOCK_OUT").sum()
            )

            a, b = st.columns(2)

            a.metric("Stock In Transactions", stock_in_count)
            b.metric("Stock Out Transactions", stock_out_count)

            st.subheader("Complete Transaction History")

            show_table(history)

            st.subheader("Transaction Summary")

            summary = (
                history.groupby("transaction_type")["quantity"]
                .sum()
                .reset_index()
            )

            show_table(summary)

            st.bar_chart(
                summary.set_index("transaction_type")
            )

            st.download_button(
                "Download Transaction History",
                history.to_csv(index=False).encode("utf-8"),
                "transaction_history.csv",
                "text/csv"
            )

    except Exception as error:

        st.error(f"Transaction History Error: {error}")
    

               
                        

                    

                
            
                    
                       

                        


                    



                   
 
            
