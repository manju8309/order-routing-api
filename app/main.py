
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from app.config import APP_NAME, APP_VERSION
from app.database import init_db, database_status
from app.schemas import Order

from app.service import (
    get_drivers,
    get_trucks,
    route_order,
    route_batch,
    get_assignments,
    get_assignment,
    cancel_assignment,
    complete_assignment,
    AssignmentNotFound,
    AssignmentConflict,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize and verify the database on startup."""

    init_db()

    status = database_status()

    if status["integrity"] != "ok":
        raise RuntimeError(
            "Database integrity check failed."
        )

    if (
        status["counts"]["drivers"] == 0
        or status["counts"]["trucks"] == 0
    ):
        raise RuntimeError(
            "Fleet data is missing. "
            "Run python -m app.seed first."
        )

    yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description=(
        "Order routing service for selecting "
        "eligible driver and truck combinations "
        "using mandatory logistics constraints "
        "and deterministic scoring."
    ),
    lifespan=lifespan,
)


@app.exception_handler(AssignmentNotFound)
async def assignment_not_found_handler(request, exc):

    return JSONResponse(
        status_code=404,
        content={
            "status": "not_found",
            "reason": str(exc),
        },
    )


@app.exception_handler(AssignmentConflict)
async def assignment_conflict_handler(request, exc):

    return JSONResponse(
        status_code=409,
        content={
            "status": "conflict",
            "reason": str(exc),
        },
    )


@app.get("/", tags=["System"])
def root():

    return {
        "service": APP_NAME,
        "version": APP_VERSION,
        "documentation": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["System"])
def health():

    status = database_status()

    if status["integrity"] != "ok":

        raise HTTPException(
            status_code=503,
            detail="Database integrity check failed."
        )

    return {
        "status": "healthy",
        "service": APP_NAME,
        "version": APP_VERSION,
        "database": "connected",
        "integrity": status["integrity"],
        "drivers": status["counts"]["drivers"],
        "trucks": status["counts"]["trucks"],
        "assignments": status["counts"]["assignments"],
    }


@app.get("/drivers", tags=["Fleet"])
def list_drivers(
    available_only: bool = Query(
        False,
        description="Return available drivers only."
    )
):

    drivers = get_drivers(
        available_only=available_only
    )

    return {
        "count": len(drivers),
        "drivers": drivers,
    }


@app.get("/trucks", tags=["Fleet"])
def list_trucks(
    available_only: bool = Query(
        False,
        description="Return available trucks only."
    )
):

    trucks = get_trucks(
        available_only=available_only
    )

    return {
        "count": len(trucks),
        "trucks": trucks,
    }


@app.post(
    "/orders/route",
    tags=["Routing"],
    responses={
        201: {"description": "Assignment created"},
        200: {"description": "Existing assignment"},
        409: {"description": "Conflicting order ID"},
        422: {"description": "Invalid or unroutable order"},
    },
)
def route_single_order(order: Order):

    result = route_order(order)

    if result["status"] == "unroutable":

        return JSONResponse(
            status_code=422,
            content=result,
        )

    if result.get("idempotent_replay"):

        return JSONResponse(
            status_code=200,
            content=result,
        )

    return JSONResponse(
        status_code=201,
        content=result,
    )


@app.post(
    "/orders/route-batch",
    tags=["Routing"]
)
def route_multiple_orders(orders: list[Order]):

    if not orders:

        raise HTTPException(
            status_code=422,
            detail="Batch must contain at least one order."
        )

    if len(orders) > 100:

        raise HTTPException(
            status_code=422,
            detail="Maximum batch size is 100 orders."
        )

    return route_batch(orders)


@app.get("/assignments", tags=["Assignments"])
def list_assignments(
    status: Literal[
        "assigned",
        "completed",
        "cancelled"
    ] | None = None
):

    assignments = get_assignments(
        status=status
    )

    return {
        "count": len(assignments),
        "assignments": assignments,
    }


@app.get(
    "/assignments/{order_id}",
    tags=["Assignments"]
)
def assignment_details(order_id: str):

    return get_assignment(order_id)


@app.delete(
    "/assignments/{order_id}",
    tags=["Assignments"]
)
def cancel_order(order_id: str):

    return cancel_assignment(order_id)


@app.post(
    "/assignments/{order_id}/complete",
    tags=["Assignments"]
)
def complete_order(order_id: str):

    return complete_assignment(order_id)
