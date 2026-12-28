# ---------------------------------------------------------
# WAREHOUSE SPACE OPTIMIZATION
# ---------------------------------------------------------
elif page == "Warehouse Space Optimization":
    st.header("📦 Warehouse Space Optimization")

    try:
        with connect() as con:
            tables = pd.read_sql_query(
                "SELECT name FROM sqlite_master WHERE type='table'",
                con
            )["name"].tolist()

            if "bin_capacity" not in tables:
                st.warning("Bin capacity information not found.")
            else:
                capacity = pd.read_sql_query(
                    'SELECT * FROM "bin_capacity"',
                    con
                )

                st.subheader("Bin Capacity Details")

                location_capacity_col = find_column(
                    capacity,
                    ["LocationId", "Location", "Location_ID"]
                )

                max_capacity_col = find_column(
                    capacity,
                    ["MaxCapacity", "Capacity", "Max_Capacity"]
                )

                if location_capacity_col is None or max_capacity_col is None:
                    st.warning(
                        "Location ID or Maximum Capacity column "
                        "was not found in bin_capacity."
                    )
                    show_table(capacity.head(100))

                elif location_col is None:
                    st.warning("Inventory Location ID column not found.")

                else:
                    capacity[max_capacity_col] = pd.to_numeric(
                        capacity[max_capacity_col],
                        errors="coerce"
                    ).fillna(0)

                    stock = (
                        df.groupby(location_col, dropna=False)[qty_col]
                        .sum()
                        .reset_index()
                    )

                    stock.columns = ["Location_ID", "Used_Quantity"]

                    capacity_view = capacity[
                        [location_capacity_col, max_capacity_col]
                    ].copy()

                    capacity_view.columns = [
                        "Location_ID", "Max_Capacity"
                    ]

                    capacity_view["Location_ID"] = (
                        capacity_view["Location_ID"].astype(str)
                    )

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

                    result["Utilization_Percent"] = (
                        result["Used_Quantity"] /
                        result["Max_Capacity"].replace(0, 1)
                    ) * 100

                    def space_status(row):
                        if row["Max_Capacity"] <= 0:
                            return "Capacity Missing"
                        if row["Used_Quantity"] <= 0:
                            return "Empty"
                        if row["Utilization_Percent"] >= 100:
                            return "Overloaded"
                        if row["Utilization_Percent"] >= 80:
                            return "Nearly Full"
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

                    st.dataframe(
                        result.style.map(
                            lambda x: (
                                "background-color: #ff9999"
                                if x == "Overloaded"
                                else (
                                    "background-color: #ffe066"
                                    if x == "Nearly Full"
                                    else (
                                        "background-color: #b7e4c7"
                                        if x in ["Available", "Empty"]
                                        else ""
                                    )
                                )
                            ),
                            subset=["Space_Status"]
                        ),
                        use_container_width=True,
                        hide_index=True
                    )

                    st.subheader("Space Utilization Chart")

                    chart_data = result[
                        ["Location_ID", "Utilization_Percent"]
                    ].set_index("Location_ID")

                    st.bar_chart(chart_data)

                    st.subheader("Space Risk Locations")

                    risk = result[
                        result["Space_Status"].isin(
                            ["Overloaded", "Nearly Full"]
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
        st.error(
            f"Warehouse Space Optimization Error: {error}"
        )
