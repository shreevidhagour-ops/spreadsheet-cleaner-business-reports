"""Column schemas and canonical vocabularies for every dataset.

These definitions are the single source of truth for what "clean" looks like:
the generators draw values from them, and the profiler / reference cleaner in
``rules.py`` uses them to recognise and repair deviations.

All product, supplier and person names are invented for this project.
"""

from __future__ import annotations

DATE_FORMAT = "%Y-%m-%d"

# --------------------------------------------------------------------------- #
# Retail sales
# --------------------------------------------------------------------------- #
RETAIL_COLUMNS = [
    "Order_ID", "Order_Date", "Customer_ID", "Product", "Category",
    "Quantity", "Unit_Price", "Total_Amount", "Payment_Method", "City",
]

# Category -> [(product, unit price in INR)]
RETAIL_CATALOG: dict[str, list[tuple[str, float]]] = {
    "Electronics": [
        ("Wireless Mouse", 799.0), ("USB-C Charger", 1199.0),
        ("Bluetooth Speaker", 2499.0), ("Laptop Stand", 1599.0),
        ("Noise Cancelling Headphones", 5999.0),
    ],
    "Clothing": [
        ("Cotton T-Shirt", 499.0), ("Denim Jeans", 1499.0),
        ("Running Shoes", 2999.0), ("Wool Sweater", 1899.0),
        ("Rain Jacket", 2299.0),
    ],
    "Home & Kitchen": [
        ("Steel Water Bottle", 399.0), ("Non-Stick Pan", 1299.0),
        ("Ceramic Mug Set", 699.0), ("Table Lamp", 1099.0),
        ("Storage Box", 349.0),
    ],
    "Groceries": [
        ("Basmati Rice 5kg", 649.0), ("Olive Oil 1L", 899.0),
        ("Green Tea 100 Bags", 299.0), ("Almonds 500g", 549.0),
        ("Breakfast Cereal", 249.0),
    ],
    "Sports": [
        ("Yoga Mat", 899.0), ("Football", 749.0),
        ("Badminton Racket", 1399.0), ("Dumbbell Pair 5kg", 1799.0),
        ("Skipping Rope", 199.0),
    ],
}
RETAIL_CATEGORIES = list(RETAIL_CATALOG)
RETAIL_PRODUCTS = [p for items in RETAIL_CATALOG.values() for p, _ in items]

# Non-canonical spellings injected into Category, and how cleaning maps them.
RETAIL_CATEGORY_VARIANTS: dict[str, list[str]] = {
    "Electronics": ["electronics", "ELECTRONICS", "Electronic", "Elec"],
    "Clothing": ["clothing", "Clothes", "Apparel", "CLOTHING"],
    "Home & Kitchen": ["Home and Kitchen", "home & kitchen", "Home/Kitchen"],
    "Groceries": ["Grocery", "groceries", "Food & Grocery"],
    "Sports": ["Sport", "sports", "Sports & Outdoors"],
}

PAYMENT_METHODS = ["Cash", "Credit Card", "Debit Card", "UPI", "Net Banking", "Wallet"]
CITIES = [
    "Mumbai", "Delhi", "Bengaluru", "Chennai", "Hyderabad",
    "Pune", "Kolkata", "Jaipur", "Ahmedabad", "Lucknow",
]

# Strings used for invalid dates (calendar-impossible or not dates at all).
INVALID_DATE_STRINGS = [
    "2025-02-30", "2025-13-01", "2025-04-31", "31/31/2025",
    "not a date", "TBD", "0000-00-00", "2025/00/15",
]

# --------------------------------------------------------------------------- #
# Student management
# --------------------------------------------------------------------------- #
STUDENT_COLUMNS = [
    "Student_ID", "Student_Name", "Class", "Subject",
    "Attendance_Percentage", "Total_Fee", "Fee_Paid", "Fee_Status",
    "Admission_Date",
]

