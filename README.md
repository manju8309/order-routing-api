# Order Routing API

A REST API for assigning delivery orders to eligible drivers
and trucks using mandatory logistics constraints and
deterministic scoring.

## 1. Project Overview

The service automates delivery resource allocation by
evaluating available drivers and trucks against order
requirements.

The objective is to select a suitable driver-truck pair
while respecting operational constraints, improving capacity
utilization and preserving specialist resources.

### Key Features

- Single-order and batch-order routing
- Eight mandatory routing rules
- Deterministic candidate scoring
- Express-order prioritization
- Driver and truck availability management
- Duplicate assignment prevention
- Idempotent request handling
- Concurrent request handling
- Assignment cancellation and completion
- Persistent SQLite database
- CSV data validation
- Automated API documentation
- 105 passing automated tests

## 2. Technology Stack

| Technology | Purpose |
|---|---|
| Python 3.12 | Application development |
| FastAPI | REST API framework |
| Pydantic | Input validation |
| SQLite | Persistent data storage |
| Uvicorn | ASGI server |
| Pytest | Automated testing |
| HTTPX | API testing |
| Swagger UI | Interactive API documentation |
| Git | Version control |

## 3. Project Structure

```text
order_routing_api/
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── database.py
│   ├── main.py
│   ├── routing.py
│   ├── schemas.py
│   ├── seed.py
│   └── service.py
├── data/
│   ├── drivers.csv
│   ├── trucks.csv
│   └── orders.csv
├── docs/
│   └── DATA_DICTIONARY.md
├── scripts/
│   ├── generate_sample_data.py
│   └── profile_data.py
├── tests/
│   ├── __init__.py
│   ├── test_routing.py
│   ├── test_api.py
│   └── test_concurrency.py
├── .gitignore
├── ASSIGNMENT.md
├── README.md
└── requirements.txt
```

Runtime database files, generated outputs and logs are
excluded from version control.

## 4. Installation and Setup

### Prerequisites

- Python 3.12
- Git
- pip

Run the following commands from the project root directory.

### Create a virtual environment

```powershell
python -m venv .venv
```

### Activate the virtual environment

Windows:

```powershell
.\.venv\Scripts\Activate.ps1
```

Linux or macOS:

```bash
source .venv/bin/activate
```

### Install dependencies

```bash
python -m pip install -r requirements.txt
```

### Initialize the database

```bash
python -m app.seed
```

The seeding process validates the source CSV records and
initializes the fleet database.

An already initialized database preserves its existing state.

### Start the application

```bash
python -m uvicorn app.main:app --reload
```

The service runs at:

http://127.0.0.1:8000

Swagger documentation:

http://127.0.0.1:8000/docs

Health endpoint:

http://127.0.0.1:8000/health

## 5. Application Architecture

```text
Client / Swagger UI
        |
        v
FastAPI Endpoints
        |
        v
Pydantic Validation
        |
        v
Assignment Service
        |
        v
Routing Engine
        |
        v
SQLite Database
```

### Component Responsibilities

- main.py: API endpoints and HTTP response handling.
- schemas.py: Request and data validation.
- routing.py: Eligibility checks and candidate scoring.
- service.py: Assignment lifecycle and business operations.
- database.py: Database initialization and transactions.
- seed.py: CSV validation and database initialization.
- config.py: Centralized routing configuration.

## 6. Data Quality and Validation

The supplied CSV files are validated before their records
are used by the routing service.

### Data Profiling Results

| Dataset | Raw | Valid | Rejected |
|---|---:|---:|---:|
| Drivers | 30 | 30 | 0 |
| Trucks | 32 | 32 | 0 |
| Orders | 30 | 27 | 3 |
| Total | 92 | 89 | 3 |

Overall acceptance rate: 96.74%.

Invalid records are excluded rather than silently treated
as valid routing inputs.

### Order Validation

- Order ID and customer name must be non-empty.
- Latitude must be between -90 and 90.
- Longitude must be between -180 and 180.
- Weight and volume must be greater than zero.
- Numeric fields reject Boolean values.
- Non-finite numeric values are rejected.
- Temperature-controlled and hazmat fields require Booleans.
- Priority must be standard or express.
- Unexpected fields are rejected.

## 7. Mandatory Routing Rules

A driver-truck pair must satisfy all mandatory constraints
before it is considered for scoring.

