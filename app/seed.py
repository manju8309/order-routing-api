
import csv
import json
import logging

from collections import Counter

from pydantic import ValidationError

from app.config import (
    DRIVERS_FILE,
    TRUCKS_FILE,
    ORDERS_FILE,
    OUTPUT_DIR,
)

from app.schemas import Driver, Truck, Order

from app.database import (
    init_db,
    transaction,
    database_status,
)


logger = logging.getLogger(__name__)


BOOLEAN_FIELDS = {
    "hazmat_certified",
    "on_duty",
    "refrigerated",
    "hazmat_approved",
    "temp_controlled",
    "hazmat",
}


def parse_boolean(value):
    """Convert CSV boolean text into Python booleans."""

    value = str(value).strip().lower()

    if value == "true":
        return True

    if value == "false":
        return False

    raise ValueError(f"Invalid boolean value: {value}")


def read_csv(file_path):
    """Read CSV records without silently dropping rows."""

    with open(
        file_path,
        mode="r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        return list(csv.DictReader(file))


def validate_records(rows, model, id_field, dataset):
    """Validate records and quarantine duplicate IDs."""

    valid = []
    rejected = []

    id_counts = Counter(
        str(row.get(id_field) or "").strip()
        for row in rows
    )

    for row_number, row in enumerate(rows, start=2):

        record_id = str(
            row.get(id_field) or ""
        ).strip()

        try:

            if id_counts[record_id] > 1:
                raise ValueError(
                    f"Duplicate {id_field}: {record_id}"
                )

            cleaned = {}

            for key, value in row.items():

                if key in BOOLEAN_FIELDS:
                    cleaned[key] = parse_boolean(value)

                elif isinstance(value, str):
                    cleaned[key] = value.strip()

                else:
                    cleaned[key] = value

            record = model.model_validate(cleaned)

            valid.append(record.model_dump())

        except (ValidationError, ValueError) as exc:

            rejected.append({
                "dataset": dataset,
                "row_number": row_number,
                "record_id": record_id,
                "reason": str(exc),
                "raw_record": json.dumps(
                    row,
                    ensure_ascii=False
                ),
            })

    if len(rows) != len(valid) + len(rejected):
        raise RuntimeError(
            f"Record reconciliation failed: {dataset}"
        )

    return valid, rejected


def write_csv(file_path, records, fieldnames):
    """Export records to CSV."""

    file_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        file_path,
        mode="w",
        encoding="utf-8",
        newline=""
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames
        )

        writer.writeheader()
        writer.writerows(records)


def load_source_data():
    """Read and validate all three source datasets."""

    datasets = {
        "drivers": (
            DRIVERS_FILE,
            Driver,
            "driver_id"
        ),
        "trucks": (
            TRUCKS_FILE,
            Truck,
            "truck_id"
        ),
        "orders": (
            ORDERS_FILE,
            Order,
            "order_id"
        ),
    }

    validated = {}
    all_rejected = []
    summary = {}

    for name, settings in datasets.items():

        file_path, model, id_field = settings

        rows = read_csv(file_path)

        valid, rejected = validate_records(
            rows,
            model,
            id_field,
            name
        )

        validated[name] = valid

        all_rejected.extend(rejected)

        summary[name] = {
            "raw": len(rows),
            "valid": len(valid),
            "rejected": len(rejected),
        }

        logger.info(
            "%s: raw=%d, valid=%d, rejected=%d",
            name,
            len(rows),
            len(valid),
            len(rejected)
        )

    return validated, all_rejected, summary


def seed_database(db_path=None):
    """Initialize fleet data once without resetting state."""

    init_db(db_path)

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    validated, rejected, summary = load_source_data()

    with transaction(db_path) as conn:

        seeded = conn.execute(
            """
            SELECT value
            FROM metadata
            WHERE key = 'fleet_seeded'
            """
        ).fetchone()

        if seeded is None:

            existing_drivers = conn.execute(
                "SELECT COUNT(*) FROM drivers"
            ).fetchone()[0]

            existing_trucks = conn.execute(
                "SELECT COUNT(*) FROM trucks"
            ).fetchone()[0]

            if existing_drivers or existing_trucks:
                raise RuntimeError(
                    "Fleet already contains records "
                    "but the seed marker is missing."
                )

            conn.executemany(
                """
                INSERT INTO drivers (
                    driver_id,
                    name,
                    licence_class,
                    hazmat_certified,
                    depot,
                    hours_driven_today,
                    on_duty,
                    rating
                )
                VALUES (
                    :driver_id,
                    :name,
                    :licence_class,
                    :hazmat_certified,
                    :depot,
                    :hours_driven_today,
                    :on_duty,
                    :rating
                )
                """,
                validated["drivers"]
            )

            conn.executemany(
                """
                INSERT INTO trucks (
                    truck_id,
                    type,
                    capacity_kg,
                    capacity_m3,
                    gvw_kg,
                    refrigerated,
                    hazmat_approved,
                    depot,
                    status
                )
                VALUES (
                    :truck_id,
                    :type,
                    :capacity_kg,
                    :capacity_m3,
                    :gvw_kg,
                    :refrigerated,
                    :hazmat_approved,
                    :depot,
                    :status
                )
                """,
                validated["trucks"]
            )

            conn.execute(
                """
                INSERT INTO metadata (key, value)
                VALUES ('fleet_seeded', 'true')
                """
            )

            seed_status = "Fleet initialized successfully"

        else:

            seed_status = (
                "Fleet already initialized. "
                "Existing state preserved."
            )

    write_csv(
        OUTPUT_DIR / "rejected_records.csv",
        rejected,
        [
            "dataset",
            "row_number",
            "record_id",
            "reason",
            "raw_record",
        ]
    )

    write_csv(
        OUTPUT_DIR / "valid_orders.csv",
        validated["orders"],
        list(Order.model_fields.keys())
    )

    with open(
        OUTPUT_DIR / "valid_orders.json",
        mode="w",
        encoding="utf-8"
    ) as file:

        json.dump(
            validated["orders"],
            file,
            indent=4,
            ensure_ascii=False
        )

    result = {
        "seed_status": seed_status,
        "datasets": summary,
        "total_raw": sum(
            item["raw"]
            for item in summary.values()
        ),
        "total_valid": sum(
            item["valid"]
            for item in summary.values()
        ),
        "total_rejected": len(rejected),
        "database": database_status(db_path),
    }

    with open(
        OUTPUT_DIR / "seed_summary.json",
        mode="w",
        encoding="utf-8"
    ) as file:

        json.dump(result, file, indent=4)

    return result


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s - %(message)s"
    )

    result = seed_database()

    print("\nCSV DATA LOADING SUMMARY")
    print("=" * 60)

    for name, counts in result["datasets"].items():

        print(
            f"{name}: "
            f"raw={counts['raw']}, "
            f"valid={counts['valid']}, "
            f"rejected={counts['rejected']}"
        )

    print("=" * 60)

    print(f"Total source records: {result['total_raw']}")
    print(f"Total valid records: {result['total_valid']}")
    print(f"Total rejected records: {result['total_rejected']}")

    print("\nDATABASE STATUS")
    print("=" * 60)

    for table, count in result["database"]["counts"].items():

        print(f"{table}: {count} rows")

    print(
        "Integrity check:",
        result["database"]["integrity"]
    )

    print("\n" + result["seed_status"])

    print("\nDATA LOADING COMPLETED SUCCESSFULLY")
