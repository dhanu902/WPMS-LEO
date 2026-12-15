"""
Configuration and password-model tests (Steps 8.63 / 8.63a).

No real credentials are used. The private environment file is never read:
tests that need one write a throwaway file inside a temporary HOME.
"""
import os
from datetime import timedelta

import pytest

from app import create_app
from app.config import (
    MIN_SECRET_KEY_LENGTH,
    DevelopmentConfig,
    ProductionConfig,
    TestingConfig as TestingCfg,
    get_config,
    get_database_url,
    private_env_file,
    resolve_environment,
    validate_secret_key,
)
from app.models.user import User
from app.security.passwords import validate_password_policy

# Engine creation does not connect, so a fictional MySQL URL is safe here.
FAKE_MYSQL_URL = "mysql+pymysql://fictional:fictional@127.0.0.1:3306/wpms_test_never_used"
STRONG_KEY = "a" * 8 + "0123456789abcdef" * 4  # 72 chars, fictional


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    """Empty temporary HOME, and os.environ restored afterwards
    (load_dotenv writes into os.environ)."""
    saved = dict(os.environ)
    monkeypatch.setenv("HOME", str(tmp_path))
    for var in ("SECRET_KEY", "DATABASE_URL", "FLASK_ENV"):
        monkeypatch.delenv(var, raising=False)
    yield tmp_path
    os.environ.clear()
    os.environ.update(saved)


def write_private_env(home, **values):
    path = home / "Documents" / "Private" / "WPMS-LEO" / "backend.env"
    path.parent.mkdir(parents=True)
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
    return path


# ---------------------------------------------------------------------------
# Configuration isolation
# ---------------------------------------------------------------------------

class TestConfigurationIsolation:
    def test_private_file_resolves_under_home(self, isolated_env):
        assert private_env_file().is_relative_to(isolated_env)
        assert not private_env_file().exists()

    def test_testing_app_runs_without_private_file(self, isolated_env):
        app = create_app("testing")
        assert app.testing is True
        assert app.config["SECRET_KEY"] == TestingCfg.TEST_SECRET_KEY
        assert str(app.config["SQLALCHEMY_DATABASE_URI"]).startswith("sqlite")

    def test_development_requires_private_file(self, isolated_env):
        with pytest.raises(FileNotFoundError, match="Private environment file not found"):
            create_app("development")

    def test_production_requires_private_file(self, isolated_env):
        with pytest.raises(FileNotFoundError):
            create_app("production")

    def test_migrations_url_requires_private_file_outside_testing(self, isolated_env):
        with pytest.raises(FileNotFoundError):
            get_database_url("development")
        assert get_database_url("testing") == TestingCfg.TEST_DATABASE_URI

    def test_development_loads_valid_private_file(self, isolated_env):
        write_private_env(isolated_env, SECRET_KEY=STRONG_KEY, DATABASE_URL=FAKE_MYSQL_URL)
        app = create_app("development")
        assert app.config["SECRET_KEY"] == STRONG_KEY
        assert app.debug is True


class TestEnvironmentSelection:
    @pytest.mark.parametrize("bad", ["prodution", "staging", "dev", "  "])
    def test_unknown_environment_raises(self, isolated_env, bad):
        with pytest.raises(ValueError, match="Unknown environment"):
            create_app(bad)

    def test_unknown_flask_env_variable_raises(self, isolated_env, monkeypatch):
        monkeypatch.setenv("FLASK_ENV", "prod")
        with pytest.raises(ValueError, match="Valid environments are"):
            create_app()

    def test_unknown_environment_raises_for_migrations(self, isolated_env):
        with pytest.raises(ValueError):
            get_database_url("qa")

    def test_unset_environment_defaults_to_development(self, isolated_env):
        assert resolve_environment(None) == "development"

    def test_names_are_case_insensitive(self):
        assert resolve_environment("Testing") == "testing"


# ---------------------------------------------------------------------------
# SECRET_KEY
# ---------------------------------------------------------------------------

class TestSecretKeyValidation:
    @pytest.mark.parametrize("key", [None, "", "   "])
    def test_missing_key_rejected(self, key):
        with pytest.raises(ValueError, match="missing"):
            validate_secret_key(key)

    @pytest.mark.parametrize("key", [
        "dev-wpms-secret-key-change-in-prod",
        "change-this-in-production-to-a-secure-random-secret",
        "test-only-wpms-leo-ci-key-not-for-production-use",
    ])
    def test_known_placeholders_rejected(self, key):
        with pytest.raises(ValueError, match="placeholder"):
            validate_secret_key(key)

    @pytest.mark.parametrize("key", ["abc", "password", "12345678", "x" * (MIN_SECRET_KEY_LENGTH - 1)])
    def test_short_keys_rejected(self, key):
        with pytest.raises(ValueError, match="shorter than 32"):
            validate_secret_key(key)

    def test_32_character_key_accepted(self):
        validate_secret_key("k" * MIN_SECRET_KEY_LENGTH)

    def test_hex_token_accepted(self):
        validate_secret_key("0123456789abcdef" * 4)  # same shape as secrets.token_hex(32)

    def test_error_never_contains_key_value(self):
        secret = "short-but-secret-value"
        with pytest.raises(ValueError) as exc:
            validate_secret_key(secret)
        assert secret not in str(exc.value)

    def test_is_testing_bypass(self):
        validate_secret_key("", is_testing=True)

    def test_app_refuses_weak_key_from_private_file(self, isolated_env):
        write_private_env(isolated_env, SECRET_KEY="tooshort", DATABASE_URL=FAKE_MYSQL_URL)
        with pytest.raises(ValueError, match="SECRET_KEY") as exc:
            create_app("development")
        assert "tooshort" not in str(exc.value)

    def test_app_refuses_missing_key_in_private_file(self, isolated_env):
        write_private_env(isolated_env, DATABASE_URL=FAKE_MYSQL_URL)
        with pytest.raises(ValueError, match="missing"):
            create_app("production")