| Rule | Requirement |
|---|---|
| Availability | Driver must be on duty and truck must be available. Neither can have an active assignment. |
| Capacity | Truck must support both order weight and volume. |
| Refrigeration | Temperature-controlled orders require refrigerated trucks. |
| Hazardous materials | Hazmat orders require an approved truck and certified driver. |
| Driving licence | Driver licence must satisfy the vehicle's GVW requirement. |
| Depot compatibility | Driver and truck must belong to the same depot. |
| Driving hours | Estimated trip hours must not exceed the driver's remaining daily allowance. |
| Service radius | Pickup must be within the configured depot service radius. |

A high routing score cannot override a mandatory rule.

If no eligible combination exists, the API returns an
unroutable response with the blocking rules.

## 8. Routing Scoring Strategy

After mandatory filtering, eligible driver-truck pairs
are ranked using a weighted scoring model.

### Capacity Utilization

```text
Weight utilization = Order weight / Truck weight capacity

Volume utilization = Order volume / Truck volume capacity

Capacity score =
    40 × (Weight utilization + Volume utilization) / 2
```

This encourages appropriately sized trucks instead of
unnecessarily allocating larger vehicles.

### Driver Rating

```text
Rating score = (Driver rating / 5) × Rating weight

Standard order rating weight = 20
Express order rating weight = 30
```

Express orders give greater importance to driver ratings.

### Pickup Proximity

```text
Distance score =
    20 × (1 - min(Pickup distance / Maximum pickup distance, 1))
```

This prioritizes depots closer to the pickup location.

### Remaining Driver Hours

```text
Remaining hours =
    Maximum daily hours
    - Hours already driven
    - Estimated trip hours

Hours score =
    10 × Remaining hours / Maximum daily hours
```

### Specialist Resource Penalties

| Condition | Penalty |
|---|---:|
| Hazmat-certified driver used for non-hazmat order | 10 |
| Hazmat-approved truck used for non-hazmat order | 5 |
| Refrigerated truck used for non-temperature-controlled order | 10 |
| HMV driver used for a vehicle below the configured GVW threshold | 5 |

These penalties preserve specialist resources for orders
that genuinely require them.

### Final Score

```text
Final score =
    Capacity score
    + Rating score
    + Distance score
    + Hours score
    - Specialist resource penalties
```

The highest-scoring eligible pair is selected using
deterministic tie-breaking.

The scoring model is a configurable business heuristic,
not a machine learning model or a global fleet optimizer.

## 9. API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | / | Service information |
| GET | /health | Health and database status |
| GET | /drivers | List drivers |
| GET | /trucks | List trucks |
| POST | /orders/route | Route a single order |
| POST | /orders/route-batch | Route multiple orders |
| GET | /assignments | List assignments |
| GET | /assignments/{order_id} | Assignment details |
| DELETE | /assignments/{order_id} | Cancel assignment |
| POST | /assignments/{order_id}/complete | Complete assignment |

### List Available Drivers

```bash
curl "http://127.0.0.1:8000/drivers?available_only=true"
```

### List Available Trucks

```bash
curl "http://127.0.0.1:8000/trucks?available_only=true"
```

### Route a Single Order

Endpoint:

POST /orders/route

Example request:

```json
{
  "order_id": "DEMO001",
  "customer": "Demo Customer",
  "pickup_lat": 12.9716,
  "pickup_lon": 77.5946,
  "drop_lat": 12.99,
  "drop_lon": 77.6,
  "weight_kg": 500,
  "volume_m3": 2.5,
  "temp_controlled": false,
  "hazmat": false,
  "priority": "express"
}
```

A successful response includes:

- Order ID
- Assignment status
- Selected driver ID
- Selected truck ID
- Depot
- Estimated distance
- Estimated trip hours
- Selection reasoning
- Assignment timestamps
- Idempotent replay indicator

The actual selected resources depend on the current
fleet state.

### Route Multiple Orders

Endpoint:

POST /orders/route-batch

Example request:

```json
[
  {
    "order_id": "DEMO002",
    "customer": "Standard Customer",
    "pickup_lat": 12.9716,
    "pickup_lon": 77.5946,
    "drop_lat": 12.99,
    "drop_lon": 77.6,
    "weight_kg": 300,
    "volume_m3": 1.5,
    "temp_controlled": false,
    "hazmat": false,
    "priority": "standard"
  },
  {
    "order_id": "DEMO003",
    "customer": "Express Customer",
    "pickup_lat": 12.9716,
    "pickup_lon": 77.5946,
    "drop_lat": 12.99,
    "drop_lon": 77.6,
    "weight_kg": 300,
    "volume_m3": 1.5,
    "temp_controlled": false,
    "hazmat": false,
    "priority": "express"
  }
]
```

