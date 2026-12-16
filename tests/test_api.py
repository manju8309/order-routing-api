import pytest

from fastapi.testclient import TestClient

from app import database
from app.main import app


# ==========================================
# TEST DATABASE FIXTURE
# ==========================================

@pytest.fixture
def client(tmp_path, monkeypatch):

    test_db = tmp_path / "test_routing.db"

    monkeypatch.setattr(
        database,
        "DB_PATH",
        test_db
    )

    database.init_db()

    with database.transaction() as conn:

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
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "D001", "Test Driver 1",
                    "LMV", 0, "BLR", 0, 1, 4.5
                ),
                (
                    "D002", "Test Driver 2",
                    "HMV", 1, "BLR", 0, 1, 4.8
                ),
                (
                    "D003", "Off Duty Driver",
                    "LMV", 0, "BLR", 0, 0, 4.0
                ),
            ]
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
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "T001", "mini", 1000, 5,
                    3500, 0, 0,
                    "BLR", "available"
                ),
                (
                    "T002", "reefer_hv", 5000, 20,
                    10000, 1, 1,
                    "BLR", "available"
                ),
                (
                    "T003", "mini", 1000, 5,
                    3500, 0, 0,
                    "BLR", "maintenance"
                ),
            ]
        )

    with TestClient(app) as test_client:

        yield test_client


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def make_order(order_id="TEST001", **changes):

    order = {
        "order_id": order_id,
        "customer": "Test Customer",
        "pickup_lat": 12.9716,
        "pickup_lon": 77.5946,
        "drop_lat": 12.99,
        "drop_lon": 77.6,
        "weight_kg": 500,
        "volume_m3": 2.5,
        "temp_controlled": False,
        "hazmat": False,
        "priority": "standard",
    }

    order.update(changes)

    return order


def create_assignment(client, order_id="TEST001"):

    response = client.post(
        "/orders/route",
        json=make_order(order_id)
    )

    assert response.status_code == 201, response.text

    return response.json()


def find_driver(client, driver_id):

    drivers = client.get(
        "/drivers"
    ).json()["drivers"]

    return next(
        driver for driver in drivers
        if driver["driver_id"] == driver_id
    )


def find_truck(client, truck_id):

    trucks = client.get(
        "/trucks"
    ).json()["trucks"]

    return next(
        truck for truck in trucks
        if truck["truck_id"] == truck_id
    )


# ==========================================
# SYSTEM ENDPOINT TESTS
# ==========================================

def test_root(client):

    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["documentation"] == "/docs"


def test_health(client):

    response = client.get("/health")

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "healthy"
    assert data["database"] == "connected"
    assert data["integrity"] == "ok"
    assert data["drivers"] == 3
    assert data["trucks"] == 3
    assert data["assignments"] == 0


def test_openapi_documentation(client):

    response = client.get("/openapi.json")

    assert response.status_code == 200
    assert "/orders/route" in response.json()["paths"]


# ==========================================
# FLEET ENDPOINT TESTS
# ==========================================

def test_list_drivers(client):

    response = client.get("/drivers")

    assert response.status_code == 200
    assert response.json()["count"] == 3


def test_available_drivers(client):

    response = client.get(
        "/drivers?available_only=true"
    )

    assert response.status_code == 200
    assert response.json()["count"] == 2

    assert all(
        driver["is_available"]
        for driver in response.json()["drivers"]
    )


def test_list_trucks(client):

    response = client.get("/trucks")

    assert response.status_code == 200
    assert response.json()["count"] == 3


def test_available_trucks(client):

    response = client.get(
        "/trucks?available_only=true"
    )

    assert response.status_code == 200
    assert response.json()["count"] == 2

    assert all(
        truck["is_available"]
        for truck in response.json()["trucks"]
    )


# ==========================================
# SINGLE ORDER ROUTING TESTS
# ==========================================

