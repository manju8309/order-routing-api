
from typing import Literal, Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
)


Depot = Literal["DEL", "BOM", "BLR", "HYD"]

LicenceClass = Literal["LMV", "HMV"]

TruckType = Literal[
    "mini",
    "lcv",
    "14ft",
    "20ft",
    "reefer",
    "reefer_hv",
]

TruckStatus = Literal["available", "maintenance"]

Priority = Literal["express", "standard"]

PositiveNumber = Annotated[
    float,
    Field(gt=0, allow_inf_nan=False)
]

NonEmptyText = Annotated[
    str,
    Field(min_length=1, max_length=200)
]


class BaseSchema(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )

    @field_validator("*", mode="before")
    @classmethod
    def reject_boolean_numbers(cls, value, info):

        numeric_fields = {
            "hours_driven_today",
            "rating",
            "capacity_kg",
            "capacity_m3",
            "gvw_kg",
            "pickup_lat",
            "pickup_lon",
            "drop_lat",
            "drop_lon",
            "weight_kg",
            "volume_m3",
        }

        if (
            info.field_name in numeric_fields
            and isinstance(value, bool)
        ):
            raise ValueError(
                "Boolean is not a valid numeric value"
            )

        return value


class Driver(BaseSchema):

    driver_id: NonEmptyText

    name: NonEmptyText

    licence_class: LicenceClass

    hazmat_certified: StrictBool

    depot: Depot

    hours_driven_today: float = Field(
        ge=0,
        le=9
    )

    on_duty: StrictBool

    rating: float = Field(
        ge=1,
        le=5
    )


class Truck(BaseSchema):

    truck_id: NonEmptyText

    type: TruckType

    capacity_kg: PositiveNumber

    capacity_m3: PositiveNumber

    gvw_kg: PositiveNumber

    refrigerated: StrictBool

    hazmat_approved: StrictBool

    depot: Depot

    status: TruckStatus


class Order(BaseSchema):

    order_id: NonEmptyText

    customer: NonEmptyText

    pickup_lat: float = Field(
        ge=-90,
        le=90
    )

    pickup_lon: float = Field(
        ge=-180,
        le=180
    )

    drop_lat: float = Field(
        ge=-90,
        le=90
    )

    drop_lon: float = Field(
        ge=-180,
        le=180
    )

    weight_kg: PositiveNumber

    volume_m3: PositiveNumber

    temp_controlled: StrictBool

    hazmat: StrictBool

    priority: Priority


class AssignmentResponse(BaseSchema):

    order_id: str

    status: Literal[
        "assigned",
        "completed",
        "cancelled"
    ]

    driver_id: str

    truck_id: str

    depot: Depot

    distance_km: float

    estimated_hours: float

    reason: str


class RoutingFailure(BaseSchema):

    order_id: str

    status: Literal["unroutable"] = "unroutable"

    reason: str

    blocked_rules: dict[str, int]
