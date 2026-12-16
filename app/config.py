
from pathlib import Path


# Project directories
BASE_DIR = Path(__file__).resolve().parents[1]

DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "outputs"
LOG_DIR = BASE_DIR / "logs"

DB_PATH = OUTPUT_DIR / "routing.db"


# Application configuration
APP_NAME = "Furnishka Order Routing API"
APP_VERSION = "1.0.0"


# Depot coordinates: latitude, longitude
DEPOTS = {
    "DEL": (28.6139, 77.2090),
    "BOM": (19.0760, 72.8777),
    "BLR": (12.9716, 77.5946),
    "HYD": (17.3850, 78.4867),
}


# Hard routing constraints
EARTH_RADIUS_KM = 6371.0

AVERAGE_SPEED_KMPH = 40.0

HANDLING_HOURS = 0.5

MAX_DRIVING_HOURS = 9.0

MAX_PICKUP_DISTANCE_KM = 100.0

HMV_GVW_THRESHOLD_KG = 7500.0


# Accepted categorical values
LICENCE_CLASSES = {"LMV", "HMV"}

TRUCK_TYPES = {
    "mini",
    "lcv",
    "14ft",
    "20ft",
    "reefer",
    "reefer_hv",
}

TRUCK_STATUSES = {
    "available",
    "maintenance",
}

ORDER_PRIORITIES = {
    "express",
    "standard",
}

ASSIGNMENT_STATUSES = {
    "assigned",
    "completed",
    "cancelled",
}


# Batch processing priority
PRIORITY_RANK = {
    "express": 0,
    "standard": 1,
}


# SQLite concurrency configuration
DB_TIMEOUT_SECONDS = 30


# Input files
DRIVERS_FILE = DATA_DIR / "drivers.csv"
TRUCKS_FILE = DATA_DIR / "trucks.csv"
ORDERS_FILE = DATA_DIR / "orders.csv"
