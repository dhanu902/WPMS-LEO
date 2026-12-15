"""
Administrative CLI commands.

    flask seed-roles     Create the seven standard roles (safe to re-run).
    flask create-admin   Create the FIRST administrator account.

Passwords are only ever read with ``getpass`` (never from command-line
arguments) and are never printed. Nothing here runs automatically on startup.
"""
from __future__ import annotations

import getpass
from dataclasses import dataclass
from typing import List, Optional, Tuple

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .audit import audit_source
from .models.user import Role, User, UserRoleEnum
from .security.accounts import (
    EMAIL_PATTERN,
    MAX_EMAIL_LENGTH,
    USERNAME_PATTERN,
    USERNAME_RULE,
    normalise_email,
    normalise_full_name,
    normalise_username,
)
from .security.passwords import validate_password_policy

ROLE_DESCRIPTIONS = {
    UserRoleEnum.ADMIN: "Full system administration",
    UserRoleEnum.PRODUCTION_MANAGER: "Plans production; manages processes and machines",
    UserRoleEnum.FLOOR_OPERATOR: "Runs washing machines and production batches",
    UserRoleEnum.QUALITY_INSPECTOR: "Inspects and approves finished garments",
    UserRoleEnum.STOREKEEPER: "Manages chemical stock and suppliers",
    UserRoleEnum.MERCHANDISER: "Manages customers, styles and rate cards",
    UserRoleEnum.FINANCE_OFFICER: "Invoicing, payments and financial reporting",
}


class AdminCreationError(Exception):
    """Validation or precondition failure; ``problems`` lists every issue."""

    def __init__(self, problems: List[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


# ---------------------------------------------------------------------------
# Role seeding
# ---------------------------------------------------------------------------

def seed_roles(db: Session) -> Tuple[List[str], List[str]]:
    """Create any missing standard roles. Returns (created, already_present).

    Existing roles — including their descriptions and user assignments — are
    never modified or removed. All inserts happen in one transaction.
    """
    created: List[str] = []
    existing: List[str] = []
    try:
        present = set(db.scalars(select(Role.name)).all())
        for role in UserRoleEnum:
            if role.value in present:
                existing.append(role.value)
                continue
            db.add(Role(name=role.value, description=ROLE_DESCRIPTIONS[role]))
            created.append(role.value)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return created, existing


# ---------------------------------------------------------------------------
# First administrator
# ---------------------------------------------------------------------------

@dataclass
class AdminDetails:
    username: str
    email: str
    full_name: str


def normalise_admin_details(username: str, email: str, full_name: str) -> AdminDetails:
    return AdminDetails(
        username=normalise_username(username or ""),
        email=normalise_email(email or ""),
        full_name=normalise_full_name(full_name or ""),
    )


def check_admin_preconditions(db: Session, details: AdminDetails) -> None:
    """Validate fields, uniqueness and the bootstrap rule (no password needed).

    Raises ``AdminCreationError`` listing every problem found.
    """
    problems: List[str] = []

    if not USERNAME_PATTERN.match(details.username):
        problems.append(USERNAME_RULE)
    if not EMAIL_PATTERN.match(details.email) or len(details.email) > MAX_EMAIL_LENGTH:
        problems.append("Email address is not valid.")
    if not details.full_name or len(details.full_name) > 100:
        problems.append("Full name is required (maximum 100 characters).")

    admin_role = db.scalar(select(Role).where(Role.name == UserRoleEnum.ADMIN.value))
    if admin_role is None:
        problems.append("The ADMIN role does not exist yet. Run 'flask seed-roles' first.")
    else:
        existing_admin = db.scalar(
            select(func.count(User.id)).join(User.roles).where(Role.id == admin_role.id)
        )
        if existing_admin:
            problems.append(
                "An administrator account already exists. 'create-admin' only creates the "
                "first administrator; add further users through user management."
            )

    if details.username and db.scalar(
        select(func.count(User.id)).where(func.lower(User.username) == details.username)
    ):
        problems.append("That username is already taken.")
    if details.email and db.scalar(
        select(func.count(User.id)).where(func.lower(User.email) == details.email)
    ):
        problems.append("That email address is already registered.")

    if problems:
        raise AdminCreationError(problems)


def create_first_admin(db: Session, details: AdminDetails, password: str) -> User:
    """Create the first administrator in a single transaction.

    Re-checks every precondition (in case anything changed while the
    password was being typed), validates the password policy, then creates
    the user and assigns ADMIN. Any failure rolls the whole thing back.
    """
    try:
        check_admin_preconditions(db, details)
        policy_problems = validate_password_policy(
            password, username=details.username, email=details.email
        )
        if policy_problems:
            raise AdminCreationError(policy_problems)

        admin_role = db.scalar(select(Role).where(Role.name == UserRoleEnum.ADMIN.value))
        user = User(
            username=details.username,
            email=details.email,
            full_name=details.full_name,
            is_active=True,
        )
        user.set_password(password)
        user.roles.append(admin_role)
        db.add(user)
        db.commit()
        return user
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------------------
# Click commands
# ---------------------------------------------------------------------------

def _db() -> Session:
    return current_app.extensions["sqlalchemy_session"]()


@click.command("seed-roles")
@with_appcontext
def seed_roles_command() -> None:
    """Create the seven standard user roles (idempotent)."""
    db = _db()
    try:
        with audit_source("cli:seed-roles"):
            created, existing = seed_roles(db)
    except SQLAlchemyError as exc:
        raise click.ClickException(f"Role seeding failed and was rolled back ({type(exc).__name__}).")
    finally:
        db.close()

    if created:
        click.echo(f"Created {len(created)} role(s): {', '.join(created)}")
    if existing:
        click.echo(f"Already present (unchanged): {', '.join(existing)}")
    click.echo("Role seeding complete.")


@click.command("create-admin")
@click.option("--username", help="Login name (lowercase letters, numbers, . _ -).")
@click.option("--email", help="Email address.")
@click.option("--full-name", "full_name", help="Display name.")
@with_appcontext
def create_admin_command(
    username: Optional[str], email: Optional[str], full_name: Optional[str]
) -> None:
    """Create the first administrator. The password is prompted for securely."""
    username = username or click.prompt("Username")
    email = email or click.prompt("Email")
    full_name = full_name or click.prompt("Full name")
    details = normalise_admin_details(username, email, full_name)

    db = _db()
    try:
        # Fail fast before asking for a password.
        try:
            check_admin_preconditions(db, details)
        except AdminCreationError as err:
            raise click.ClickException("\n  - " + "\n  - ".join(err.problems))

        click.echo(
            "Password requirements: at least 12 characters, letters plus a number or symbol, "
            "and not containing the username or email name."
        )
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            raise click.ClickException("Passwords do not match. No account was created.")

        try:
            with audit_source("cli:create-admin"):
                user = create_first_admin(db, details, password)
        except AdminCreationError as err:
            raise click.ClickException(
                "No account was created:\n  - " + "\n  - ".join(err.problems)
            )
        except SQLAlchemyError as exc:
            raise click.ClickException(
                f"Database error; nothing was saved ({type(exc).__name__})."
            )
        finally:
            password = confirm = ""  # drop references promptly

        click.echo(f"Administrator '{user.username}' created with the ADMIN role.")
    finally:
        db.close()


def register_cli(app) -> None:
    app.cli.add_command(seed_roles_command)
    app.cli.add_command(create_admin_command)