Express orders are processed before standard orders.
Original request sequence is preserved within each priority.

The batch size must be between 1 and 100 orders.

### List Assignments

```bash
curl "http://127.0.0.1:8000/assignments"
```

Filter by status:

```bash
curl "http://127.0.0.1:8000/assignments?status=assigned"
```

### Retrieve Assignment

```bash
curl "http://127.0.0.1:8000/assignments/DEMO001"
```

### Cancel Assignment

```bash
curl -X DELETE "http://127.0.0.1:8000/assignments/DEMO001"
```

Cancellation releases the reserved driver and truck without
adding estimated trip hours to the driver.

### Complete Assignment

```bash
curl -X POST "http://127.0.0.1:8000/assignments/DEMO003/complete"
```

Completion releases the assigned resources and adds the
estimated trip hours to the driver's recorded driving hours.

These lifecycle examples assume that the corresponding
orders were successfully assigned.

## 10. HTTP Status Codes

| Code | Meaning |
|---|---|
| 200 | Successful request or idempotent replay |
| 201 | New assignment created |
| 404 | Assignment not found |
| 409 | Conflicting order ID or invalid lifecycle transition |
| 422 | Invalid input or unroutable single order |
| 503 | Database health check failure |

An unroutable order is treated as a business outcome
rather than an internal server error.

## 11. Real-World Behaviour

### Idempotency

Repeated routing requests with the same order ID and
identical order details return the existing assignment
instead of reserving additional resources.

Reusing an existing order ID with different order details
returns a conflict response.

### Concurrency

Database transactions protect resource allocation when
multiple requests attempt to reserve drivers and trucks.

Concurrent tests verify that active assignments do not
allocate the same driver or truck more than once.

### Batch Processing

Express orders receive priority.

Within each priority group, orders are processed in their
original sequence.

This provides predictable behaviour, although sequential
allocation does not guarantee a globally optimal result.

### Resource Lifecycle

```text
Assigned ---> Completed
    |
    +-------> Cancelled
```

Completed and cancelled assignments are retained for
historical tracking.

Invalid lifecycle transitions are rejected.

### Restart Persistence

SQLite stores fleet and assignment state on disk.

Restarting the application preserves existing assignments,
driver records and truck records.

A manual restart verification confirmed that all three
tables retained their state.

## 12. Automated Testing

Run the complete test suite:

```bash
python -m pytest tests/ -v
```

### Test Results

| Test Category | Passed |
|---|---:|
| Routing engine tests | 37 |
| API integration tests | 59 |
| Concurrency tests | 9 |
| Total | 105 |

Latest observed result:

```text
105 passed, 1 warning in 4.35s
```

The warning concerns a TestClient dependency deprecation.
It did not cause any test failures.

### Test Coverage Areas

- Mandatory routing constraints
- Distance and trip estimation
- Capacity boundaries
- Specialist resource preservation
- Express priority scoring
- Deterministic selection
- Invalid request validation
- Idempotent retries
- Conflicting order IDs
- Batch processing
- Resource exhaustion
- Cancellation and completion
- Concurrent resource allocation
- Database integrity

### Manual Concurrency Verification

| Metric | Result |
|---|---:|
| Concurrent requests | 10 |
| Successfully assigned | 5 |
| Unroutable requests | 5 |
| Duplicate driver allocations | 0 |
| Duplicate truck allocations | 0 |
| Server errors | 0 |

The five unroutable responses occurred when no eligible
driver-truck combination was available under the mandatory
routing constraints.

Database integrity check: OK.

## 13. Design Decisions and Assumptions

- SQLite was selected for simplicity and persistent local
  storage without requiring an external database server.

- Mandatory eligibility rules are evaluated before scoring.

- Scoring weights represent configurable operational
  preferences rather than statistically learned parameters.

- Distance and trip duration are estimates, not live
  navigation or traffic predictions.

- Each active assignment reserves one driver and one truck.

- Batch routing prioritizes express orders rather than
  performing global optimization.

- Invalid data is rejected instead of silently inventing
  missing operational values.

## 14. Limitations and Future Improvements

With additional development time, the following
improvements could be considered:

- PostgreSQL for larger-scale concurrent workloads.
- Real-time road distance and traffic integration.
- Global batch optimization.
- Authentication and role-based access control.
- Automated daily driving-hour reset policies.
- Structured monitoring and operational metrics.
- Docker-based deployment.
- CI pipeline for automated testing.
- Larger-scale load and performance testing.

The current implementation focuses on correctness,
predictability, resource safety and maintainability
within the scope of the assessment.