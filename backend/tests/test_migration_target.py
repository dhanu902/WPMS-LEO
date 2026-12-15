"""
Tests for the migration-only database override (ALEMBIC_DATABASE_URL).

No real database is contacted: unit tests use plain dictionaries,
subprocess tests use Alembic's offline (--sql) mode or an unreachable
port, inside tempfile.TemporaryDirectory() with HOME overridden only for
the subprocess. All credentials are fictional.
"""
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from app.config import TestingConfig
from app.migration_target import (
    OVERRIDE_VAR,
    SOURCE_APP_CONFIG,
    SOURCE_OVERRIDE,
    MigrationTargetError,
    describe_target,
    resolve_migration_target,
    verify_connected_database,
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
FAKE_PASSWORD = "Fict!onal-Migr@tor-Pw9"
FAKE_USER = "wpms_leo_migrator"
# Password URL-encoded (! -> %21, @ -> %40) as a real override would be.
GOOD_URL = (
    f"mysql+pymysql://{FAKE_USER}:Fict%21onal-Migr%40tor-Pw9@127.0.0.1:3306/wpms_leo_dev?charset=utf8mb4"
)


def secrets_absent(text: str) -> bool:
    return all(s not in text for s in (FAKE_PASSWORD, "Fict%21onal-Migr%40tor-Pw9", "Migr@tor", FAKE_USER))


# ---------------------------------------------------------------------------
# Unit tests: resolution rules
# ---------------------------------------------------------------------------

class TestOverrideAbsent:
    def test_testing_uses_application_config(self):
        url, source, expected = resolve_migration_target("testing", {})
        assert str(url) == TestingConfig.TEST_DATABASE_URI
        assert source == SOURCE_APP_CONFIG and expected is None

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_override_is_treated_as_absent(self, blank):
        _, source, _ = resolve_migration_target("testing", {OVERRIDE_VAR: blank})
        assert source == SOURCE_APP_CONFIG

    def test_development_delegates_to_existing_behaviour(self, monkeypatch):
        import app.migration_target as mt
        calls = []
        monkeypatch.setattr(mt, "get_database_url", lambda env: calls.append(env) or "mysql+pymysql://app@h/x")
        url, source, expected = resolve_migration_target("development", {})
        assert calls == ["development"]
        assert source == SOURCE_APP_CONFIG and expected is None and url.database == "x"

    def test_unknown_environment_still_rejected(self):
        with pytest.raises(ValueError, match="Unknown environment"):
            resolve_migration_target("staging", {OVERRIDE_VAR: GOOD_URL})


class TestOverridePresent:
    def test_valid_development_override(self, monkeypatch):
        import app.migration_target as mt
        monkeypatch.setattr(mt, "get_database_url", lambda env: pytest.fail("private config must not be read"))
        url, source, expected = resolve_migration_target("development", {OVERRIDE_VAR: GOOD_URL})
        assert source == SOURCE_OVERRIDE
        assert expected == "wpms_leo_dev"
        assert url.database == "wpms_leo_dev" and url.username == FAKE_USER
        assert url.password == FAKE_PASSWORD  # decoded correctly

    def test_env_name_read_from_environ_when_not_given(self):
        _, source, _ = resolve_migration_target(None, {OVERRIDE_VAR: GOOD_URL, "FLASK_ENV": "development"})
        assert source == SOURCE_OVERRIDE

    @pytest.mark.parametrize("database", ["wpms_db", "wpms_leo_prod", "WPMS_LEO_DEV", "wpms_leo_dev_old", "mysql"])
    def test_wrong_database_rejected(self, database):
        bad = GOOD_URL.replace("/wpms_leo_dev?", f"/{database}?")
        with pytest.raises(MigrationTargetError) as err:
            resolve_migration_target("development", {OVERRIDE_VAR: bad})
        assert "must target 'wpms_leo_dev'" in str(err.value)
        assert secrets_absent(str(err.value))

    def test_missing_database_name_rejected(self):
        bad = f"mysql+pymysql://{FAKE_USER}:{FAKE_PASSWORD}@127.0.0.1:3306"
        with pytest.raises(MigrationTargetError, match=r"\(none\)") as err:
            resolve_migration_target("development", {OVERRIDE_VAR: bad})
        assert secrets_absent(str(err.value))

    @pytest.mark.parametrize("url", [
        f"sqlite:////tmp/wpms_leo_dev",
        f"postgresql://{FAKE_USER}:{FAKE_PASSWORD}@localhost/wpms_leo_dev",
    ])
    def test_non_mysql_rejected(self, url):
        with pytest.raises(MigrationTargetError, match="must be a MySQL URL") as err:
            resolve_migration_target("development", {OVERRIDE_VAR: url})
        assert secrets_absent(str(err.value))

    @pytest.mark.parametrize("option", [
        "db=wpms_db", "database=wpms_db", "read_default_file=/tmp/x.cnf",
        "read_default_group=client", "init_command=USE%20wpms_db",
    ])
    def test_options_that_could_switch_database_rejected(self, option):
        bad = f"{GOOD_URL}&{option}"
        with pytest.raises(MigrationTargetError, match="unsupported option") as err:
            resolve_migration_target("development", {OVERRIDE_VAR: bad})
        assert secrets_absent(str(err.value))

    def test_unparseable_url_does_not_leak(self):
        bad = f"not a url {FAKE_PASSWORD}"
        with pytest.raises(MigrationTargetError, match="not a valid database URL") as err:
            resolve_migration_target("development", {OVERRIDE_VAR: bad})
        assert secrets_absent(str(err.value))
        assert err.value.__suppress_context__ is True  # original exception hidden

    def test_override_refused_for_testing(self):
        with pytest.raises(MigrationTargetError, match="not allowed with FLASK_ENV=testing"):
            resolve_migration_target("testing", {OVERRIDE_VAR: GOOD_URL})

    def test_production_requires_explicit_expected_database(self):
        prod_url = GOOD_URL.replace("wpms_leo_dev", "wpms_leo_prod")
        with pytest.raises(MigrationTargetError, match="ALEMBIC_EXPECTED_DATABASE"):
            resolve_migration_target("production", {OVERRIDE_VAR: prod_url})
        _, _, expected = resolve_migration_target(
            "production", {OVERRIDE_VAR: prod_url, "ALEMBIC_EXPECTED_DATABASE": "wpms_leo_prod"}
        )
        assert expected == "wpms_leo_prod"
        with pytest.raises(MigrationTargetError, match="must target 'wpms_leo_prod'"):
            resolve_migration_target(
                "production", {OVERRIDE_VAR: GOOD_URL, "ALEMBIC_EXPECTED_DATABASE": "wpms_leo_prod"}
            )

    def test_log_description_contains_no_secrets_or_host(self):
        url, source, _ = resolve_migration_target("development", {OVERRIDE_VAR: GOOD_URL})
        text = describe_target(url, source)
        assert text == "Alembic target: database 'wpms_leo_dev' via ALEMBIC_DATABASE_URL"
        assert secrets_absent(text) and "127.0.0.1" not in text


class TestConnectedDatabaseCheck:
    class FakeConnection:
        def __init__(self, current):
            self.current, self.sql = current, []

        def exec_driver_sql(self, sql):
            self.sql.append(sql)
            current = self.current

            class Result:
                def scalar(self_inner):
                    return current
            return Result()

    def test_matching_database_passes(self):
        conn = self.FakeConnection("wpms_leo_dev")
        verify_connected_database(conn, "wpms_leo_dev")
        assert conn.sql == ["SELECT DATABASE()"]

    @pytest.mark.parametrize("current", ["wpms_db", None])
    def test_mismatch_aborts(self, current):
        with pytest.raises(MigrationTargetError, match="Migration aborted"):
            verify_connected_database(self.FakeConnection(current), "wpms_leo_dev")

    def test_skipped_without_override(self):
        conn = self.FakeConnection("anything")
        verify_connected_database(conn, None)
        assert conn.sql == []


class TestFlaskIgnoresOverride:
    def test_testing_app_ignores_override(self, monkeypatch):
        from app import create_app
        monkeypatch.setenv(OVERRIDE_VAR, GOOD_URL)
        app = create_app("testing")
        assert str(app.config["SQLALCHEMY_DATABASE_URI"]) == TestingConfig.TEST_DATABASE_URI

    def test_development_app_ignores_override(self, monkeypatch, tmp_path):
        from app import create_app
        saved = dict(os.environ)
        try:
            env_dir = tmp_path / "Documents" / "Private" / "WPMS-LEO"
            env_dir.mkdir(parents=True)
            app_url = "mysql+pymysql://wpms_leo_app:fictional@127.0.0.1:3306/wpms_leo_dev"
            (env_dir / "backend.env").write_text(f"SECRET_KEY={'k' * 64}\nDATABASE_URL={app_url}\n")
            monkeypatch.setenv("HOME", str(tmp_path))
            monkeypatch.setenv(OVERRIDE_VAR, GOOD_URL)
            app = create_app("development")
            assert str(app.config["SQLALCHEMY_DATABASE_URI"]) == app_url  # app account, not migrator
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_application_code_never_reads_the_variable(self):
        for path in (BACKEND_DIR / "app").rglob("*.py"):
            if path.name == "migration_target.py":
                continue
            assert OVERRIDE_VAR not in path.read_text(), f"{path} must not read {OVERRIDE_VAR}"


# ---------------------------------------------------------------------------
# Subprocess tests: real Alembic, no real database
# ---------------------------------------------------------------------------

@contextmanager
def alembic_runner(*, with_private_file=False):
    """Alembic in a subprocess; HOME -> fresh temporary directory (subprocess only)."""
    with tempfile.TemporaryDirectory(prefix="wpms-alembic-override-") as tmp:
        if with_private_file:
            d = Path(tmp) / "Documents" / "Private" / "WPMS-LEO"
            d.mkdir(parents=True)
            (d / "backend.env").write_text(
                f"SECRET_KEY={'k' * 64}\nDATABASE_URL=sqlite:///{Path(tmp) / 'app.db'}\n"
            )
        base_env = {k: v for k, v in os.environ.items()
                    if k not in {OVERRIDE_VAR, "ALEMBIC_EXPECTED_DATABASE", "FLASK_ENV", "DATABASE_URL", "SECRET_KEY"}}
        base_env.update({"HOME": tmp, "FLASK_ENV": "development"})

        def run(*args, **extra_env):
            return subprocess.run(
                [sys.executable, "-m", "alembic", *args],
                cwd=BACKEND_DIR, env=dict(base_env, **extra_env),
                capture_output=True, text=True, timeout=120,
            )

        yield run, Path(tmp)


def test_offline_sql_uses_override_without_private_file():
    with alembic_runner(with_private_file=False) as (run, _):
        result = run("upgrade", "0001_phase1_master_data:head", "--sql", **{OVERRIDE_VAR: GOOD_URL})
        assert result.returncode == 0, result.stderr
        assert "ALTER TABLE audit_logs MODIFY action ENUM(" in result.stdout  # MySQL dialect = override used
        assert "LOGIN_SUCCESS" in result.stdout
        assert "database 'wpms_leo_dev' via ALEMBIC_DATABASE_URL" in result.stderr
        assert secrets_absent(result.stdout + result.stderr)


def test_wrong_target_database_refused_before_connecting():
    with alembic_runner() as (run, _):
        bad = GOOD_URL.replace("/wpms_leo_dev?", "/wpms_db?")
        result = run("upgrade", "head", **{OVERRIDE_VAR: bad})
        assert result.returncode != 0
        assert "must target 'wpms_leo_dev'" in result.stderr
        assert "Nothing was changed" in result.stderr
        assert secrets_absent(result.stdout + result.stderr)


def test_connection_failure_output_does_not_leak_password():
    with alembic_runner() as (run, _):
        unreachable = GOOD_URL.replace("127.0.0.1:3306", "127.0.0.1:1")  # nothing listens here
        result = run("upgrade", "head", **{OVERRIDE_VAR: unreachable})
        assert result.returncode != 0
        assert "Can't connect" in result.stderr or "OperationalError" in result.stderr
        assert secrets_absent(result.stdout + result.stderr)


def test_invalid_environment_refused_with_override():
    with alembic_runner() as (run, _):
        result = run("upgrade", "head", FLASK_ENV="staging", **{OVERRIDE_VAR: GOOD_URL})
        assert result.returncode != 0 and "Unknown environment" in result.stderr
        assert secrets_absent(result.stdout + result.stderr)


def test_without_override_existing_behaviour_unchanged():
    with alembic_runner(with_private_file=True) as (run, tmp):
        result = run("upgrade", "head")
        assert result.returncode == 0, result.stderr
        assert "via application configuration" in result.stderr
        assert (tmp / "app.db").exists()


def test_without_override_and_without_private_file_still_fails_clearly():
    with alembic_runner(with_private_file=False) as (run, _):
        result = run("upgrade", "head")
        assert result.returncode != 0
        assert "Private environment file not found" in result.stderr
