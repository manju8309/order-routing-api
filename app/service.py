
import json

from app.config import PRIORITY_RANK
from app.database import read_connection, transaction
from app.routing import find_best_pair
from app.schemas import Order


class AssignmentNotFound(Exception):
    """Requested assignment does not exist."""


class AssignmentConflict(Exception):
    """Requested operation conflicts with existing state."""


def serialize_assignment(row):
    """Convert a database row into an API response."""

    return {
        "order_id": row["order_id"],
        "status": row["status"],
        "driver_id": row["driver_id"],
        "truck_id": row["truck_id"],
        "depot": row["depot"],
        "distance_km": row["distance_km"],
        "estimated_hours": row["estimated_hours"],
        "reason": row["reason"],
        "created_at": row["created_at"],
        "completed_at": row["completed_at"],
        "cancelled_at": row["cancelled_at"],
    }


def get_drivers(available_only=False, db_path=None):
    """Return drivers with their current availability."""

    with read_connection(db_path) as conn:

        query = """
            SELECT d.*,
                CASE
                    WHEN d.on_duty = 1
                    AND d.hours_driven_today < 9
                    AND NOT EXISTS (
                        SELECT 1
                        FROM assignments a
                        WHERE a.driver_id = d.driver_id
                        AND a.status = 'assigned'
                    )
                    THEN 1
                    ELSE 0
                END AS is_available
            FROM drivers d
        """

        if available_only:
            query = f"""
                SELECT *
                FROM ({query})
                WHERE is_available = 1
            """

        query += " ORDER BY driver_id"

        rows = conn.execute(query).fetchall()

        results = []

        for row in rows:

            driver = dict(row)

            driver["on_duty"] = bool(
                driver["on_duty"]
            )

            driver["hazmat_certified"] = bool(
                driver["hazmat_certified"]
            )

            driver["is_available"] = bool(
                driver["is_available"]
            )

            results.append(driver)

        return results


def get_trucks(available_only=False, db_path=None):
    """Return trucks with their current availability."""

    with read_connection(db_path) as conn:

        query = """
            SELECT t.*,
                CASE
                    WHEN t.status = 'available'
                    AND NOT EXISTS (
                        SELECT 1
                        FROM assignments a
                        WHERE a.truck_id = t.truck_id
                        AND a.status = 'assigned'
                    )
                    THEN 1
                    ELSE 0
                END AS is_available
            FROM trucks t
        """

        if available_only:
            query = f"""
                SELECT *
                FROM ({query})
                WHERE is_available = 1
            """

        query += " ORDER BY truck_id"

        rows = conn.execute(query).fetchall()

        results = []

        for row in rows:

            truck = dict(row)

            truck["refrigerated"] = bool(
                truck["refrigerated"]
            )

            truck["hazmat_approved"] = bool(
                truck["hazmat_approved"]
            )

            truck["is_available"] = bool(
                truck["is_available"]
            )

            results.append(truck)

        return results