def test_successful_assignment(client):

    data = create_assignment(client)

    assert data["order_id"] == "TEST001"
    assert data["status"] == "assigned"
    assert data["depot"] == "BLR"
    assert data["distance_km"] > 0
    assert data["estimated_hours"] > 0
    assert data["idempotent_replay"] is False
    assert data["reason"]


def test_assignment_persisted(client):

    created = create_assignment(client)

    response = client.get(
        "/assignments/TEST001"
    )

    assert response.status_code == 200

    saved = response.json()

    assert saved["driver_id"] == created["driver_id"]
    assert saved["truck_id"] == created["truck_id"]
    assert saved["status"] == "assigned"


def test_resources_reserved(client):

    assignment = create_assignment(client)

    driver = find_driver(
        client,
        assignment["driver_id"]
    )

    truck = find_truck(
        client,
        assignment["truck_id"]
    )

    assert driver["is_available"] is False
    assert truck["is_available"] is False


def test_idempotent_order(client):

    order = make_order()

    first = client.post(
        "/orders/route",
        json=order
    )

    second = client.post(
        "/orders/route",
        json=order
    )

    assert first.status_code == 201
    assert second.status_code == 200

    assert second.json()["idempotent_replay"] is True

    assert (
        first.json()["driver_id"]
        == second.json()["driver_id"]
    )

    assert (
        first.json()["truck_id"]
        == second.json()["truck_id"]
    )

    assert client.get(
        "/assignments"
    ).json()["count"] == 1


def test_conflicting_order_id(client):

    create_assignment(client)

    response = client.post(
        "/orders/route",
        json=make_order(weight_kg=600)
    )

    assert response.status_code == 409
    assert response.json()["status"] == "conflict"


# ==========================================
# INPUT VALIDATION TESTS
# ==========================================

@pytest.mark.parametrize(
    "changes",
    [
        {"weight_kg": 0},
        {"weight_kg": -100},
        {"volume_m3": 0},
        {"volume_m3": -5},
        {"priority": "urgent"},
        {"pickup_lat": 100},
        {"pickup_lon": 200},
        {"drop_lat": -100},
        {"drop_lon": -200},
        {"temp_controlled": "yes"},
        {"hazmat": 1},
        {"order_id": ""},
        {"weight_kg": True},
        {"unexpected_field": "invalid"},
    ]
)
def test_invalid_order(client, changes):

    order = make_order()

    order.update(changes)

    response = client.post(
        "/orders/route",
        json=order
    )

    assert response.status_code == 422
    assert "detail" in response.json()

    assert client.get(
        "/assignments"
    ).json()["count"] == 0


def test_missing_required_field(client):

    order = make_order()

    del order["customer"]

    response = client.post(
        "/orders/route",
        json=order
    )

    assert response.status_code == 422


# ==========================================
# UNROUTABLE ORDER TESTS
# ==========================================

def test_unroutable_order(client):

    response = client.post(
        "/orders/route",
        json=make_order(weight_kg=100000)
    )

    assert response.status_code == 422

    data = response.json()

    assert data["status"] == "unroutable"
    assert data["reason"]
    assert data["blocked_rules"]


def test_unroutable_order_not_saved(client):

    response = client.post(
        "/orders/route",
        json=make_order(weight_kg=100000)
    )

    assert response.status_code == 422

    assert client.get(
        "/assignments"
    ).json()["count"] == 0

    assert client.get(
        "/drivers?available_only=true"
    ).json()["count"] == 2

    assert client.get(
        "/trucks?available_only=true"
    ).json()["count"] == 2


def test_resource_exhaustion(client):

    create_assignment(client, "ORDER001")
    create_assignment(client, "ORDER002")

    response = client.post(
        "/orders/route",
        json=make_order("ORDER003")
    )

    assert response.status_code == 422
    assert response.json()["status"] == "unroutable"


# ==========================================
# SPECIAL ROUTING REQUIREMENTS
# ==========================================

