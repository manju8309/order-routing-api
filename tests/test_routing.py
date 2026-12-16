import pytest

from app.schemas import Order
from app.routing import (
    haversine_distance,
    estimate_trip,
    check_pair,
    score_pair,
    find_best_pair,
)


# ==================================================
# TEST FIXTURES
# ==================================================

@pytest.fixture
def order():
    return Order(
        order_id="TEST001",
        customer="Test Customer",
        pickup_lat=12.9716,
        pickup_lon=77.5946,
        drop_lat=12.99,
        drop_lon=77.60,
        weight_kg=500,
        volume_m3=2.5,
        temp_controlled=False,
        hazmat=False,
        priority="standard",
    )


@pytest.fixture
def driver():
    return {
        "driver_id": "DTEST001",
        "name": "Test Driver",
        "licence_class": "LMV",
        "hazmat_certified": False,
        "depot": "BLR",
        "hours_driven_today": 0.0,
        "on_duty": True,
        "rating": 4.5,
    }


@pytest.fixture
def truck():
    return {
        "truck_id": "TTEST001",
        "type": "mini",
        "capacity_kg": 750.0,
        "capacity_m3": 4.0,
        "gvw_kg": 1800.0,
        "refrigerated": False,
        "hazmat_approved": False,
        "depot": "BLR",
        "status": "available",
    }


# ==================================================
# DISTANCE AND TRIP ESTIMATION
# ==================================================

def test_same_location_distance():
    assert haversine_distance(
        12.9716, 77.5946,
        12.9716, 77.5946
    ) == pytest.approx(0.0)


def test_known_distance():
    distance = haversine_distance(
        0, 0, 0, 1
    )

    assert distance == pytest.approx(
        111.195, abs=0.01
    )


def test_distance_symmetry():
    forward = haversine_distance(
        12.9716, 77.5946,
        17.3850, 78.4867
    )

    backward = haversine_distance(
        17.3850, 78.4867,
        12.9716, 77.5946
    )

    assert forward == pytest.approx(backward)


def test_trip_estimation(order):
    trip = estimate_trip(order, "BLR")

    assert trip["pickup_distance_km"] == 0

    assert trip["distance_km"] == pytest.approx(
        2.128, abs=0.01
    )

    assert trip["estimated_hours"] == pytest.approx(
        trip["distance_km"] / 40 + 0.5
    )


def test_zero_distance_handling_hours(order):
    order = order.model_copy(update={
        "drop_lat": order.pickup_lat,
        "drop_lon": order.pickup_lon,
    })

    trip = estimate_trip(order, "BLR")

    assert trip["distance_km"] == 0
    assert trip["estimated_hours"] == 0.5


# ==================================================
# VALID DRIVER-TRUCK PAIR
# ==================================================

def test_valid_pair(order, driver, truck):
    blocked, trip = check_pair(
        order, driver, truck
    )

    assert blocked == []
    assert trip["estimated_hours"] > 0


# ==================================================
# RULE 1: RESOURCE AVAILABILITY
# ==================================================

def test_truck_under_maintenance(order, driver, truck):
    truck["status"] = "maintenance"

    blocked, _ = check_pair(order, driver, truck)

    assert "truck_unavailable" in blocked


def test_driver_off_duty(order, driver, truck):
    driver["on_duty"] = False

    blocked, _ = check_pair(order, driver, truck)

    assert "driver_off_duty" in blocked


def test_driver_already_assigned(order, driver, truck):
    blocked, _ = check_pair(
        order,
        driver,
        truck,
        busy_drivers={driver["driver_id"]},
    )

    assert "driver_already_assigned" in blocked


def test_truck_already_assigned(order, driver, truck):
    blocked, _ = check_pair(
        order,
        driver,
        truck,
        busy_trucks={truck["truck_id"]},
    )

    assert "truck_already_assigned" in blocked


# ==================================================
# RULE 2: WEIGHT AND VOLUME CAPACITY
# ==================================================

