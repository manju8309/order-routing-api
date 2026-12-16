
import math

from collections import Counter

from app.config import (
    DEPOTS,
    EARTH_RADIUS_KM,
    AVERAGE_SPEED_KMPH,
    HANDLING_HOURS,
    MAX_DRIVING_HOURS,
    MAX_PICKUP_DISTANCE_KM,
    HMV_GVW_THRESHOLD_KG,
)

from app.schemas import Order


def haversine_distance(lat1, lon1, lat2, lon2):
    """Calculate straight-line distance in kilometres."""

    lat1, lon1, lat2, lon2 = map(
        math.radians,
        [lat1, lon1, lat2, lon2]
    )

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    a = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(delta_lon / 2) ** 2
    )

    a = min(1.0, max(0.0, a))

    return (
        2
        * EARTH_RADIUS_KM
        * math.asin(math.sqrt(a))
    )


def estimate_trip(order, depot):
    """Calculate total distance and estimated trip hours."""

    depot_lat, depot_lon = DEPOTS[depot]

    pickup_distance = haversine_distance(
        depot_lat,
        depot_lon,
        order.pickup_lat,
        order.pickup_lon
    )

    delivery_distance = haversine_distance(
        order.pickup_lat,
        order.pickup_lon,
        order.drop_lat,
        order.drop_lon
    )

    total_distance = (
        pickup_distance + delivery_distance
    )

    estimated_hours = (
        total_distance / AVERAGE_SPEED_KMPH
        + HANDLING_HOURS
    )

    return {
        "pickup_distance_km": pickup_distance,
        "delivery_distance_km": delivery_distance,
        "distance_km": total_distance,
        "estimated_hours": estimated_hours,
    }


def check_pair(
    order,
    driver,
    truck,
    busy_drivers=None,
    busy_trucks=None
):
    """Evaluate every mandatory routing constraint."""

    busy_drivers = busy_drivers or set()
    busy_trucks = busy_trucks or set()

    blocked = []

    # Rule 1: Resource availability

    if truck["status"] != "available":
        blocked.append("truck_unavailable")

    if not driver["on_duty"]:
        blocked.append("driver_off_duty")

    if driver["driver_id"] in busy_drivers:
        blocked.append("driver_already_assigned")

    if truck["truck_id"] in busy_trucks:
        blocked.append("truck_already_assigned")

    # Rule 2: Weight and volume capacity

    if truck["capacity_kg"] < order.weight_kg:
        blocked.append("insufficient_weight_capacity")

    if truck["capacity_m3"] < order.volume_m3:
        blocked.append("insufficient_volume_capacity")

    # Rule 3: Refrigeration

    if (
        order.temp_controlled
        and not truck["refrigerated"]
    ):
        blocked.append("refrigeration_required")

    # Rule 4: Hazardous goods

    if order.hazmat:

        if not truck["hazmat_approved"]:
            blocked.append("truck_hazmat_approval_required")

        if not driver["hazmat_certified"]:
            blocked.append("driver_hazmat_certificate_required")

    # Rule 5: Heavy vehicle licence

    if (
        truck["gvw_kg"] > HMV_GVW_THRESHOLD_KG
        and driver["licence_class"] != "HMV"
    ):
        blocked.append("hmv_licence_required")

    # Rule 6: Same depot

    if driver["depot"] != truck["depot"]:
        blocked.append("depot_mismatch")

    trip = estimate_trip(
        order,
        truck["depot"]
    )

    # Rule 7: Maximum daily driving hours

    total_hours = (
        driver["hours_driven_today"]
        + trip["estimated_hours"]
    )

    if total_hours > MAX_DRIVING_HOURS:
        blocked.append("daily_driving_limit_exceeded")

    # Rule 8: Pickup radius

    if (
        trip["pickup_distance_km"]
        > MAX_PICKUP_DISTANCE_KM
    ):
        blocked.append("pickup_outside_service_radius")

    return blocked, trip


def score_pair(order, driver, truck, trip):
    """Rank valid pairs using dispatcher-friendly criteria."""

    weight_utilization = (
        order.weight_kg / truck["capacity_kg"]
    )

    volume_utilization = (
        order.volume_m3 / truck["capacity_m3"]
    )

    utilization = (
        weight_utilization + volume_utilization
    ) / 2

    # Prefer appropriately sized trucks.
    capacity_score = utilization * 40

    # Prefer highly rated drivers.
    rating_weight = (
        50 if order.priority == "express" else 20
    )

    rating_score = (
        driver["rating"] / 5
    ) * rating_weight

    # Prefer depots closer to the pickup.
    distance_score = 20 * (
        1 - min(
            trip["pickup_distance_km"]
            / MAX_PICKUP_DISTANCE_KM,
            1
        )
    )

    # Preserve drivers with more remaining hours.
    remaining_hours = (
        MAX_DRIVING_HOURS
        - driver["hours_driven_today"]
        - trip["estimated_hours"]
    )

    hours_score = (
        remaining_hours / MAX_DRIVING_HOURS
    ) * 10

    # Avoid wasting specialist resources.
    penalty = 0

    if (
        not order.hazmat
        and driver["hazmat_certified"]
    ):
        penalty += 10

    if (
        not order.hazmat
        and truck["hazmat_approved"]
    ):
        penalty += 5

    if (
        not order.temp_controlled
        and truck["refrigerated"]
    ):
        penalty += 10

    if (
        truck["gvw_kg"] <= HMV_GVW_THRESHOLD_KG
        and driver["licence_class"] == "HMV"
    ):
        penalty += 5

    score = (
        capacity_score
        + rating_score
        + distance_score
        + hours_score
        - penalty
    )

    return {
        "score": score,
        "weight_utilization": weight_utilization,
        "volume_utilization": volume_utilization,
        "remaining_hours": remaining_hours,
        "specialist_penalty": penalty,
    }


