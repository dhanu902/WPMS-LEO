"""
CLI tests: `flask seed-roles` and `flask create-admin` (Step 8.64).

Run against the isolated in-memory test database only. Passwords are
fictional and supplied by patching getpass (never as CLI arguments).
"""
import pytest
from sqlalchemy import func, select

import app.cli as cli_module
from app.cli import (
    AdminCreationError,
    create_first_admin,
    normalise_admin_details,
    seed_roles,
)
from app.models.user import AuditLog, Role, User, UserRoleEnum

GOOD_PASSWORD = "Washing-Plant-2026!"
ALL_ROLES = sorted(r.value for r in UserRoleEnum)


@pytest.fixture
def runner(app):
    return app.test_cli_runner()


def feed_passwords(monkeypatch, *answers):
    answers = list(answers)
    prompts = []

    def fake_getpass(prompt=""):
        prompts.append(prompt)
        return answers.pop(0)

    monkeypatch.setattr(cli_module.getpass, "getpass", fake_getpass)
    return prompts


def role_names(db):
    return sorted(db.scalars(select(Role.name)).all())


def admin_args(**overrides):
    values = {"username": "plantadmin", "email": "admin@wpms.example", "full_name": "Plant Admin"}
    values.update(overrides)
    return ["create-admin", "--username", values["username"], "--email", values["email"],
            "--full-name", values["full_name"]]


# ---------------------------------------------------------------------------
# seed-roles
# ---------------------------------------------------------------------------

class TestSeedRoles:
    def test_creates_all_seven_roles(self, runner, db):
        result = runner.invoke(args=["seed-roles"])
        assert result.exit_code == 0, result.output
        assert role_names(db) == ALL_ROLES
        assert "Created 7 role(s)" in result.output

    def test_idempotent(self, runner, db):
        runner.invoke(args=["seed-roles"])
        second = runner.invoke(args=["seed-roles"])
        assert second.exit_code == 0
        assert "Created" not in second.output
        assert "Already present" in second.output
        assert db.scalar(select(func.count(Role.id))) == 7

    def test_preserves_existing_roles_descriptions_and_assignments(self, runner, db):
        custom = Role(name="AUDITOR", description="Custom role kept as-is")
        admin = Role(name="ADMIN", description="Edited by the business")
        user = User(username="existing", email="existing@example.test", full_name="Existing User")
        user.set_password("Existing-User-123")
        user.roles.extend([admin, custom])
        db.add_all([custom, admin, user])
        db.commit()

        result = runner.invoke(args=["seed-roles"])
        assert result.exit_code == 0, result.output
        db.expire_all()
        assert role_names(db) == sorted(ALL_ROLES + ["AUDITOR"])
        assert db.scalar(select(Role.description).where(Role.name == "ADMIN")) == "Edited by the business"
        reloaded = db.scalar(select(User).where(User.username == "existing"))
        assert reloaded.role_names == ["ADMIN", "AUDITOR"]
        assert "Created 6 role(s)" in result.output

    def test_rolls_back_on_failure(self, db, monkeypatch):
        def boom():
            db.flush()  # rows really written inside the transaction...
            assert db.scalar(select(func.count(Role.id))) == 7
            raise RuntimeError("simulated failure")  # ...then the commit fails
        monkeypatch.setattr(db, "commit", boom)
        with pytest.raises(RuntimeError):
            seed_roles(db)
        monkeypatch.undo()
        assert db.scalar(select(func.count(Role.id))) == 0

    def test_seeding_is_audited_with_cli_source(self, runner, db):
        runner.invoke(args=["seed-roles"])
        logs = db.scalars(select(AuditLog).where(AuditLog.entity_name == "roles")).all()
        assert len(logs) == 7
        assert all(log.new_state["_source"] == "cli:seed-roles" for log in logs)


# ---------------------------------------------------------------------------
# create-admin
# ---------------------------------------------------------------------------