def test_insufficient_weight_capacity(order, driver, truck):
    truck["capacity_kg"] = 400

    blocked, _ = check_pair(order, driver, truck)

    assert "insufficient_weight_capacity" in blocked


def test_insufficient_volume_capacity(order, driver, truck):
    truck["capacity_m3"] = 2

    blocked, _ = check_pair(order, driver, truck)

    assert "insufficient_volume_capacity" in blocked


def test_exact_capacity_allowed(order, driver, truck):
    truck["capacity_kg"] = order.weight_kg
    truck["capacity_m3"] = order.volume_m3

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


# ==================================================
# RULE 3: REFRIGERATION
# ==================================================

def test_refrigeration_required(order, driver, truck):
    order = order.model_copy(update={
        "temp_controlled": True
    })

    blocked, _ = check_pair(order, driver, truck)

    assert "refrigeration_required" in blocked


def test_refrigerated_truck_allowed(order, driver, truck):
    order = order.model_copy(update={
        "temp_controlled": True
    })

    truck["refrigerated"] = True

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


# ==================================================
# RULE 4: HAZARDOUS GOODS
# ==================================================

def test_hazmat_truck_approval(order, driver, truck):
    order = order.model_copy(update={
        "hazmat": True
    })

    driver["hazmat_certified"] = True

    blocked, _ = check_pair(order, driver, truck)

    assert "truck_hazmat_approval_required" in blocked


def test_hazmat_driver_certificate(order, driver, truck):
    order = order.model_copy(update={
        "hazmat": True
    })

    truck["hazmat_approved"] = True

    blocked, _ = check_pair(order, driver, truck)

    assert "driver_hazmat_certificate_required" in blocked


def test_valid_hazmat_pair(order, driver, truck):
    order = order.model_copy(update={
        "hazmat": True
    })

    driver["hazmat_certified"] = True
    truck["hazmat_approved"] = True

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


# ==================================================
# RULE 5: HEAVY VEHICLE LICENCE
# ==================================================

def test_hmv_licence_required(order, driver, truck):
    truck["gvw_kg"] = 10000

    blocked, _ = check_pair(order, driver, truck)

    assert "hmv_licence_required" in blocked


def test_hmv_driver_allowed(order, driver, truck):
    truck["gvw_kg"] = 10000
    driver["licence_class"] = "HMV"

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


def test_exact_gvw_threshold(order, driver, truck):
    truck["gvw_kg"] = 7500

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


# ==================================================
# RULE 6: SAME DEPOT
# ==================================================

def test_depot_mismatch(order, driver, truck):
    driver["depot"] = "DEL"

    blocked, _ = check_pair(order, driver, truck)

    assert "depot_mismatch" in blocked


# ==================================================
# RULE 7: DAILY DRIVING LIMIT
# ==================================================

def test_daily_driving_limit(order, driver, truck):
    driver["hours_driven_today"] = 8.9

    blocked, _ = check_pair(order, driver, truck)

    assert "daily_driving_limit_exceeded" in blocked


def test_exact_nine_hours_allowed(order, driver, truck):
    order = order.model_copy(update={
        "drop_lat": order.pickup_lat,
        "drop_lon": order.pickup_lon,
    })

    driver["hours_driven_today"] = 8.5

    blocked, _ = check_pair(order, driver, truck)

    assert blocked == []


# ==================================================
# RULE 8: PICKUP SERVICE RADIUS
# ==================================================

def test_pickup_outside_service_radius(order, driver, truck):
    order = order.model_copy(update={
        "pickup_lat": 28.6139,
        "pickup_lon": 77.2090,
        "drop_lat": 28.7,
        "drop_lon": 77.1,
    })

    blocked, _ = check_pair(order, driver, truck)

    assert "pickup_outside_service_radius" in blocked


def test_pickup_inside_service_radius(order, driver, truck):
    order = order.model_copy(update={
        "pickup_lat": 13.0,
        "pickup_lon": 77.6,
    })

    blocked, trip = check_pair(order, driver, truck)

    assert trip["pickup_distance_km"] < 100

    assert "pickup_outside_service_radius" not in blocked


