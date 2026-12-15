"""Account field rules shared by the CLI and the admin user-management API."""
from __future__ import annotations

import re
from typing import List, Optional

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,49}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LENGTH = 120
MAX_FULL_NAME_LENGTH = 100

USERNAME_RULE = (
    "Username must be 3-50 characters: lowercase letters, numbers, '.', '_' or '-', "
    "starting with a letter or number."
)


def normalise_username(value) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def normalise_email(value) -> str:
    return value.strip().lower() if isinstance(value, str) else ""


def normalise_full_name(value) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def username_problem(username: str) -> Optional[str]:
    return None if USERNAME_PATTERN.match(username or "") else USERNAME_RULE


def email_problem(email: str) -> Optional[str]:
    if not email or not EMAIL_PATTERN.match(email) or len(email) > MAX_EMAIL_LENGTH:
        return "Email address is not valid."
    return None


def full_name_problem(full_name: str) -> Optional[str]:
    if not full_name or len(full_name) > MAX_FULL_NAME_LENGTH:
        return f"Full name is required (maximum {MAX_FULL_NAME_LENGTH} characters)."
    return None


def collect(*problems: Optional[str]) -> List[str]:
    return [p for p in problems if p]