def _route_order(conn, order):
    """Route and reserve resources inside a transaction."""

    if not isinstance(order, Order):
        order = Order.model_validate(order)

    order_data = order.model_dump(mode="json")

    order_json = json.dumps(
        order_data,
        sort_keys=True,
        separators=(",", ":")
    )

    # Idempotency: check existing order first.
    existing = conn.execute(
        """
        SELECT *
        FROM assignments
        WHERE order_id = ?
        """,
        (order.order_id,)
    ).fetchone()

    if existing is not None:

        existing_order = json.loads(
            existing["order_json"]
        )

        if existing_order != order_data:

            raise AssignmentConflict(
                f"Order ID {order.order_id} already exists "
                "with different order details."
            )

        result = serialize_assignment(existing)

        result["idempotent_replay"] = True

        return result

    drivers = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM drivers"
        ).fetchall()
    ]

    trucks = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM trucks"
        ).fetchall()
    ]

    active_assignments = conn.execute(
        """
        SELECT driver_id, truck_id
        FROM assignments
        WHERE status = 'assigned'
        """
    ).fetchall()

    busy_drivers = {
        row["driver_id"]
        for row in active_assignments
    }

    busy_trucks = {
        row["truck_id"]
        for row in active_assignments
    }

    result = find_best_pair(
        order,
        drivers,
        trucks,
        busy_drivers,
        busy_trucks
    )

    # Unroutable orders do not reserve resources.
    if result["status"] == "unroutable":

        return result

    conn.execute(
        """
        INSERT INTO assignments (
            order_id,
            order_json,
            driver_id,
            truck_id,
            depot,
            distance_km,
            estimated_hours,
            reason,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            order.order_id,
            order_json,
            result["driver_id"],
            result["truck_id"],
            result["depot"],
            result["distance_km"],
            result["estimated_hours"],
            result["reason"],
            "assigned"
        )
    )

    assignment = conn.execute(
        """
        SELECT *
        FROM assignments
        WHERE order_id = ?
        """,
        (order.order_id,)
    ).fetchone()

    response = serialize_assignment(assignment)

    response["idempotent_replay"] = False

    return response


def route_order(order, db_path=None):
    """Route one order using an atomic transaction."""

    with transaction(db_path) as conn:

        return _route_order(conn, order)


def route_batch(orders, db_path=None):
    """Process express orders before standard orders."""

    validated_orders = [
        order
        if isinstance(order, Order)
        else Order.model_validate(order)
        for order in orders
    ]

    # Python sorting is stable, so orders with the
    # same priority retain their original sequence.
    sorted_orders = sorted(
        validated_orders,
        key=lambda order: PRIORITY_RANK[
            order.priority
        ]
    )

    results = []

    with transaction(db_path) as conn:

        for order in sorted_orders:

            try:

                result = _route_order(
                    conn,
                    order
                )

            except AssignmentConflict as exc:

                result = {
                    "order_id": order.order_id,
                    "status": "conflict",
                    "reason": str(exc),
                }

            results.append(result)

    summary = {
        "total_orders": len(results),
        "assigned": sum(
            result["status"] == "assigned"
            for result in results
        ),
        "unroutable": sum(
            result["status"] == "unroutable"
            for result in results
        ),
        "conflicts": sum(
            result["status"] == "conflict"
            for result in results
        ),
        "completed": sum(
            result["status"] == "completed"
            for result in results
        ),
        "cancelled": sum(
            result["status"] == "cancelled"
            for result in results
        ),
        "idempotent_replays": sum(
            result.get("idempotent_replay", False)
            for result in results
        ),
    }

    return {
        "summary": summary,
        "processing_rule": (
            "Express orders first; "
            "original sequence within each priority."
        ),
        "results": results,
    }


def get_assignments(status=None, db_path=None):
    """List assignments, optionally filtered by status."""

    with read_connection(db_path) as conn:

        query = "SELECT * FROM assignments"

        params = ()

        if status is not None:

            query += " WHERE status = ?"

            params = (status,)

        query += " ORDER BY created_at, order_id"

        rows = conn.execute(
            query,
            params
        ).fetchall()

        return [
            serialize_assignment(row)
            for row in rows
        ]


def get_assignment(order_id, db_path=None):
    """Retrieve an assignment by order ID."""

    with read_connection(db_path) as conn:

        row = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        if row is None:

            raise AssignmentNotFound(
                f"Assignment {order_id} not found."
            )

        return serialize_assignment(row)


def cancel_assignment(order_id, db_path=None):
    """Cancel an open assignment and release resources."""

    with transaction(db_path) as conn:

        row = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        if row is None:

            raise AssignmentNotFound(
                f"Assignment {order_id} not found."
            )

        # Repeated cancellation is safe.
        if row["status"] == "cancelled":

            return serialize_assignment(row)

        if row["status"] == "completed":

            raise AssignmentConflict(
                "A completed assignment cannot be cancelled."
            )

        conn.execute(
            """
            UPDATE assignments
            SET status = 'cancelled',
                cancelled_at = CURRENT_TIMESTAMP
            WHERE order_id = ?
            """,
            (order_id,)
        )

        updated = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        return serialize_assignment(updated)


def complete_assignment(order_id, db_path=None):
    """Complete delivery and update driver working hours."""

    with transaction(db_path) as conn:

        row = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        if row is None:

            raise AssignmentNotFound(
                f"Assignment {order_id} not found."
            )

        # Prevent double-counting hours on retries.
        if row["status"] == "completed":

            return serialize_assignment(row)

        if row["status"] == "cancelled":

            raise AssignmentConflict(
                "A cancelled assignment cannot be completed."
            )

        driver = conn.execute(
            """
            SELECT hours_driven_today
            FROM drivers
            WHERE driver_id = ?
            """,
            (row["driver_id"],)
        ).fetchone()

        updated_hours = (
            driver["hours_driven_today"]
            + row["estimated_hours"]
        )

        if updated_hours > 9:

            raise AssignmentConflict(
                "Completion would exceed the driver's "
                "9-hour daily limit."
            )

        conn.execute(
            """
            UPDATE drivers
            SET hours_driven_today = ?
            WHERE driver_id = ?
            """,
            (
                updated_hours,
                row["driver_id"]
            )
        )

        conn.execute(
            """
            UPDATE assignments
            SET status = 'completed',
                completed_at = CURRENT_TIMESTAMP
            WHERE order_id = ?
            """,
            (order_id,)
        )

        updated = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE order_id = ?
            """,
            (order_id,)
        ).fetchone()

        return serialize_assignment(updated)


if __name__ == "__main__":

    print("\nASSIGNMENT SERVICE VERIFICATION")
    print("=" * 55)

    print(
        f"Total drivers: {len(get_drivers())}"
    )

    print(
        f"Available drivers: "
        f"{len(get_drivers(available_only=True))}"
    )

    print(
        f"Total trucks: {len(get_trucks())}"
    )

    print(
        f"Available trucks: "
        f"{len(get_trucks(available_only=True))}"
    )

    print(
        f"Existing assignments: "
        f"{len(get_assignments())}"
    )

    print("=" * 55)

    print("SERVICE MODULE LOADED SUCCESSFULLY")
