"""Limits and field types shared by the API and the contact importer."""
import re
from typing import Annotated

from pydantic import Field, StringConstraints

MAX_NAME_LENGTH = 255  # The VARCHAR columns.
MAX_CONTACTS_PER_LIST = 5000

# One printable line. PostgreSQL also refuses NUL bytes.
_ONE_LINE = r"^[^\x00-\x1f\x7f]*$"
# Deliberately loose: one address, no spaces, lists or header characters.
EMAIL_PATTERN = r'^[^@\s,;<>"\x00-\x1f\x7f]+@[^@\s,;<>"\x00-\x1f\x7f]+\.[^@\s,;<>"\x00-\x1f\x7f]+$'
_EMAIL_RE = re.compile(EMAIL_PATTERN)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

Name = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=MAX_NAME_LENGTH, pattern=_ONE_LINE
    ),
]
Company = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=MAX_NAME_LENGTH, pattern=_ONE_LINE)
]
EmailAddress = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=MAX_NAME_LENGTH, pattern=EMAIL_PATTERN),
]
RowId = Annotated[int, Field(gt=0, le=2**31 - 1)]


def contact_problem(email: str, name: str, company: str) -> str | None:
    """Why a parsed contact could not be saved, or None if it can."""
    if len(email) > MAX_NAME_LENGTH or not _EMAIL_RE.fullmatch(email):
        return "not a valid email address"
    for label, value in (("name", name), ("company", company)):
        if len(value) > MAX_NAME_LENGTH or _CONTROL_RE.search(value):
            return f"the {label} is too long or has control characters"
    return None
