"""Ready-made schemas and cleaning configurations for SmartSheet's three
dataset types: retail sales, student management and inventory management.

These encode the dataset-specific business rules (for example "Quantity must
be greater than 0" for retail, "zero stock is valid" for inventory).  The
generic engine assumes none of them.

The vocabularies below mirror ``scripts/schemas.py`` (the Phase 1 generator).
They are copied rather than imported so the engine does not depend on the
data-generation scripts; ``tests/test_presets.py`` fails if the two drift.

Applied to the Phase 1 datasets, each preset reproduces the expected cleaning
results recorded in ``data/metadata/*_metadata.json``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import pandas as pd

from .data_cleaner import CleaningConfig, MissingValueRule
from .schema import (
    ISO_DATE,
    CalculatedColumn,
    ColumnComparison,
    DatasetSchema,
    DateRule,
    NumericRule,
)

UNKNOWN = "Unknown"

# --------------------------------------------------------------------------- #
# Vocabularies
# --------------------------------------------------------------------------- #
RETAIL_COLUMNS = (
    "Order_ID", "Order_Date", "Customer_ID", "Product", "Category",
    "Quantity", "Unit_Price", "Total_Amount", "Payment_Method", "City",
)
RETAIL_CATEGORIES = ("Electronics", "Clothing", "Home & Kitchen", "Groceries", "Sports")
RETAIL_PRODUCTS = (
    "Wireless Mouse", "USB-C Charger", "Bluetooth Speaker", "Laptop Stand",
    "Noise Cancelling Headphones", "Cotton T-Shirt", "Denim Jeans", "Running Shoes",
    "Wool Sweater", "Rain Jacket", "Steel Water Bottle", "Non-Stick Pan",
    "Ceramic Mug Set", "Table Lamp", "Storage Box", "Basmati Rice 5kg", "Olive Oil 1L",
    "Green Tea 100 Bags", "Almonds 500g", "Breakfast Cereal", "Yoga Mat", "Football",
    "Badminton Racket", "Dumbbell Pair 5kg", "Skipping Rope",
)
RETAIL_CATEGORY_MAPPING = {
    "electronics": "Electronics", "ELECTRONICS": "Electronics",
    "Electronic": "Electronics", "Elec": "Electronics",
    "clothing": "Clothing", "Clothes": "Clothing", "Apparel": "Clothing",
    "CLOTHING": "Clothing",
    "Home and Kitchen": "Home & Kitchen", "home & kitchen": "Home & Kitchen",
    "Home/Kitchen": "Home & Kitchen",
    "Grocery": "Groceries", "groceries": "Groceries", "Food & Grocery": "Groceries",
    "Sport": "Sports", "sports": "Sports", "Sports & Outdoors": "Sports",
}
PAYMENT_METHODS = ("Cash", "Credit Card", "Debit Card", "UPI", "Net Banking", "Wallet")
CITIES = ("Mumbai", "Delhi", "Bengaluru", "Chennai", "Hyderabad",
          "Pune", "Kolkata", "Jaipur", "Ahmedabad", "Lucknow")

STUDENT_COLUMNS = (
    "Student_ID", "Student_Name", "Class", "Subject", "Attendance_Percentage",
    "Total_Fee", "Fee_Paid", "Fee_Status", "Admission_Date",
)
CLASSES = ("Grade 6", "Grade 7", "Grade 8", "Grade 9", "Grade 10", "Grade 11", "Grade 12")
SUBJECTS = ("Mathematics", "Science", "English", "History", "Geography", "Computer Science")
FEE_STATUSES = ("Paid", "Partial", "Unpaid")
FEE_STATUS_MAPPING = {
    "paid": "Paid", "PAID": "Paid", "Fully Paid": "Paid", "Complete": "Paid",
    "partial": "Partial", "PARTIAL": "Partial", "Partially Paid": "Partial",
    "Part Paid": "Partial",
    "unpaid": "Unpaid", "UNPAID": "Unpaid", "Pending": "Unpaid", "Due": "Unpaid",
    "Not Paid": "Unpaid",
}

INVENTORY_COLUMNS = (
    "Product_ID", "Product_Name", "Category", "Stock_Quantity",
    "Unit_Cost", "Selling_Price", "Supplier", "Reorder_Level",
)
INVENTORY_CATEGORIES = ("Electronics", "Stationery", "Furniture", "Hardware", "Cleaning Supplies")
_INVENTORY_ADJECTIVES = ("Compact", "Heavy-Duty", "Premium", "Eco", "Classic", "Portable",
                         "Ergonomic", "Deluxe")
_INVENTORY_NOUNS = (
    "LED Monitor", "Power Bank", "USB Hub", "Desk Fan", "Webcam",
    "Notebook", "Gel Pen Set", "Stapler", "Desk Organizer", "Sticky Notes",
    "Office Chair", "Bookshelf", "Filing Cabinet", "Standing Desk", "Side Table",
    "Drill Set", "Toolbox", "Measuring Tape", "Wrench Set", "Utility Knife",
    "Floor Cleaner", "Microfiber Cloth", "Mop Kit", "Hand Sanitizer", "Trash Bags",
)
INVENTORY_PRODUCT_NAMES = tuple(f"{a} {n}" for n in _INVENTORY_NOUNS for a in _INVENTORY_ADJECTIVES)
INVENTORY_CATEGORY_MAPPING = {
    "electronics": "Electronics", "Electronic Goods": "Electronics", "ELECTRONICS": "Electronics",
    "Stationary": "Stationery", "stationery": "Stationery", "Office Supplies": "Stationery",
    "furniture": "Furniture", "Furnitures": "Furniture", "FURNITURE": "Furniture",
    "hardware": "Hardware", "Tools & Hardware": "Hardware", "HW": "Hardware",
    "Cleaning": "Cleaning Supplies", "cleaning supplies": "Cleaning Supplies",
    "Cleaning Supply": "Cleaning Supplies",
}
SUPPLIERS = ("Apex Supply Co.", "Bluegate Wholesale", "Cedar Line Traders",
             "Delta Peak Distributors", "Evergreen Sourcing", "Falcon Ridge Imports")

# --------------------------------------------------------------------------- #
# Business rules (shared by validation and cleaning)
# --------------------------------------------------------------------------- #
POSITIVE = NumericRule(min_value=0, min_inclusive=False)
POSITIVE_WHOLE = NumericRule(min_value=0, min_inclusive=False, integer_only=True)
NON_NEGATIVE_WHOLE = NumericRule(min_value=0, integer_only=True)
PERCENTAGE = NumericRule(min_value=0, max_value=100)
ISO_ONLY = DateRule(formats=(ISO_DATE,))

_RETAIL_NUMERIC = {"Quantity": POSITIVE_WHOLE, "Unit_Price": POSITIVE, "Total_Amount": NumericRule()}
_RETAIL_TOTAL = CalculatedColumn("Total_Amount", ("Quantity", "Unit_Price"), tolerance=0.01)

_STUDENT_NUMERIC = {"Attendance_Percentage": PERCENTAGE,
                    "Total_Fee": NumericRule(min_value=0), "Fee_Paid": NumericRule(min_value=0)}
_STUDENT_FEE_RULE = ColumnComparison("Fee_Paid", "<=", "Total_Fee")

_INVENTORY_NUMERIC = {"Stock_Quantity": NON_NEGATIVE_WHOLE, "Unit_Cost": POSITIVE,
                      "Selling_Price": POSITIVE, "Reorder_Level": NumericRule(min_value=0)}


@dataclass(frozen=True)
class DatasetPreset:
    """Schema + cleaning config + business summary for one dataset type."""

    key: str
    title: str
    schema: DatasetSchema
    cleaning: CleaningConfig
    summary: Callable[[pd.DataFrame], object]
    description: str = ""


def _retail_preset() -> DatasetPreset:
    from .data_analyzer import retail_sales_summary
    schema = DatasetSchema(
        name="retail_sales", required_columns=RETAIL_COLUMNS, id_column="Order_ID",
        numeric_columns=dict(_RETAIL_NUMERIC), date_columns={"Order_Date": ISO_ONLY},
        allowed_values={"Category": RETAIL_CATEGORIES, "Product": RETAIL_PRODUCTS,
                        "City": CITIES, "Payment_Method": PAYMENT_METHODS},
        calculated_columns=(_RETAIL_TOTAL,),
    )
    cleaning = CleaningConfig(
        category_mappings={"Category": RETAIL_CATEGORY_MAPPING},
        canonical_values={"Category": RETAIL_CATEGORIES, "Product": RETAIL_PRODUCTS,
                          "City": CITIES, "Payment_Method": PAYMENT_METHODS},
        numeric_columns=dict(_RETAIL_NUMERIC),
        date_columns={"Order_Date": ISO_ONLY},
        invalid_actions={"Quantity": "remove_row", "Unit_Price": "remove_row",
                         "Order_Date": "remove_row", "Total_Amount": "set_missing"},
        missing_values={
            "Order_Date": MissingValueRule("drop_row"),
            "Quantity": MissingValueRule("drop_row"),
            "Unit_Price": MissingValueRule("drop_row"),
            "Customer_ID": MissingValueRule("fill_value", UNKNOWN),
            "Payment_Method": MissingValueRule("fill_value", UNKNOWN),
            "City": MissingValueRule("fill_value", UNKNOWN),
        },
        calculated_columns=(_RETAIL_TOTAL,),
    )
    return DatasetPreset("retail", "Retail sales", schema, cleaning, retail_sales_summary,
                         "Orders with quantity, price, total, payment method and city.")


def _student_preset() -> DatasetPreset:
    from .data_analyzer import student_summary
    schema = DatasetSchema(
        name="student_management", required_columns=STUDENT_COLUMNS, id_column="Student_ID",
        numeric_columns=dict(_STUDENT_NUMERIC), date_columns={"Admission_Date": ISO_ONLY},
        allowed_values={"Class": CLASSES, "Subject": SUBJECTS, "Fee_Status": FEE_STATUSES},
        comparisons=(_STUDENT_FEE_RULE,),
    )
    cleaning = CleaningConfig(
        category_mappings={"Fee_Status": FEE_STATUS_MAPPING},
        canonical_values={"Class": CLASSES, "Subject": SUBJECTS, "Fee_Status": FEE_STATUSES},
        capitalization={"Student_Name": "title"},
        id_column="Student_ID", remove_repeated_ids=True,
        numeric_columns=dict(_STUDENT_NUMERIC),
        date_columns={"Admission_Date": ISO_ONLY},
        default_invalid_action="remove_row",
        comparisons=(_STUDENT_FEE_RULE,),
        missing_values={
            "Student_Name": MissingValueRule("drop_row"),
            "Total_Fee": MissingValueRule("drop_row"),
            "Fee_Paid": MissingValueRule("drop_row"),
            "Admission_Date": MissingValueRule("drop_row"),
            "Subject": MissingValueRule("fill_value", UNKNOWN),
            # Missing attendance is kept and left out of averages.
        },
    )
    return DatasetPreset("students", "Student management", schema, cleaning, student_summary,
                         "Students with class, subject, attendance and fees.")


def _inventory_preset() -> DatasetPreset:
    from .data_analyzer import inventory_summary
    schema = DatasetSchema(
        name="inventory_management", required_columns=INVENTORY_COLUMNS, id_column="Product_ID",
        numeric_columns=dict(_INVENTORY_NUMERIC),
        allowed_values={"Category": INVENTORY_CATEGORIES, "Product_Name": INVENTORY_PRODUCT_NAMES,
                        "Supplier": SUPPLIERS},
    )
    cleaning = CleaningConfig(
        category_mappings={"Category": INVENTORY_CATEGORY_MAPPING},
        canonical_values={"Category": INVENTORY_CATEGORIES,
                          "Product_Name": INVENTORY_PRODUCT_NAMES, "Supplier": SUPPLIERS},
        id_column="Product_ID", remove_repeated_ids=True,
        numeric_columns=dict(_INVENTORY_NUMERIC),
        invalid_actions={"Stock_Quantity": "remove_row", "Unit_Cost": "remove_row",
                         "Selling_Price": "remove_row", "Reorder_Level": "set_missing"},
        missing_values={
            "Product_Name": MissingValueRule("drop_row"),
            "Stock_Quantity": MissingValueRule("drop_row"),
            "Unit_Cost": MissingValueRule("drop_row"),
            "Selling_Price": MissingValueRule("drop_row"),
            "Category": MissingValueRule("fill_value", UNKNOWN),
            "Supplier": MissingValueRule("fill_value", UNKNOWN),
            # Missing Reorder_Level is kept; such rows are skipped in reorder checks.
        },
    )
    return DatasetPreset("inventory", "Inventory management", schema, cleaning,
                         inventory_summary, "Products with stock, cost, price and supplier.")


_BUILDERS = {"retail": _retail_preset, "students": _student_preset,
             "inventory": _inventory_preset}


def get_preset(key: str) -> DatasetPreset:
    """Return a fresh preset by key: ``retail``, ``students`` or ``inventory``."""
    try:
        return _BUILDERS[key]()
    except KeyError:
        raise KeyError(f"Unknown preset {key!r}; choose from {', '.join(_BUILDERS)}.") from None


def available_presets() -> list[str]:
    return list(_BUILDERS)


def detect_preset(columns) -> str | None:
    """Best-matching preset key for a set of column names, or None.

    A preset matches when at least 75% of its columns are present; the
    highest match wins.
    """
    present = {str(c).strip() for c in columns}
    best, best_score = None, 0.0
    for key, cols in (("retail", RETAIL_COLUMNS), ("students", STUDENT_COLUMNS),
                      ("inventory", INVENTORY_COLUMNS)):
        score = len(present & set(cols)) / len(cols)
        if score > best_score:
            best, best_score = key, score
    return best if best_score >= 0.75 else None
