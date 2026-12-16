
from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"

DEPOTS = {"DEL", "BOM", "BLR", "HYD"}

FILES = {
    "drivers": "drivers.csv",
    "trucks": "trucks.csv",
    "orders": "orders.csv",
}

ID_COLUMNS = {
    "drivers": "driver_id",
    "trucks": "truck_id",
    "orders": "order_id",
}


def check_category(df, column, allowed):

    values = df[column].str.strip()

    invalid = ~values.isin(allowed)

    print(f"\nInvalid {column}: {invalid.sum()}")

    if invalid.any():
        print(df.loc[invalid].to_string(index=False))


def check_numeric(df, column, minimum=None,
                  maximum=None, positive=False):

    values = pd.to_numeric(
        df[column],
        errors="coerce"
    )

    invalid = values.isna() | values.isin(
        [float("inf"), float("-inf")]
    )

    if minimum is not None:
        invalid |= values < minimum

    if maximum is not None:
        invalid |= values > maximum

    if positive:
        invalid |= values <= 0

    print(f"\nInvalid {column}: {invalid.sum()}")

    if invalid.any():
        print(df.loc[invalid].to_string(index=False))


def check_boolean(df, column):

    check_category(
        df,
        column,
        {"true", "false"}
    )


def profile_dataset(name, df):

    print("\n" + "=" * 65)
    print(f"DATASET: {name.upper()}")
    print("=" * 65)

    print(f"Total rows: {len(df)}")
    print(f"Total columns: {len(df.columns)}")
    print(f"Duplicate rows: {df.duplicated().sum()}")

    print("\nCOLUMN NAMES")
    print(df.columns.tolist())

    print("\nSAMPLE RECORDS")
    print(df.head(3).to_string(index=False))

    print("\nMISSING VALUES")

    missing = df.isna() | df.apply(
        lambda col: col.str.strip().eq("")
    )

    print(missing.sum().to_string())

    id_column = ID_COLUMNS[name]

    ids = df[id_column].str.strip()

    duplicates = ids.duplicated(keep=False)

    print(f"\nDuplicate ID rows: {duplicates.sum()}")

    if duplicates.any():
        print(
            df.loc[duplicates].to_string(index=False)
        )

    if name == "drivers":

        check_category(
            df, "licence_class", {"LMV", "HMV"}
        )

        check_category(df, "depot", DEPOTS)

        check_boolean(df, "hazmat_certified")
        check_boolean(df, "on_duty")

        check_numeric(
            df, "hours_driven_today", 0, 9
        )

        check_numeric(df, "rating", 1, 5)

        print("\nDRIVERS BY DEPOT")
        print(df["depot"].value_counts())

        print("\nDUTY STATUS")
        print(df["on_duty"].value_counts())

    elif name == "trucks":

        check_category(df, "depot", DEPOTS)

        check_category(
            df,
            "type",
            {"mini", "lcv", "14ft", "20ft",
             "reefer", "reefer_hv"}
        )

        check_category(
            df,
            "status",
            {"available", "maintenance"}
        )

        check_boolean(df, "refrigerated")
        check_boolean(df, "hazmat_approved")

        for column in [
            "capacity_kg",
            "capacity_m3",
            "gvw_kg"
        ]:
            check_numeric(
                df, column, positive=True
            )

        print("\nTRUCKS BY DEPOT")
        print(df["depot"].value_counts())

        print("\nTRUCK STATUS")
        print(df["status"].value_counts())

    elif name == "orders":

        check_category(
            df,
            "priority",
            {"express", "standard"}
        )

        check_boolean(df, "temp_controlled")
        check_boolean(df, "hazmat")

        check_numeric(
            df, "weight_kg", positive=True
        )

        check_numeric(
            df, "volume_m3", positive=True
        )

        for column in ["pickup_lat", "drop_lat"]:

            check_numeric(df, column, -90, 90)

        for column in ["pickup_lon", "drop_lon"]:

            check_numeric(df, column, -180, 180)

        print("\nORDER PRIORITIES")
        print(df["priority"].value_counts())


def main():

    print("ORDER ROUTING API - DATA QUALITY PROFILE")

    total_records = 0

    for name, filename in FILES.items():

        path = DATA_DIR / filename

        df = pd.read_csv(
            path,
            dtype=str,
            keep_default_na=False
        )

        total_records += len(df)

        profile_dataset(name, df)

    print("\n" + "=" * 65)
    print("DATA PROFILING COMPLETED")
    print(f"Total source records: {total_records}")
    print("=" * 65)


if __name__ == "__main__":
    main()