# Annual fee per class (INR).
CLASS_FEES: dict[str, int] = {
    "Grade 6": 42000, "Grade 7": 44000, "Grade 8": 46000, "Grade 9": 50000,
    "Grade 10": 54000, "Grade 11": 60000, "Grade 12": 64000,
}
CLASSES = list(CLASS_FEES)
SUBJECTS = ["Mathematics", "Science", "English", "History", "Geography", "Computer Science"]
FEE_STATUSES = ["Paid", "Partial", "Unpaid"]
FEE_STATUS_VARIANTS: dict[str, list[str]] = {
    "Paid": ["paid", "PAID", "Fully Paid", "Complete"],
    "Partial": ["partial", "PARTIAL", "Partially Paid", "Part Paid"],
    "Unpaid": ["unpaid", "UNPAID", "Pending", "Due", "Not Paid"],
}

# Syllables for invented names.  Combined at random they produce names such
# as "Velor Tamikan"; none are drawn from real-person datasets.
NAME_SYLLABLES = [
    "ar", "ve", "lo", "bren", "ta", "mi", "ra", "zo", "el", "an", "dor",
    "ki", "sa", "vin", "the", "ol", "ri", "ka", "ny", "mar", "eth", "ul",
    "is", "qua", "fen", "gor", "lys", "pa", "tor", "wen",
]

# --------------------------------------------------------------------------- #
# Inventory management
# --------------------------------------------------------------------------- #
INVENTORY_COLUMNS = [
    "Product_ID", "Product_Name", "Category", "Stock_Quantity",
    "Unit_Cost", "Selling_Price", "Supplier", "Reorder_Level",
]

INVENTORY_ADJECTIVES = [
    "Compact", "Heavy-Duty", "Premium", "Eco", "Classic", "Portable",
    "Ergonomic", "Deluxe",
]
# Category -> [(noun, (min unit cost, max unit cost))]
INVENTORY_CATALOG: dict[str, list[tuple[str, tuple[float, float]]]] = {
    "Electronics": [
        ("LED Monitor", (6000, 14000)), ("Power Bank", (700, 1800)),
        ("USB Hub", (300, 900)), ("Desk Fan", (900, 2200)),
        ("Webcam", (1200, 3500)),
    ],
    "Stationery": [
        ("Notebook", (30, 120)), ("Gel Pen Set", (60, 250)),
        ("Stapler", (80, 300)), ("Desk Organizer", (200, 700)),
        ("Sticky Notes", (25, 90)),
    ],
    "Furniture": [
        ("Office Chair", (3500, 9000)), ("Bookshelf", (2500, 7000)),
        ("Filing Cabinet", (3000, 8000)), ("Standing Desk", (9000, 22000)),
        ("Side Table", (1200, 3500)),
    ],
    "Hardware": [
        ("Drill Set", (1500, 4500)), ("Toolbox", (600, 1800)),
        ("Measuring Tape", (80, 300)), ("Wrench Set", (500, 1600)),
        ("Utility Knife", (60, 250)),
    ],
    "Cleaning Supplies": [
        ("Floor Cleaner", (90, 300)), ("Microfiber Cloth", (40, 150)),
        ("Mop Kit", (300, 900)), ("Hand Sanitizer", (50, 200)),
        ("Trash Bags", (60, 220)),
    ],
}
INVENTORY_CATEGORIES = list(INVENTORY_CATALOG)
INVENTORY_PRODUCT_NAMES = [
    f"{adj} {noun}"
    for items in INVENTORY_CATALOG.values()
    for noun, _ in items
    for adj in INVENTORY_ADJECTIVES
]
INVENTORY_CATEGORY_VARIANTS: dict[str, list[str]] = {
    "Electronics": ["electronics", "Electronic Goods", "ELECTRONICS"],
    "Stationery": ["Stationary", "stationery", "Office Supplies"],
    "Furniture": ["furniture", "Furnitures", "FURNITURE"],
    "Hardware": ["hardware", "Tools & Hardware", "HW"],
    "Cleaning Supplies": ["Cleaning", "cleaning supplies", "Cleaning Supply"],
}
SUPPLIERS = [
    "Apex Supply Co.", "Bluegate Wholesale", "Cedar Line Traders",
    "Delta Peak Distributors", "Evergreen Sourcing", "Falcon Ridge Imports",
]
NON_NUMERIC_PRICE_STRINGS = ["TBD", "twelve", "12.5.0", "price?", "--", "Rs. abc"]

UNKNOWN = "Unknown"
