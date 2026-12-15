"""Password policy for accounts created through the CLI (and later the admin UI)."""
from __future__ import annotations

from typing import List

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# Small deny-list of very common choices; length is the main defence.
_COMMON_PASSWORDS = frozenset({
    "password", "password1", "password123", "123456789012", "qwertyuiop12",
    "letmein12345", "welcome12345", "administrator", "admin1234567",
    "changeme1234", "iloveyou1234", "passw0rd1234",
})


def validate_password_policy(password: str, *, username: str = "", email: str = "") -> List[str]:
    """Return a list of human-readable problems (empty list = acceptable).

    Messages never echo the password itself.
    """
    problems: List[str] = []
    if not isinstance(password, str) or not password.strip():
        return ["Password must not be empty or whitespace only."]
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.")
    if password != password.strip():
        problems.append("Password must not start or end with spaces.")
    if len(set(password)) < 4:
        problems.append("Password must contain at least 4 different characters.")
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS:
        problems.append("Password is too common.")
    if username and len(username) >= 3 and username.lower() in lowered:
        problems.append("Password must not contain the username.")
    local_part = email.split("@", 1)[0].lower() if email else ""
    if local_part and len(local_part) >= 3 and local_part in lowered:
        problems.append("Password must not contain the email name.")
    has_letter = any(c.isalpha() for c in password)
    has_other = any(not c.isalpha() for c in password)
    if not (has_letter and has_other):
        problems.append("Password must contain letters and at least one number or symbol.")
    return problems
