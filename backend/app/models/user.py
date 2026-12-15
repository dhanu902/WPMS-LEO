from __future__ import annotations
import enum
import hashlib
from datetime import datetime
from typing import Optional, List, Dict, Any

from sqlalchemy import (
    Integer, BigInteger, String, Boolean, DateTime, Enum, ForeignKey, Index, false, func
)
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from werkzeug.security import generate_password_hash, check_password_hash

from .base import Base, TimestampMixin


class UserRoleEnum(str, enum.Enum):
    ADMIN = "ADMIN"
    PRODUCTION_MANAGER = "PRODUCTION_MANAGER"
    FLOOR_OPERATOR = "FLOOR_OPERATOR"
    QUALITY_INSPECTOR = "QUALITY_INSPECTOR"
    STOREKEEPER = "STOREKEEPER"
    MERCHANDISER = "MERCHANDISER"
    FINANCE_OFFICER = "FINANCE_OFFICER"


class AuditActionEnum(str, enum.Enum):
    INSERT = "INSERT"
    UPDATE = "UPDATE"
    DELETE = "DELETE"
    STATUS_TRANSITION = "STATUS_TRANSITION"
    PERIOD_CLOSE = "PERIOD_CLOSE"
    # Authentication events (added by migration 0002)
    LOGIN_SUCCESS = "LOGIN_SUCCESS"
    LOGIN_FAILED = "LOGIN_FAILED"
    LOGOUT = "LOGOUT"
    # Password events (added by migration 0003)
    PASSWORD_RESET = "PASSWORD_RESET"        # administrator set a temporary password
    PASSWORD_CHANGED = "PASSWORD_CHANGED"    # user changed their own password


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    users: Mapped[List[User]] = relationship(
        "User", secondary="user_roles", back_populates="roles"
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
        }


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # True while the account holds an administrator-issued temporary password.
    # Until it is changed, only sign-out, /auth/me and password change work.
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )

    roles: Mapped[List[Role]] = relationship(
        "Role", secondary="user_roles", back_populates="users"
    )

    # ------------------------------------------------------------------
    # Password handling — never store or return the plaintext password.
    # ------------------------------------------------------------------

    def set_password(self, raw_password: str) -> None:
        """Hash *raw_password* with Werkzeug's default algorithm (scrypt).

        Raises ``ValueError`` for an empty or whitespace-only password.
        Strength rules (length etc.) are enforced by
        ``app.security.passwords.validate_password_policy`` where accounts
        are created, not here.
        """
        if not isinstance(raw_password, str) or not raw_password.strip():
            raise ValueError("Password must not be empty or whitespace only")
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        """``True`` if *raw_password* matches the stored hash.

        Returns ``False`` (never raises) for an empty password or when no
        hash is stored.
        """
        if not raw_password or not isinstance(raw_password, str):
            return False
        if not self.password_hash:
            return False
        try:
            return check_password_hash(self.password_hash, raw_password)
        except (ValueError, TypeError):
            # Malformed stored hash — treat as a failed check.
            return False

    # ------------------------------------------------------------------
    # Flask-Login integration (UserMixin is not used because ``is_active``
    # is already a database column).
    # ------------------------------------------------------------------

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    def session_fingerprint(self) -> str:
        """Short digest of the password hash.

        Stored in the session cookie with the user id, so changing a
        user's password invalidates every existing session for that user.
        The hash itself is never placed in the cookie.
        """
        return hashlib.sha256((self.password_hash or "").encode("utf-8")).hexdigest()[:16]

    def get_id(self) -> str:
        return f"{self.id}:{self.session_fingerprint()}"

    @property
    def role_names(self) -> List[str]:
        return sorted(r.name for r in self.roles)

    def to_dict(self) -> Dict[str, Any]:
        # password_hash is intentionally excluded from serialization.
        return {
            "id": self.id,
            "username": self.username,
            "email": self.email,
            "full_name": self.full_name,
            "is_active": self.is_active,
            "must_change_password": bool(self.must_change_password),
            "roles": self.role_names,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    # BIGINT on MySQL; INTEGER on SQLite (tests) so it auto-increments there.
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entity_name: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    action: Mapped[AuditActionEnum] = mapped_column(Enum(AuditActionEnum), nullable=False)
    old_state: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    new_state: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False, index=True
    )

    __table_args__ = (
        Index("idx_audit_entity_lookup", "entity_name", "entity_id", "timestamp"),
    )
