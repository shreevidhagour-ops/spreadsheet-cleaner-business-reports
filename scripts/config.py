"""Central configuration for SmartSheet synthetic data generation.

Every path is resolved relative to this file, so scripts and tests work no
matter which directory they are launched from.  Every random process is driven
by the seeds defined here; changing a seed changes the data, and nothing else
in the code base introduces randomness.
"""

from __future__ import annotations

from pathlib import Path

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = PROJECT_ROOT / "data"
DEMO_DIR: Path = DATA_DIR / "demo"
VALIDATION_DIR: Path = DATA_DIR / "validation"
FIXTURES_DIR: Path = DATA_DIR / "fixtures"
METADATA_DIR: Path = DATA_DIR / "metadata"

GENERATOR_VERSION = "1.0.0"

# --------------------------------------------------------------------------- #
# Seeds (one per dataset so datasets are independent of each other)
# --------------------------------------------------------------------------- #
SEED_RETAIL = 42
SEED_STUDENTS = 7
SEED_INVENTORY = 99
SEED_RETAIL_VALIDATION = 314159  # deliberately unrelated to SEED_RETAIL
SEED_FIXTURES = 2024

# --------------------------------------------------------------------------- #
# Dataset plans.
#
# ``base_rows``   unique, initially clean records.
# ``anomalies``   how many base rows receive each anomaly.  Each anomaly is
#                 applied to its own, disjoint set of rows, so the counts are
#                 exact and can be checked against the profiler.
# ``exact_duplicates``      clean rows copied verbatim and appended.
# ``conflicting_duplicates`` clean rows re-added with the same ID but
#                 different (still valid) values.
# Final row count = base_rows + exact_duplicates + conflicting_duplicates.
# --------------------------------------------------------------------------- #
RETAIL_PLAN = {
    "base_rows": 950,
    "exact_duplicates": 50,
    "conflicting_duplicates": 0,
    "order_id_start": 100001,
    "customer_id_range": (1000, 2999),
    "date_range": ("2025-01-01", "2025-12-31"),
    "anomalies": {
        "missing": {
            "Customer_ID": 15, "Order_Date": 8, "Payment_Method": 12,
            "City": 12, "Unit_Price": 8, "Quantity": 8, "Total_Amount": 10,
        },
        "invalid": {
            ("Order_Date", "unparseable_date"): 15,
            ("Quantity", "non_positive"): 15,
            ("Total_Amount", "mismatch"): 20,
            ("Category", "non_canonical"): 30,
        },
        "whitespace": {"Product": 20, "City": 15, "Customer_ID": 10},
        "capitalization": {"Product": 20, "City": 15, "Payment_Method": 15},
    },
}

# Independent validation set: different seed, ID range, customer range,
# calendar year, size and anomaly mix.  Generated from scratch, not derived
# from the development data.
RETAIL_VALIDATION_PLAN = {
    "base_rows": 380,
    "exact_duplicates": 20,
    "conflicting_duplicates": 0,
    "order_id_start": 500001,
    "customer_id_range": (5000, 6999),
    "date_range": ("2026-01-01", "2026-12-31"),
    "anomalies": {
        "missing": {
            "Customer_ID": 6, "Order_Date": 4, "Payment_Method": 5,
            "City": 7, "Unit_Price": 5, "Quantity": 3, "Total_Amount": 6,
        },
        "invalid": {
            ("Order_Date", "unparseable_date"): 9,
            ("Quantity", "non_positive"): 7,
            ("Total_Amount", "mismatch"): 11,
            ("Category", "non_canonical"): 14,
        },
        "whitespace": {"Product": 8, "City": 9, "Customer_ID": 6},
        "capitalization": {"Product": 10, "City": 6, "Payment_Method": 8},
    },
}

STUDENT_PLAN = {
    "base_rows": 280,
    "exact_duplicates": 10,
    "conflicting_duplicates": 10,
    "date_range": ("2018-04-01", "2025-07-31"),
    "anomalies": {
        "missing": {
            "Student_Name": 5, "Subject": 6, "Attendance_Percentage": 6,
            "Fee_Paid": 5, "Admission_Date": 5,
        },
        "invalid": {
            ("Attendance_Percentage", "out_of_range"): 9,
            ("Total_Fee", "negative"): 4,
            ("Fee_Paid", "negative"): 4,
            ("Admission_Date", "unparseable_date"): 6,
            ("Fee_Status", "non_canonical"): 18,
        },
        "whitespace": {},
        "capitalization": {"Student_Name": 10, "Class": 8, "Subject": 8},
    },
}

INVENTORY_PLAN = {
    "base_rows": 480,
    "exact_duplicates": 10,
    "conflicting_duplicates": 10,
    "anomalies": {
        "missing": {
            "Product_Name": 5, "Category": 6, "Stock_Quantity": 4,
            "Unit_Cost": 5, "Supplier": 8, "Reorder_Level": 6,
        },
        "invalid": {
            ("Stock_Quantity", "negative"): 10,
            ("Unit_Cost", "non_positive"): 6,
            ("Selling_Price", "non_positive"): 5,
            ("Selling_Price", "non_numeric"): 6,
            ("Category", "non_canonical"): 25,
        },
        "whitespace": {"Product_Name": 10, "Supplier": 8},
        "capitalization": {"Product_Name": 10, "Supplier": 8},
    },
}

# Intended size windows, used by the tests ("approximately N records").
SIZE_RANGES = {
    "retail_sales": (900, 1100),
    "student_management": (270, 330),
    "inventory_management": (450, 550),
    "retail_validation": (300, 500),
}
