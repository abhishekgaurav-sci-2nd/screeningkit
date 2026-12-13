"""One definition of a usable email address, for invitations, candidates and staff accounts."""
import re

_EMAIL = re.compile(r"^[^@\s,;<>()\[\]\\]+@(?:[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")


def is_valid_email(value: str) -> bool:
    value = (value or "").strip()
    return 3 <= len(value) <= 320 and bool(_EMAIL.match(value))
