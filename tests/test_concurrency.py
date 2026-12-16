from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import database

from tests.test_api import (
    client,
    make_order,
    create_assignment,
    find_driver,
)


# ==========================================
# CONCURRENCY HELPERS
# ==========================================

def run_concurrently(function, items):

    items = list(items)

    barrier = Barrier(len(items))

    def worker(item):

        barrier.wait(timeout=30)

        return function(item)

    with ThreadPoolExecutor(
        max_workers=len(items)
    ) as executor:

        return list(
            executor.map(worker, items)
        )


def active_assignments():

    with database.read_connection() as conn:

        rows = conn.execute(
            """
            SELECT *
            FROM assignments
            WHERE status = 'assigned'
            """
        ).fetchall()

        return [dict(row) for row in rows]


# ==========================================
# CONCURRENT RESOURCE ALLOCATION
# ==========================================

def test_concurrent_order_requests(client):

    orders = [
        make_order(f"CON{i:03d}")
        for i in range(10)
    ]

    responses = run_concurrently(
        lambda order: client.post(
            "/orders/route",
            json=order
        ),
        orders,
    )

    codes = [
        response.status_code
        for response in responses
    ]

    assert codes.count(201) == 2

    assert codes.count(422) == 8

    assert len(active_assignments()) == 2


def test_no_duplicate_driver_allocation(client):

    orders = [
        make_order(f"DRIVER{i:03d}")
        for i in range(8)
    ]

    responses = run_concurrently(
        lambda order: client.post(
            "/orders/route",
            json=order
        ),
        orders,
    )

    assert all(
        r.status_code in (201, 422)
        for r in responses
    )

    assignments = active_assignments()

    assert len(assignments) == 2

    drivers = [
        row["driver_id"]
        for row in assignments
    ]

    assert len(drivers) == len(set(drivers))


def test_no_duplicate_truck_allocation(client):

    orders = [
        make_order(f"TRUCK{i:03d}")
        for i in range(8)
    ]

    responses = run_concurrently(
        lambda order: client.post(
            "/orders/route",
            json=order
        ),
        orders,
    )

    assert all(
        r.status_code in (201, 422)
        for r in responses
    )

    assignments = active_assignments()

    assert len(assignments) == 2

    trucks = [
        row["truck_id"]
        for row in assignments
    ]

    assert len(trucks) == len(set(trucks))


# ==========================================
# CONCURRENT IDEMPOTENCY
# ==========================================

def test_concurrent_identical_orders(client):

    order = make_order("SAME001")

    responses = run_concurrently(
        lambda item: client.post(
            "/orders/route",
            json=item
        ),
        [order] * 8,
    )

    codes = [
        response.status_code
        for response in responses
    ]

    assert codes.count(201) == 1

    assert codes.count(200) == 7

    results = [
        response.json()
        for response in responses
    ]

    assert len({
        result["driver_id"]
        for result in results
    }) == 1

    assert len({
        result["truck_id"]
        for result in results
    }) == 1

    assert len(active_assignments()) == 1


def test_concurrent_conflicting_orders(client):

    orders = [
        make_order(
            "CONFLICT001",
            customer=f"Customer {i}"
        )
        for i in range(6)
    ]

    responses = run_concurrently(
        lambda order: client.post(
            "/orders/route",
            json=order
        ),
        orders,
    )

    codes = [
        response.status_code
        for response in responses
    ]

    assert codes.count(201) == 1

    assert codes.count(409) == 5

    assert len(active_assignments()) == 1


# ==========================================
# CONCURRENT COMPLETION
# ==========================================

def test_concurrent_completion(client):

    assignment = create_assignment(
        client,
        "COMPLETE001"
    )

    driver_id = assignment["driver_id"]

    before = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    responses = run_concurrently(
        lambda _: client.post(
            "/assignments/COMPLETE001/complete"
        ),
        range(6),
    )

    assert all(
        response.status_code == 200
        for response in responses
    )

    final = client.get(
        "/assignments/COMPLETE001"
    ).json()

    assert final["status"] == "completed"

    assert final["completed_at"] is not None

    after = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    expected = (
        before + assignment["estimated_hours"]
    )

    assert after == pytest.approx(expected)

    assert len(active_assignments()) == 0


# ==========================================
# CONCURRENT CANCELLATION
# ==========================================

def test_concurrent_cancellation(client):

    assignment = create_assignment(
        client,
        "CANCEL001"
    )

    driver_id = assignment["driver_id"]

    before = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    responses = run_concurrently(
        lambda _: client.delete(
            "/assignments/CANCEL001"
        ),
        range(6),
    )

    assert all(
        response.status_code == 200
        for response in responses
    )

    final = client.get(
        "/assignments/CANCEL001"
    ).json()

    assert final["status"] == "cancelled"

    assert final["cancelled_at"] is not None

    after = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    assert after == pytest.approx(before)

    assert len(active_assignments()) == 0


# ==========================================
# COMPLETION VS CANCELLATION
# ==========================================

def test_concurrent_complete_and_cancel(client):

    assignment = create_assignment(
        client,
        "RACE001"
    )

    driver_id = assignment["driver_id"]

    before = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    def execute(action):

        if action == "complete":

            return client.post(
                "/assignments/RACE001/complete"
            )

        return client.delete(
            "/assignments/RACE001"
        )

    responses = run_concurrently(
        execute,
        ["complete", "cancel"]
    )

    codes = sorted(
        response.status_code
        for response in responses
    )

    assert codes == [200, 409]

    final = client.get(
        "/assignments/RACE001"
    ).json()

    assert final["status"] in (
        "completed",
        "cancelled"
    )

    after = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    if final["status"] == "completed":

        assert after == pytest.approx(
            before + assignment["estimated_hours"]
        )

        assert final["completed_at"] is not None

        assert final["cancelled_at"] is None

    else:

        assert after == pytest.approx(before)

        assert final["cancelled_at"] is not None

        assert final["completed_at"] is None

    assert len(active_assignments()) == 0


# ==========================================
# DATABASE INTEGRITY
# ==========================================

def test_database_integrity_after_concurrency(client):

    orders = [
        make_order(f"INTEGRITY{i:03d}")
        for i in range(10)
    ]

    responses = run_concurrently(
        lambda order: client.post(
            "/orders/route",
            json=order
        ),
        orders,
    )

    assert all(
        response.status_code in (201, 422)
        for response in responses
    )

    assert sum(
        response.status_code == 201
        for response in responses
    ) == 2

    with database.read_connection() as conn:

        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        foreign_key_errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        duplicate_drivers = conn.execute(
            """
            SELECT driver_id, COUNT(*)
            FROM assignments
            WHERE status = 'assigned'
            GROUP BY driver_id
            HAVING COUNT(*) > 1
            """
        ).fetchall()

        duplicate_trucks = conn.execute(
            """
            SELECT truck_id, COUNT(*)
            FROM assignments
            WHERE status = 'assigned'
            GROUP BY truck_id
            HAVING COUNT(*) > 1
            """
        ).fetchall()

    assert integrity == "ok"

    assert foreign_key_errors == []

    assert duplicate_drivers == []

    assert duplicate_trucks == []