def test_refrigerated_assignment(client):

    response = client.post(
        "/orders/route",
        json=make_order(temp_controlled=True)
    )

    assert response.status_code == 201

    truck = find_truck(
        client,
        response.json()["truck_id"]
    )

    assert truck["refrigerated"] is True


def test_hazmat_assignment(client):

    response = client.post(
        "/orders/route",
        json=make_order(hazmat=True)
    )

    assert response.status_code == 201

    data = response.json()

    driver = find_driver(
        client,
        data["driver_id"]
    )

    truck = find_truck(
        client,
        data["truck_id"]
    )

    assert driver["hazmat_certified"] is True
    assert truck["hazmat_approved"] is True


# ==========================================
# BATCH ROUTING TESTS
# ==========================================

def test_batch_assignment(client):

    orders = [
        make_order("BATCH001"),
        make_order("BATCH002"),
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 200

    data = response.json()

    assert data["summary"]["total_orders"] == 2
    assert data["summary"]["assigned"] == 2


def test_express_priority(client):

    orders = [
        make_order(
            "STANDARD001",
            priority="standard"
        ),
        make_order(
            "EXPRESS001",
            priority="express"
        ),
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 200

    results = response.json()["results"]

    assert results[0]["order_id"] == "EXPRESS001"
    assert results[1]["order_id"] == "STANDARD001"


def test_stable_batch_order(client):

    orders = [
        make_order("ORDER001"),
        make_order("ORDER002"),
        make_order("ORDER003"),
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 200

    results = response.json()["results"]

    assert [
        result["order_id"]
        for result in results
    ] == [
        "ORDER001",
        "ORDER002",
        "ORDER003",
    ]


def test_batch_no_duplicate_resources(client):

    orders = [
        make_order("BATCH001"),
        make_order("BATCH002"),
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 200

    results = response.json()["results"]

    assigned = [
        result for result in results
        if result["status"] == "assigned"
    ]

    assert len(assigned) == 2

    drivers = [
        result["driver_id"]
        for result in assigned
    ]

    trucks = [
        result["truck_id"]
        for result in assigned
    ]

    assert len(drivers) == len(set(drivers))
    assert len(trucks) == len(set(trucks))


def test_empty_batch(client):

    response = client.post(
        "/orders/route-batch",
        json=[]
    )

    assert response.status_code == 422


def test_batch_size_limit(client):

    orders = [
        make_order(f"ORDER{i:03d}")
        for i in range(101)
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 422


def test_batch_invalid_body(client):

    response = client.post(
        "/orders/route-batch",
        json=make_order()
    )

    assert response.status_code == 422


def test_batch_mixed_results(client):

    orders = [
        make_order("VALID001"),
        make_order(
            "INVALID001",
            weight_kg=100000
        ),
    ]

    response = client.post(
        "/orders/route-batch",
        json=orders
    )

    assert response.status_code == 200

    summary = response.json()["summary"]

    assert summary["assigned"] == 1
    assert summary["unroutable"] == 1


def test_batch_conflict(client):

    create_assignment(client)

    response = client.post(
        "/orders/route-batch",
        json=[
            make_order(weight_kg=600)
        ]
    )

    assert response.status_code == 200
    assert response.json()["summary"]["conflicts"] == 1


# ==========================================
# ASSIGNMENT RETRIEVAL TESTS
# ==========================================

def test_empty_assignments(client):

    response = client.get("/assignments")

    assert response.status_code == 200
    assert response.json()["count"] == 0


def test_list_assignments(client):

    create_assignment(client)

    response = client.get("/assignments")

    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_assignment_status_filter(client):

    create_assignment(client)

    assigned = client.get(
        "/assignments?status=assigned"
    )

    completed = client.get(
        "/assignments?status=completed"
    )

    assert assigned.status_code == 200
    assert completed.status_code == 200

    assert assigned.json()["count"] == 1
    assert completed.json()["count"] == 0


def test_invalid_status_filter(client):

    response = client.get(
        "/assignments?status=unknown"
    )

    assert response.status_code == 422


def test_assignment_not_found(client):

    response = client.get(
        "/assignments/UNKNOWN"
    )

    assert response.status_code == 404
    assert response.json()["status"] == "not_found"


# ==========================================
# CANCELLATION TESTS
# ==========================================

def test_cancel_assignment(client):

    create_assignment(client)

    response = client.delete(
        "/assignments/TEST001"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancelled_at"] is not None


def test_cancel_releases_resources(client):

    assignment = create_assignment(client)

    response = client.delete(
        "/assignments/TEST001"
    )

    assert response.status_code == 200

    driver = find_driver(
        client,
        assignment["driver_id"]
    )

    truck = find_truck(
        client,
        assignment["truck_id"]
    )

    assert driver["is_available"] is True
    assert truck["is_available"] is True


def test_cancel_preserves_driver_hours(client):

    assignment = create_assignment(client)

    driver_id = assignment["driver_id"]

    before = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    response = client.delete(
        "/assignments/TEST001"
    )

    assert response.status_code == 200

    after = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    assert before == after


def test_repeated_cancellation(client):

    create_assignment(client)

    first = client.delete(
        "/assignments/TEST001"
    )

    second = client.delete(
        "/assignments/TEST001"
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()


def test_cancel_unknown_assignment(client):

    response = client.delete(
        "/assignments/UNKNOWN"
    )

    assert response.status_code == 404


# ==========================================
# COMPLETION TESTS
# ==========================================

def test_complete_assignment(client):

    create_assignment(client)

    response = client.post(
        "/assignments/TEST001/complete"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert response.json()["completed_at"] is not None


def test_completion_updates_driver_hours(client):

    assignment = create_assignment(client)

    driver_id = assignment["driver_id"]

    before = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    response = client.post(
        "/assignments/TEST001/complete"
    )

    assert response.status_code == 200

    after = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    assert after == pytest.approx(
        before + assignment["estimated_hours"]
    )

    assert after <= 9


def test_completion_releases_resources(client):

    assignment = create_assignment(client)

    response = client.post(
        "/assignments/TEST001/complete"
    )

    assert response.status_code == 200

    driver = find_driver(
        client,
        assignment["driver_id"]
    )

    truck = find_truck(
        client,
        assignment["truck_id"]
    )

    assert driver["is_available"] is True
    assert truck["is_available"] is True


def test_repeated_completion(client):

    assignment = create_assignment(client)

    driver_id = assignment["driver_id"]

    first = client.post(
        "/assignments/TEST001/complete"
    )

    hours_after_first = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    second = client.post(
        "/assignments/TEST001/complete"
    )

    hours_after_second = find_driver(
        client,
        driver_id
    )["hours_driven_today"]

    assert first.status_code == 200
    assert second.status_code == 200
    assert hours_after_first == hours_after_second


def test_complete_unknown_assignment(client):

    response = client.post(
        "/assignments/UNKNOWN/complete"
    )

    assert response.status_code == 404


# ==========================================
# INVALID STATE TRANSITION TESTS
# ==========================================

def test_cannot_cancel_completed_assignment(client):

    create_assignment(client)

    completed = client.post(
        "/assignments/TEST001/complete"
    )

    assert completed.status_code == 200

    response = client.delete(
        "/assignments/TEST001"
    )

    assert response.status_code == 409


def test_cannot_complete_cancelled_assignment(client):

    create_assignment(client)

    cancelled = client.delete(
        "/assignments/TEST001"
    )

    assert cancelled.status_code == 200

    response = client.post(
        "/assignments/TEST001/complete"
    )

    assert response.status_code == 409


# ==========================================
# DATABASE INTEGRITY TEST
# ==========================================

def test_database_integrity(client):

    create_assignment(client)

    with database.read_connection() as conn:

        integrity = conn.execute(
            "PRAGMA integrity_check"
        ).fetchone()[0]

        foreign_key_errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

    assert integrity == "ok"
    assert foreign_key_errors == []