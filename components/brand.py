"""Product wording and the configurable service-enquiry contact.

Contact details are never invented.  They are read from environment
variables when the app starts; any that are not set are simply not shown,
and the enquiry section says that contact details have not been added yet.

    SMARTSHEET_CONTACT_NAME     business or person offering the services
    SMARTSHEET_CONTACT_EMAIL    address for enquiries (shown as a mailto link)
    SMARTSHEET_CONTACT_PHONE    phone number
    SMARTSHEET_CONTACT_URL      website or booking page (http/https only)

Example (PowerShell, before ``streamlit run app.py``)::

    $env:SMARTSHEET_CONTACT_EMAIL = "hello@example.com"
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import quote

PRODUCT = "SmartSheet"
TAGLINE = "From messy spreadsheets to business-ready reports."
VALUE_PROPOSITION = (
    "Upload a CSV or Excel file and SmartSheet finds missing values, duplicates and invalid "
    "entries, fixes them with changes you preview first, and turns the result into a "
    "formatted Excel report you can share.")

AUDIENCES = ("Small business owners", "Coaching and educational institutes", "Retailers",
             "Accountants", "Consultants", "Small operations teams")

# The three-step story told on the home page (the app itself has six steps).
HOME_STEPS = (
    ("Upload", "Add a CSV or Excel file, or try one of the synthetic demo datasets."),
    ("Review and clean", "See every problem in plain language, preview the fixes and apply "
                         "only what you approve. Your original file is never changed."),
    ("Report", "Explore business insights and download a formatted, multi-sheet Excel "
               "report."),
)

# Benefits are statements about what the software does, not measured outcomes.
BENEFITS = (
    ("Find problems you would miss", "Empty cells, duplicate rows, reused IDs, impossible "
     "dates, text in number columns and totals that do not add up, counted row by row."),
    ("Stay in control", "Every fix is optional and previewed first. Removed rows are listed "
     "with their original row numbers, and you can reset to the original at any time."),
    ("Get answers, not just tidy data", "Revenue, attendance, fee collection or stock value "
     "views appear automatically for retail, student and inventory spreadsheets."),
    ("Share a professional deliverable", "A formatted Excel workbook with the cleaned data, a "
     "quality summary and the business analysis, ready to send."),
    ("Processed in memory", "Files are held in the app server's memory for your session and "
     "SmartSheet never saves them to disk. On the online demo that server is Streamlit "
     "Community Cloud."),
    ("Safe with spreadsheets", "Formulas and macros in uploaded files are never run, and "
     "exported text cannot turn into a formula."),
)

SERVICES = (
    ("Spreadsheet clean-up", "A one-off clean-up of files that need more than the built-in "
     "rules: custom checks, merges and de-duplication."),
    ("Business reporting", "Recurring reports built from your own spreadsheets, in the format "
     "your team or clients expect."),
    ("Automation", "Repeatable cleaning and reporting workflows tailored to your data."),
)

_ENV = {"name": "SMARTSHEET_CONTACT_NAME", "email": "SMARTSHEET_CONTACT_EMAIL",
        "phone": "SMARTSHEET_CONTACT_PHONE", "url": "SMARTSHEET_CONTACT_URL"}
_EMAIL = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+$")
_PHONE = re.compile(r"^[0-9+()\-.\s]{5,30}$")


@dataclass(frozen=True)
class Contact:
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    url: str | None = None

    @property
    def configured(self) -> bool:
        return any((self.email, self.phone, self.url))

    def mailto(self, subject: str = "SmartSheet service enquiry") -> str | None:
        if not self.email:
            return None
        return f"mailto:{self.email}?subject={quote(subject)}"


def contact_from_env(env: Mapping[str, str] | None = None) -> Contact:
    """Read the contact from the environment.  Malformed values are ignored."""
    env = os.environ if env is None else env
    raw = {k: (env.get(v) or "").strip() for k, v in _ENV.items()}
    email = raw["email"] if _EMAIL.match(raw["email"]) else None
    phone = raw["phone"] if _PHONE.match(raw["phone"]) else None
    url = raw["url"] if re.match(r"^https?://\S+$", raw["url"]) else None
    name = raw["name"][:80] or None
    return Contact(name=name, email=email, phone=phone, url=url)