# ==================================================
# SCORING AND RESOURCE OPTIMIZATION
# ==================================================

def test_smaller_truck_preferred(order, driver, truck):
    large_truck = {
        **truck,
        "truck_id": "TLARGE",
        "capacity_kg": 2000,
        "capacity_m3": 12,
    }

    result = find_best_pair(
        order,
        [driver],
        [large_truck, truck],
    )

    assert result["status"] == "assigned"
    assert result["truck_id"] == truck["truck_id"]


def test_express_prefers_higher_rating(order, driver, truck):
    order = order.model_copy(update={
        "priority": "express"
    })

    lower_rated = {
        **driver,
        "driver_id": "DLOW",
        "rating": 3.0,
    }

    result = find_best_pair(
        order,
        [lower_rated, driver],
        [truck],
    )

    assert result["driver_id"] == driver["driver_id"]


def test_express_rating_weight(order, driver, truck):
    trip = estimate_trip(order, "BLR")

    standard = score_pair(
        order, driver, truck, trip
    )

    express_order = order.model_copy(update={
        "priority": "express"
    })

    express = score_pair(
        express_order, driver, truck, trip
    )

    assert express["score"] > standard["score"]


def test_preserve_hazmat_driver(order, driver, truck):
    specialist = {
        **driver,
        "driver_id": "DSPECIAL",
        "hazmat_certified": True,
    }

    result = find_best_pair(
        order,
        [specialist, driver],
        [truck],
    )

    assert result["driver_id"] == driver["driver_id"]


def test_preserve_refrigerated_truck(order, driver, truck):
    refrigerated = {
        **truck,
        "truck_id": "TCOLD",
        "refrigerated": True,
    }

    result = find_best_pair(
        order,
        [driver],
        [refrigerated, truck],
    )

    assert result["truck_id"] == truck["truck_id"]


def test_deterministic_tie_breaking(order, driver, truck):
    driver_a = {
        **driver,
        "driver_id": "D001",
    }

    driver_b = {
        **driver,
        "driver_id": "D002",
    }

    first = find_best_pair(
        order,
        [driver_b, driver_a],
        [truck],
    )

    second = find_best_pair(
        order,
        [driver_a, driver_b],
        [truck],
    )

    assert first["driver_id"] == "D001"
    assert second["driver_id"] == "D001"


# ==================================================
# ROUTING RESPONSE AND FAILURE HANDLING
# ==================================================

def test_successful_routing_response(order, driver, truck):
    result = find_best_pair(
        order, [driver], [truck]
    )

    assert result["status"] == "assigned"
    assert result["order_id"] == order.order_id
    assert result["driver_id"] == driver["driver_id"]
    assert result["truck_id"] == truck["truck_id"]
    assert result["depot"] == "BLR"
    assert result["distance_km"] >= 0
    assert result["estimated_hours"] > 0
    assert "All eight hard rules passed" in result["reason"]


def test_unroutable_order(order, driver, truck):
    truck["capacity_kg"] = 100

    result = find_best_pair(
        order, [driver], [truck]
    )

    assert result["status"] == "unroutable"

    assert result["blocked_rules"][
        "insufficient_weight_capacity"
    ] == 1


def test_empty_fleet(order):
    result = find_best_pair(
        order, [], []
    )

    assert result["status"] == "unroutable"
    assert result["blocked_rules"]["empty_fleet"] == 1


def test_multiple_blocked_rules(order, driver, truck):
    driver["on_duty"] = False
    truck["status"] = "maintenance"
    truck["capacity_kg"] = 100

    result = find_best_pair(
        order, [driver], [truck]
    )

    assert result["status"] == "unroutable"

    assert "driver_off_duty" in result["blocked_rules"]
    assert "truck_unavailable" in result["blocked_rules"]
    assert "insufficient_weight_capacity" in result["blocked_rules"]


def test_dictionary_order_input(order, driver, truck):
    result = find_best_pair(
        order.model_dump(),
        [driver],
        [truck],
    )

    assert result["status"] == "assigned"