# ---------------------------------------------------------------------------
# Session cookie configuration
# ---------------------------------------------------------------------------

class TestSessionCookieConfiguration:
    @pytest.mark.parametrize("cls", [DevelopmentConfig, ProductionConfig, TestingCfg])
    def test_common_cookie_flags(self, cls):
        assert cls.SESSION_COOKIE_HTTPONLY is True
        assert cls.SESSION_COOKIE_SAMESITE == "Lax"
        assert cls.PERMANENT_SESSION_LIFETIME == timedelta(hours=8)

    def test_development_cookie_not_secure(self):
        assert DevelopmentConfig.SESSION_COOKIE_SECURE is False

    def test_production_cookie_secure(self):
        assert ProductionConfig.SESSION_COOKIE_SECURE is True

    def test_testing_config_keeps_security_enabled(self):
        cfg = get_config("testing")
        assert cfg.WTF_CSRF_ENABLED is True
        assert cfg.RATELIMIT_ENABLED is True

    def test_app_applies_cookie_settings(self, app):
        assert app.config["SESSION_COOKIE_HTTPONLY"] is True
        assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
        assert app.permanent_session_lifetime == timedelta(hours=8)


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

class TestUserPasswordHashing:
    def test_plaintext_not_stored(self):
        u = User()
        u.set_password("Fictional$TestPass1")
        assert u.password_hash and u.password_hash != "Fictional$TestPass1"
        assert "Fictional$TestPass1" not in u.password_hash

    def test_hash_uses_strong_algorithm_and_fits_column(self):
        u = User()
        u.set_password("LengthCheckPass9")
        assert u.password_hash.startswith(("scrypt:", "pbkdf2:"))
        assert len(u.password_hash) <= 255

    def test_salted(self):
        a, b = User(), User()
        a.set_password("SamePassword-1")
        b.set_password("SamePassword-1")
        assert a.password_hash != b.password_hash

    def test_correct_password_accepted(self):
        u = User()
        u.set_password("CorrectHorse-9")
        assert u.check_password("CorrectHorse-9") is True

    @pytest.mark.parametrize("attempt", ["WrongHorse-9", "correcthorse-9", "", None])
    def test_wrong_password_rejected(self, attempt):
        u = User()
        u.set_password("CorrectHorse-9")
        assert u.check_password(attempt) is False

    @pytest.mark.parametrize("bad", ["", "   ", "\t\n", None])
    def test_empty_or_whitespace_password_refused(self, bad):
        with pytest.raises(ValueError):
            User().set_password(bad)

    @pytest.mark.parametrize("stored", [None, ""])
    def test_check_password_without_hash_returns_false(self, stored):
        u = User()
        u.password_hash = stored
        assert u.check_password("anything-123") is False

    def test_check_password_with_malformed_hash_returns_false(self):
        u = User()
        u.password_hash = "not-a-real-hash"
        assert u.check_password("anything-123") is False

    def test_password_change_changes_session_fingerprint(self):
        u = User()
        u.set_password("FirstPassword-1")
        first = u.session_fingerprint()
        u.set_password("SecondPassword-2")
        assert u.session_fingerprint() != first
        assert u.password_hash[:16] not in first


class TestSerialization:
    def test_to_dict_excludes_credentials(self, db):
        from conftest import make_user
        user = make_user(db, "serialuser", ["MERCHANDISER"])
        data = user.to_dict()
        assert "password_hash" not in data and "password" not in data
        assert user.password_hash not in str(data)
        assert data["roles"] == ["MERCHANDISER"]


class TestPasswordPolicy:
    def test_acceptable_password(self):
        assert validate_password_policy("Washing-Plant-2026", username="admin", email="a@b.lk") == []

    @pytest.mark.parametrize("pw,fragment", [
        ("Short-1", "at least 12"),
        ("aaaaaaaaaaaaaaaa", "4 different"),
        ("onlylettersherexx", "number or symbol"),
        ("password123", "at least 12"),
        (" Leading-space-12", "spaces"),
        ("x" * 129 + "1", "at most 128"),
    ])
    def test_rejections(self, pw, fragment):
        problems = validate_password_policy(pw)
        assert any(fragment in p for p in problems), problems

    def test_must_not_contain_username_or_email(self):
        assert any("username" in p for p in validate_password_policy("dhanuji-2026-wash", username="dhanuji"))
        assert any("email" in p for p in validate_password_policy("plantboss-2026!!", email="plantboss@x.lk"))

    def test_messages_never_echo_password(self):
        pw = "Secret-Wash-99"
        assert all(pw not in p for p in validate_password_policy(pw, username="secret"))