def find_best_pair(
    order,
    drivers,
    trucks,
    busy_drivers=None,
    busy_trucks=None
):
    """Find the highest-scoring valid driver-truck pair."""

    if not isinstance(order, Order):
        order = Order.model_validate(order)

    busy_drivers = busy_drivers or set()
    busy_trucks = busy_trucks or set()

    candidates = []
    blocked_rules = Counter()

    for driver in drivers:

        for truck in trucks:

            blocked, trip = check_pair(
                order,
                driver,
                truck,
                busy_drivers,
                busy_trucks
            )

            if blocked:

                blocked_rules.update(blocked)

                continue

            scoring = score_pair(
                order,
                driver,
                truck,
                trip
            )

            candidates.append({
                "driver": driver,
                "truck": truck,
                "trip": trip,
                "scoring": scoring,
            })

    if not candidates:

        if not blocked_rules:
            blocked_rules["empty_fleet"] = 1

        return {
            "order_id": order.order_id,
            "status": "unroutable",
            "reason": (
                "No driver-truck pair satisfies "
                "all mandatory routing rules."
            ),
            "blocked_rules": dict(
                blocked_rules.most_common()
            ),
        }

    # Deterministic tie-breaking.
    candidates.sort(
        key=lambda candidate: (
            -candidate["scoring"]["score"],
            candidate["trip"]["distance_km"],
            -candidate["driver"]["rating"],
            candidate["driver"]["driver_id"],
            candidate["truck"]["truck_id"],
        )
    )

    best = candidates[0]

    driver = best["driver"]
    truck = best["truck"]
    trip = best["trip"]
    scoring = best["scoring"]

    reason = (
        f"Selected highest-scoring valid pair "
        f"among {len(candidates)} candidates. "
        f"All eight hard rules passed. "
        f"Driver rating: {driver['rating']:.1f}/5. "
        f"Weight utilization: "
        f"{scoring['weight_utilization']:.1%}. "
        f"Volume utilization: "
        f"{scoring['volume_utilization']:.1%}. "
        f"Pickup distance: "
        f"{trip['pickup_distance_km']:.2f} km. "
        f"Remaining driver hours after trip: "
        f"{scoring['remaining_hours']:.2f}. "
        f"Specialist resource penalty: "
        f"{scoring['specialist_penalty']}. "
        f"Routing score: {scoring['score']:.2f}."
    )

    return {
        "order_id": order.order_id,
        "status": "assigned",
        "driver_id": driver["driver_id"],
        "truck_id": truck["truck_id"],
        "depot": truck["depot"],
        "distance_km": trip["distance_km"],
        "estimated_hours": trip["estimated_hours"],
        "reason": reason,
    }


if __name__ == "__main__":

    import json

    from app.config import OUTPUT_DIR
    from app.database import read_connection

    with read_connection() as conn:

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

        active = conn.execute(
            """
            SELECT driver_id, truck_id
            FROM assignments
            WHERE status = 'assigned'
            """
        ).fetchall()

        busy_drivers = {
            row["driver_id"] for row in active
        }

        busy_trucks = {
            row["truck_id"] for row in active
        }

    with open(
        OUTPUT_DIR / "valid_orders.json",
        encoding="utf-8"
    ) as file:

        orders = json.load(file)

    print("\nROUTING ENGINE VERIFICATION")
    print("=" * 60)

    print(f"Drivers loaded: {len(drivers)}")
    print(f"Trucks loaded: {len(trucks)}")
    print(f"Valid orders loaded: {len(orders)}")

    assigned = 0
    unroutable = 0

    for data in orders:

        result = find_best_pair(
            data,
            drivers,
            trucks,
            busy_drivers,
            busy_trucks
        )

        print("\n" + "-" * 60)

        print(json.dumps(result, indent=4))

        if result["status"] == "assigned":
            assigned += 1
        else:
            unroutable += 1

    print("\nROUTING SUMMARY")
    print("=" * 60)

    print(f"Total orders evaluated: {len(orders)}")
    print(f"Individually routable orders: {assigned}")
    print(f"Unroutable orders: {unroutable}")

    print("No database assignments were created.")

    print("\nROUTING ENGINE COMPLETED SUCCESSFULLY")