class TestCreateAdmin:
    def test_creates_admin_with_hashed_password(self, runner, db, monkeypatch):
        runner.invoke(args=["seed-roles"])
        prompts = feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        result = runner.invoke(args=admin_args(username="PlantAdmin", email="Admin@WPMS.example"))
        assert result.exit_code == 0, result.output
        assert prompts == ["Password: ", "Confirm password: "]

        user = db.scalar(select(User).where(User.username == "plantadmin"))
        assert user is not None and user.email == "admin@wpms.example"   # normalised
        assert user.role_names == ["ADMIN"]
        assert user.is_active is True
        assert user.password_hash != GOOD_PASSWORD
        assert user.check_password(GOOD_PASSWORD)
        assert GOOD_PASSWORD not in result.output
        assert user.password_hash not in result.output

    def test_prompts_interactively_for_missing_fields(self, runner, db, monkeypatch):
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        result = runner.invoke(
            args=["create-admin"], input="plantadmin\nadmin@wpms.example\nPlant Admin\n"
        )
        assert result.exit_code == 0, result.output
        assert db.scalar(select(func.count(User.id))) == 1

    def test_password_cannot_be_passed_as_argument(self, runner, db):
        runner.invoke(args=["seed-roles"])
        result = runner.invoke(args=admin_args() + ["--password", GOOD_PASSWORD])
        assert result.exit_code != 0
        assert "No such option" in result.output
        assert db.scalar(select(func.count(User.id))) == 0

    def test_requires_seeded_roles(self, runner, db, monkeypatch):
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        result = runner.invoke(args=admin_args())
        assert result.exit_code != 0
        assert "flask seed-roles" in result.output
        assert db.scalar(select(func.count(User.id))) == 0

    def test_mismatched_confirmation_creates_nothing(self, runner, db, monkeypatch):
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD + "x")
        result = runner.invoke(args=admin_args())
        assert result.exit_code != 0 and "do not match" in result.output
        assert db.scalar(select(func.count(User.id))) == 0

    @pytest.mark.parametrize("password,fragment", [
        ("short-1", "at least 12"),
        ("plantadmin-2026", "username"),
        ("onlyletterspassword", "number or symbol"),
    ])
    def test_weak_passwords_rejected(self, runner, db, monkeypatch, password, fragment):
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, password, password)
        result = runner.invoke(args=admin_args())
        assert result.exit_code != 0
        assert fragment in result.output
        assert password not in result.output
        assert db.scalar(select(func.count(User.id))) == 0

    @pytest.mark.parametrize("field,value,fragment", [
        ("username", "ab", "Username must be"),
        ("username", "bad name!", "Username must be"),
        ("email", "not-an-email", "Email address is not valid"),
        ("full_name", "   ", "Full name is required"),
    ])
    def test_invalid_details_rejected_before_password_prompt(self, runner, db, monkeypatch, field, value, fragment):
        runner.invoke(args=["seed-roles"])
        prompts = feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        result = runner.invoke(args=admin_args(**{field: value}))
        assert result.exit_code != 0
        assert fragment in result.output
        assert prompts == []  # never asked for a password
        assert db.scalar(select(func.count(User.id))) == 0

    def test_second_bootstrap_admin_rejected(self, runner, db, monkeypatch):
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        assert runner.invoke(args=admin_args()).exit_code == 0

        prompts = feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        result = runner.invoke(args=admin_args(username="secondadmin", email="second@wpms.example"))
        assert result.exit_code != 0
        assert "administrator account already exists" in result.output
        assert prompts == []
        assert db.scalar(select(func.count(User.id))) == 1

    def test_existing_inactive_admin_still_blocks_bootstrap(self, db):
        from conftest import make_user
        make_user(db, "oldadmin", ["ADMIN"], is_active=False)
        with pytest.raises(AdminCreationError, match="already exists"):
            create_first_admin(db, normalise_admin_details("newadmin", "n@wpms.example", "New"), GOOD_PASSWORD)

    def test_duplicate_username_and_email_rejected(self, db):
        from conftest import make_user
        make_user(db, "plantadmin", ["STOREKEEPER"], email="admin@wpms.example")
        details = normalise_admin_details("PlantAdmin", "ADMIN@wpms.example", "Someone")
        with pytest.raises(AdminCreationError) as err:
            create_first_admin(db, details, GOOD_PASSWORD)
        assert "That username is already taken." in err.value.problems
        assert "That email address is already registered." in err.value.problems
        assert db.scalar(select(func.count(User.id))) == 1  # existing user untouched

    def test_rollback_when_commit_fails(self, db, monkeypatch):
        seed_roles(db)

        def boom():
            db.flush()  # user, role link and audit row written in the transaction...
            assert db.scalar(select(func.count(User.id))) == 1
            raise RuntimeError("simulated database failure")  # ...then commit fails
        monkeypatch.setattr(db, "commit", boom)
        details = normalise_admin_details("plantadmin", "admin@wpms.example", "Plant Admin")
        with pytest.raises(RuntimeError):
            create_first_admin(db, details, GOOD_PASSWORD)
        monkeypatch.undo()

        assert db.scalar(select(func.count(User.id))) == 0
        assert db.scalar(
            select(func.count(AuditLog.id)).where(AuditLog.entity_name == "users")
        ) == 0  # audit row rolled back together with the user

    def test_admin_creation_audited_without_secrets(self, runner, db, monkeypatch):
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        runner.invoke(args=admin_args())
        log = db.scalar(select(AuditLog).where(AuditLog.entity_name == "users"))
        assert log.new_state["username"] == "plantadmin"
        assert log.new_state["roles"] == ["ADMIN"]
        assert log.new_state["_source"] == "cli:create-admin"
        text = str(log.new_state)
        assert "password_hash" not in text and "scrypt" not in text.lower()
        assert GOOD_PASSWORD not in text
        assert log.new_state["must_change_password"] is False  # boolean flag only

    def test_new_admin_can_log_in(self, runner, db, monkeypatch, app):
        from conftest import api_login
        runner.invoke(args=["seed-roles"])
        feed_passwords(monkeypatch, GOOD_PASSWORD, GOOD_PASSWORD)
        runner.invoke(args=admin_args())
        resp = api_login(app.test_client(), "plantadmin", GOOD_PASSWORD)
        assert resp.status_code == 200
        assert resp.get_json()["data"]["user"]["roles"] == ["ADMIN"]
