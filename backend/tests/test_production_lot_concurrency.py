"""
Real-transaction tests for Production Lot allocation (Steps 9.3.1 / 9.3.1A).

SQLite cannot reproduce InnoDB row locking, so these run only against a
dedicated, disposable MySQL or MariaDB test database (opt-in):

    WPMS_TEST_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/<name>_test
    WPMS_TEST_MYSQL_URL=mariadb+pymysql://user:pw@127.0.0.1:3306/<name>_test   (MariaDB server)

The database name MUST end in "_test" (a minimum safeguard, not proof that
the database is disposable): its tables are dropped and recreated.
Without the variable every test here is reported as SKIPPED (never as passed).

Every case asserts the invariant: committed DRAFT allocation <= received qty.

Worker infrastructure (9.3.1A)
  * Workers start together through a barrier with a bounded wait, and are
    joined with a deadline. A worker still running after it has its
    database connections KILLed (they are tracked per thread) and is joined
    again; if it still runs, the test fails, table teardown is skipped and
    every later test in the run fails at setup instead of being contaminated.
  * Every worker closes its session (rolling back anything open).
  * Exceptions are captured with their type and message; database
    credentials are redacted from anything reported.
  * Race windows are created deterministically: the worker that holds the
    item lock waits until every other active worker is observed blocked in
    its locking statement (SELECT ... FOR UPDATE on grn_items) before it
    continues. The negative control uses a barrier so both unprotected
    transactions read before either writes.
"""
import os
import threading
import time
import traceback
from datetime import date

import pytest
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

import app.audit as audit
import app.services.production_lot_service as lot_svc
from app.audit import install_audit_listener
from app.models.base import Base
from app.models.customer import Customer
from app.models.grn import DocumentSequence, GrnItem
from app.models.production_lot import ProductionLot, ProductionLotStatusEnum
from app.models.user import AuditActionEnum, AuditLog
from app.services import document_sequence_service as sequences
from app.services.errors import ServiceError
from app.services.grn_service import GrnService
from app.services.style_service import StyleService
from conftest import make_user

MYSQL_URL = os.getenv("WPMS_TEST_MYSQL_URL")
pytestmark = pytest.mark.skipif(not MYSQL_URL, reason="set WPMS_TEST_MYSQL_URL to a dedicated *_test database")
Lots = lot_svc.ProductionLotService
DRAFT = ProductionLotStatusEnum.DRAFT
BARRIER_TIMEOUT = 30
WORKER_DEADLINE = 90
BLOCKED_TIMEOUT = 20

# Threads that could not be stopped; once non-empty, no further test may run.
_STUCK_WORKERS = []


def _redact(message: str) -> str:
    password = make_url(MYSQL_URL).password if MYSQL_URL else None
    return message.replace(password, "***") if password else message


def _url():
    url = make_url(MYSQL_URL)
    if url.get_backend_name() not in sequences.MYSQL_FAMILY or not (url.database or "").endswith("_test"):
        pytest.fail("WPMS_TEST_MYSQL_URL must be a mysql+/mariadb+ URL whose database name ends in '_test'")
    return url


class Workers:
    """Tracks which threads are blocked in the item lock and which server
    connections each thread uses, for deterministic coordination and cleanup."""

    LOCK_MARK = ("FOR UPDATE", "grn_items")

    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.Lock()
        self.blocked = set()            # thread idents inside the item-lock statement
        self.active = set()             # worker thread idents not yet finished
        self.connections = {}           # thread ident -> server connection ids
        event.listen(engine, "checkout", self._checkout)
        event.listen(engine, "before_cursor_execute", self._before)
        event.listen(engine, "after_cursor_execute", self._after)
        event.listen(engine, "handle_error", self._error)

    def remove(self):
        for name, fn in (("checkout", self._checkout), ("before_cursor_execute", self._before),
                         ("after_cursor_execute", self._after), ("handle_error", self._error)):
            event.remove(self.engine, name, fn)

    def _checkout(self, dbapi_conn, _record, _proxy):
        with self.lock:
            self.connections.setdefault(threading.get_ident(), set()).add(dbapi_conn.thread_id())

    def _before(self, conn, cursor, statement, *args):
        if all(m in statement for m in self.LOCK_MARK):
            with self.lock:
                self.blocked.add(threading.get_ident())

    def _after(self, conn, cursor, statement, *args):
        with self.lock:
            self.blocked.discard(threading.get_ident())

    def _error(self, context):
        with self.lock:
            self.blocked.discard(threading.get_ident())

    def wait_until_others_blocked(self):
        """Called by the worker that holds the item lock: wait until every other
        active worker is inside its locking statement (and therefore waiting)."""
        me = threading.get_ident()
        deadline = time.monotonic() + BLOCKED_TIMEOUT
        while True:
            with self.lock:
                others = self.active - {me}
                if others and others <= self.blocked:
                    break
                if not others:
                    return
            if time.monotonic() > deadline:
                raise AssertionError(f"other workers did not block on the item lock within {BLOCKED_TIMEOUT}s")
            time.sleep(0.01)
        time.sleep(0.1)                 # the statement has been sent; let it reach the server

    def kill(self, idents):
        ids = sorted({cid for i in idents for cid in self.connections.get(i, ())})
        if not ids:
            return []
        with self.engine.connect() as admin:
            for cid in ids:
                try:
                    admin.exec_driver_sql(f"KILL {int(cid)}")
                except Exception:       # already gone
                    pass
        return ids


@pytest.fixture
def engine():
    if any(t.is_alive() for t in _STUCK_WORKERS):
        pytest.fail("A previous test left worker threads running; refusing to continue on this database")
    eng = create_engine(_url(), pool_size=12, max_overflow=8, pool_pre_ping=True)
    with eng.connect() as c:
        current = c.execute(text("SELECT DATABASE()")).scalar()
        if not current or not current.endswith("_test"):
            pytest.fail(f"connected database {current!r} is not a *_test database")
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    try:
        yield eng
    finally:
        if any(t.is_alive() for t in _STUCK_WORKERS):
            eng.dispose()
            pytest.fail("worker threads still running: tables were NOT dropped")
        Base.metadata.drop_all(eng)
        eng.dispose()


@pytest.fixture
def workers(engine):
    w = Workers(engine)
    yield w
    w.remove()


@pytest.fixture
def factory(engine, workers):
    maker = sessionmaker(bind=engine, autoflush=False)
    install_audit_listener(maker)
    return maker


@pytest.fixture
def world(factory):
    """One confirmed GRN with two items (550 and 300 pieces) plus several 10-piece items."""
    s = factory()
    try:
        user_id = make_user(s, "planner", ["PRODUCTION_MANAGER"]).id
        customer = Customer(code="CUST-A", company_name="Fictional A", billing_address="1 Test Road")
        s.add(customer)
        s.commit()
        styles = [StyleService.create_or_reuse(s, {"customer_id": customer.id, "style_code": f"ST-{i}"})[0]["id"]
                  for i in range(10)]
        lines = [{"style_id": styles[0], "received_qty": 550}, {"style_id": styles[1], "received_qty": 300}]
        lines += [{"style_id": sid, "received_qty": 10} for sid in styles[2:]]
        grn = GrnService.create_draft(s, {"paper_grn_number": "000125", "customer_id": customer.id,
                                          "received_date": date.today().isoformat(), "items": lines}, user_id)
        GrnService.confirm(s, grn["id"], {"version": 1}, user_id)
        items = [i["id"] for i in grn["items"]]
        return {"user": user_id, "item": items[0], "item300": items[1], "small": items[2:]}
    finally:
        s.close()


def run_concurrently(factory, workers, operations):
    """Run each operation in its own thread and session. Returns
    [(code, payload)], code = "ok" | ServiceError code | "error:<Type>: <message>"."""
    n = len(operations)
    barrier = threading.Barrier(n)
    results = [None] * n

    def worker(i, op):
        me = threading.get_ident()
        with workers.lock:
            workers.active.add(me)
        s = factory()
        try:
            barrier.wait(timeout=BARRIER_TIMEOUT)
            results[i] = ("ok", op(s))
        except ServiceError as err:
            results[i] = (err.code, err.message)
        except threading.BrokenBarrierError:
            results[i] = ("error:BrokenBarrierError: workers did not start together", None)
        except Exception as err:  # captured for the assertion message
            tb = "".join(traceback.format_exception_only(type(err), err)).strip()
            results[i] = (f"error:{type(err).__name__}: {_redact(tb)}"[:2000], None)
        finally:
            try:
                s.close()               # rolls back anything still open
            finally:
                with workers.lock:
                    workers.active.discard(me)

    threads = [threading.Thread(target=worker, args=(i, op), name=f"lot-worker-{i}", daemon=True)
               for i, op in enumerate(operations)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + WORKER_DEADLINE
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.monotonic()))
    alive = [t for t in threads if t.is_alive()]
    if alive:
        killed = workers.kill([t.ident for t in alive])
        for t in alive:
            t.join(timeout=15)
        still = [t for t in alive if t.is_alive()]
        if still:
            _STUCK_WORKERS.extend(still)
            pytest.fail(f"{len(still)} worker(s) still running after {WORKER_DEADLINE}s and KILL of "
                        f"connections {killed}; teardown is skipped. Results so far: {results}")
        pytest.fail(f"{len(alive)} worker(s) exceeded {WORKER_DEADLINE}s; their connections {killed} were "
                    f"killed and the threads stopped. Results: {results}")
    assert all(r is not None for r in results), results
    return results


def codes(results):
    return sorted(r[0] for r in results)


def allocated(factory, item_id):
    s = factory()
    try:
        return int(s.scalar(select(func.coalesce(func.sum(ProductionLot.planned_qty), 0)).where(
            ProductionLot.grn_item_id == item_id, ProductionLot.status == DRAFT)))
    finally:
        s.close()


def received(factory, item_id):
    s = factory()
    try:
        return s.get(GrnItem, item_id).received_qty
    finally:
        s.close()


def assert_invariant(factory, item_id):
    assert allocated(factory, item_id) <= received(factory, item_id)


def new_lot(factory, world, item_id, qty):
    s = factory()
    try:
        return Lots.create_draft(s, {"grn_item_id": item_id, "planned_qty": qty}, world["user"])
    finally:
        s.close()


def create_op(world, item_id, qty):
    return lambda s: Lots.create_draft(s, {"grn_item_id": item_id, "planned_qty": qty}, world["user"])


def hold_after_allocation_read(monkeypatch, workers):
    """Deterministic race window: the lock holder pauses right after reading the
    current allocation until every other worker is blocked on the item lock."""
    real = lot_svc._locked_draft_lots

    def held(session, item_id):
        rows = real(session, item_id)
        workers.wait_until_others_blocked()
        return rows
    monkeypatch.setattr(lot_svc, "_locked_draft_lots", held)


def db_snapshot(factory):
    s = factory()
    try:
        lots = [(l.id, l.lot_number, l.planned_qty, l.status.value, l.row_version, l.cancel_reason)
                for l in s.scalars(select(ProductionLot).order_by(ProductionLot.id))]
        audits = [(a.id, a.user_id, a.entity_id, a.action.value, a.old_state, a.new_state)
                  for a in s.scalars(select(AuditLog).where(AuditLog.entity_name == "production_lots")
                                     .order_by(AuditLog.id))]
        seq = s.scalar(select(DocumentSequence.next_value).where(DocumentSequence.sequence_name == "LOT"))
        return lots, audits, seq
    finally:
        s.close()


# ---------------------------------------------------------------------------
# Allocation under contention
# ---------------------------------------------------------------------------

def test_two_creations_exceeding_available(factory, workers, world, monkeypatch):
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [create_op(world, world["item"], 300)] * 2)
    assert codes(results) == ["INSUFFICIENT_AVAILABLE_QTY", "ok"], results
    assert allocated(factory, world["item"]) == 300


def test_negative_control_without_locks_over_allocates(factory, workers, world, monkeypatch):
    """Proves the test above can detect the bug: with plain (non-locking) reads
    both transactions read 550 available before either writes, and both commit."""
    both_read = threading.Barrier(2)

    def no_lock_source(session, item_id):
        return None, session.get(GrnItem, item_id)

    def plain_lots(session, item_id):
        rows = list(session.scalars(select(ProductionLot).where(
            ProductionLot.grn_item_id == item_id, ProductionLot.status == DRAFT)))
        both_read.wait(timeout=BARRIER_TIMEOUT)
        return rows
    monkeypatch.setattr(lot_svc, "_lock_source", no_lock_source)
    monkeypatch.setattr(lot_svc, "_locked_draft_lots", plain_lots)
    results = run_concurrently(factory, workers, [create_op(world, world["item"], 300)] * 2)
    assert [r[0] for r in results] == ["ok", "ok"], results
    assert allocated(factory, world["item"]) == 600 > received(factory, world["item"])


def test_simultaneous_allocations_exactly_filling_the_item(factory, workers, world, monkeypatch):
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [create_op(world, world["item"], 110)] * 5)
    assert [r[0] for r in results] == ["ok"] * 5, results
    assert allocated(factory, world["item"]) == 550
    with pytest.raises(ServiceError) as err:
        new_lot(factory, world, world["item"], 1)
    assert err.value.code == "INSUFFICIENT_AVAILABLE_QTY"


def test_concurrent_modification_of_different_lots(factory, workers, world, monkeypatch):
    a = new_lot(factory, world, world["item"], 200)
    b = new_lot(factory, world, world["item"], 200)            # 150 left
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [
        lambda s: Lots.update_draft(s, a["id"], {"version": 1, "planned_qty": 350}, world["user"]),
        lambda s: Lots.update_draft(s, b["id"], {"version": 1, "planned_qty": 350}, world["user"]),
    ])
    assert codes(results) == ["INSUFFICIENT_AVAILABLE_QTY", "ok"], results
    assert allocated(factory, world["item"]) == 550


def test_concurrent_modification_and_creation(factory, workers, world, monkeypatch):
    lot = new_lot(factory, world, world["item"], 300)          # 250 left
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [
        lambda s: Lots.update_draft(s, lot["id"], {"version": 1, "planned_qty": 450}, world["user"]),
        create_op(world, world["item"], 200),
    ])
    assert codes(results) == ["INSUFFICIENT_AVAILABLE_QTY", "ok"], results
    assert_invariant(factory, world["item"])
    assert allocated(factory, world["item"]) in (450, 500)


def test_concurrent_cancellation_and_creation(factory, workers, world, monkeypatch):
    lot = new_lot(factory, world, world["item"], 550)          # fully allocated
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [
        lambda s: Lots.cancel(s, lot["id"], {"version": 1, "reason": "Re-plan"}, world["user"]),
        create_op(world, world["item"], 550),
    ])
    got = [r[0] for r in results]
    assert got[0] == "ok", results
    assert got[1] in ("ok", "INSUFFICIENT_AVAILABLE_QTY"), results   # depends on who got the lock first
    assert_invariant(factory, world["item"])
    assert allocated(factory, world["item"]) == (550 if got[1] == "ok" else 0)


def test_repeated_stale_version_updates(factory, workers, world):
    lot = new_lot(factory, world, world["item"], 100)
    results = run_concurrently(factory, workers, [
        (lambda q: lambda s: Lots.update_draft(s, lot["id"], {"version": 1, "planned_qty": q}, world["user"]))(q)
        for q in (101, 102, 103, 104)
    ])
    assert codes(results) == ["STALE_VERSION"] * 3 + ["ok"], results
    s = factory()
    try:
        row = s.get(ProductionLot, lot["id"])
        assert row.row_version == 2 and row.planned_qty in (101, 102, 103, 104)
    finally:
        s.close()


def test_simultaneous_first_use_numbering(factory, workers, world):
    """No LOT sequence row exists yet; 8 lots on 8 different items at once.
    Runs the separate-transaction initialisation for the URL's dialect
    (mysql or mariadb); it must be selected for both."""
    assert factory.kw["bind"].dialect.name in sequences.MYSQL_FAMILY
    results = run_concurrently(factory, workers, [create_op(world, item_id, 5) for item_id in world["small"]])
    assert [r[0] for r in results] == ["ok"] * 8, results
    numbers = sorted(r[1]["lot_number"] for r in results)
    year = date.today().year
    assert numbers == [f"LOT-{year}-{i:06d}" for i in range(1, 9)]


def test_numbering_under_item_locks_mixed_with_failures(factory, workers, world, monkeypatch):
    """Concurrent creations on one item where some fail: committed numbers stay unique."""
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [create_op(world, world["item300"], 100)] * 5)
    oks = [r[1]["lot_number"] for r in results if r[0] == "ok"]
    assert len(oks) == 3 and len(set(oks)) == 3, results
    assert codes(results).count("INSUFFICIENT_AVAILABLE_QTY") == 2, results
    assert allocated(factory, world["item300"]) == 300


def test_earlier_snapshot_then_wait_for_allocation_lock(factory, world):
    """Transaction A reads the lots (establishing its REPEATABLE READ snapshot),
    B then commits a 500-piece lot, and only afterwards A tries to allocate
    100 pieces. A must see B's lot (locking reads) and be refused."""
    a = factory()
    try:
        assert a.scalar(select(func.count()).select_from(ProductionLot)) == 0      # snapshot taken now
        new_lot(factory, world, world["item"], 500)                               # B commits
        assert a.scalar(select(func.count()).select_from(ProductionLot)) == 0      # old snapshot
        with pytest.raises(ServiceError) as err:
            Lots.create_draft(a, {"grn_item_id": world["item"], "planned_qty": 100}, world["user"])
        assert err.value.code == "INSUFFICIENT_AVAILABLE_QTY"
    finally:
        a.close()
    assert allocated(factory, world["item"]) == 500


def test_failed_concurrent_attempts_leave_no_audit_rows(factory, workers, world, monkeypatch):
    """Two 300-piece creations race for a 550-piece item. (Strengthened in
    9.3.1A after one unexplained failure; see the 9.3.1A report.)"""
    hold_after_allocation_read(monkeypatch, workers)
    results = run_concurrently(factory, workers, [create_op(world, world["item"], 300)] * 2)
    lots, audits, _seq = db_snapshot(factory)
    diagnostics = f"results={results} lots={lots} audits={audits}"
    assert codes(results) == ["INSUFFICIENT_AVAILABLE_QTY", "ok"], diagnostics
    assert not any(r[0].startswith("error:") for r in results), diagnostics
    ok = next(r[1] for r in results if r[0] == "ok")
    assert len(lots) == 1, diagnostics
    lot_id, lot_number, qty, status, version, _reason = lots[0]
    assert (lot_id, lot_number, qty, status, version) == (ok["id"], ok["lot_number"], 300, "DRAFT", 1), diagnostics
    assert allocated(factory, world["item"]) == 300
    assert received(factory, world["item"]) - allocated(factory, world["item"]) == 250
    assert len(audits) == 1, diagnostics
    _aid, _user, entity_id, action, old, new = audits[0]
    assert action == "INSERT" and entity_id == str(lot_id) and old is None, diagnostics
    assert new["lot_number"] == lot_number and new["planned_qty"] == 300 and new["status"] == "DRAFT"
    assert new["grn_item_id"] == world["item"] and new["created_by_id"] == world["user"] and new["row_version"] == 1
    assert_invariant(factory, world["item"])


# ---------------------------------------------------------------------------
# Lock waits
# ---------------------------------------------------------------------------

def test_lock_wait_timeout_is_reported_without_partial_writes(engine, factory, world):
    """A request that cannot get the item lock in time is rolled back and
    reported as CONCURRENT_UPDATE — nothing is written.

    The 1-second timeout is set by init_command on every connection of a
    dedicated, unpooled engine, so it applies to the connection the service
    actually writes on (the service ends its first transaction and may get
    another pooled connection) and cannot leak into other tests."""
    short = create_engine(_url(), poolclass=NullPool,
                          connect_args={"init_command": "SET SESSION innodb_lock_wait_timeout = 1"})
    short_maker = sessionmaker(bind=short, autoflush=False)
    install_audit_listener(short_maker)
    holder = factory()
    blocked = short_maker()
    try:
        holder.execute(select(GrnItem).where(GrnItem.id == world["item"]).with_for_update()).first()
        started = time.monotonic()
        with pytest.raises(ServiceError) as err:
            Lots.create_draft(blocked, {"grn_item_id": world["item"], "planned_qty": 10}, world["user"])
        waited = time.monotonic() - started
        assert err.value.code == "CONCURRENT_UPDATE" and "Nothing was saved" in err.value.message
        assert waited < 15, f"waited {waited:.1f}s: the short timeout was not applied to the write connection"
    finally:
        holder.rollback()
        holder.close()
        blocked.close()
        short.dispose()
    assert allocated(factory, world["item"]) == 0
    with engine.connect() as c:               # the shared pool kept the server default
        assert int(c.execute(text("SELECT @@SESSION.innodb_lock_wait_timeout")).scalar()) != 1


def test_waiting_transaction_sees_allocation_committed_while_it_waited(factory, workers, world):
    """B holds the item lock and has inserted (not yet committed) a 500-piece
    lot; A starts allocating 100 pieces and blocks on the lock; B commits.
    A must then see B's lot and be refused."""
    holder = factory()
    outcome = {}
    try:
        holder.connection(execution_options={"isolation_level": "READ COMMITTED"})
        holder.execute(select(GrnItem).where(GrnItem.id == world["item"]).with_for_update()).first()
        holder.add(ProductionLot(lot_number="LOT-2099-000001", grn_item_id=world["item"], planned_qty=500,
                                 status=DRAFT, row_version=1, created_by_id=world["user"]))
        holder.flush()

        def a_allocates():
            s = factory()
            try:
                Lots.create_draft(s, {"grn_item_id": world["item"], "planned_qty": 100}, world["user"])
                outcome["code"] = "ok"
            except ServiceError as err:
                outcome["code"] = err.code
            except Exception as err:
                outcome["code"] = f"error:{type(err).__name__}: {_redact(str(err))}"
            finally:
                s.close()

        t = threading.Thread(target=a_allocates, daemon=True)
        t.start()
        deadline = time.monotonic() + BLOCKED_TIMEOUT
        while t.ident not in workers.blocked:      # A is inside its locking statement
            assert t.is_alive() and time.monotonic() < deadline, f"A never blocked: {outcome}"
            time.sleep(0.01)
        time.sleep(0.1)
        assert t.is_alive()
        holder.commit()
        t.join(timeout=60)
        if t.is_alive():
            workers.kill([t.ident])
            t.join(timeout=15)
            if t.is_alive():
                _STUCK_WORKERS.append(t)
            pytest.fail("A did not finish after B committed")
    finally:
        holder.close()
    assert outcome["code"] == "INSUFFICIENT_AVAILABLE_QTY", outcome
    assert allocated(factory, world["item"]) == 500


# ---------------------------------------------------------------------------
# Audit atomicity under failure injection (real separate connections)
# ---------------------------------------------------------------------------

def _fail_response(monkeypatch):
    def boom(_session, _lot):
        raise RuntimeError("simulated failure while preparing the response")
    monkeypatch.setattr(lot_svc, "lot_detail", boom)


def _statements(engine):
    seen = []

    def before(conn, cursor, statement, *args):
        seen.append(statement)
    event.listen(engine, "before_cursor_execute", before)
    return seen, lambda: event.remove(engine, "before_cursor_execute", before)


def test_failed_first_creation_commits_nothing_but_the_counter_row(engine, factory, world, monkeypatch):
    seen, stop = _statements(engine)
    _fail_response(monkeypatch)
    s = factory()
    try:
        with pytest.raises(RuntimeError):
            Lots.create_draft(s, {"grn_item_id": world["item"], "planned_qty": 60}, world["user"])
    finally:
        s.close()
        stop()
    assert any(x.startswith("INSERT INTO production_lots") for x in seen)
    assert any(x.startswith("INSERT INTO audit_logs") for x in seen)
    lots, audits, seq = db_snapshot(factory)                  # separate session and connection
    assert lots == [] and audits == []
    assert seq == 1          # the row was initialised in its own transaction on purpose; no value consumed
    assert allocated(factory, world["item"]) == 0


@pytest.mark.parametrize("operation", ["create", "update", "cancel"])
def test_failure_before_commit_rolls_back_change_and_audit(operation, engine, factory, world, monkeypatch):
    base = new_lot(factory, world, world["item"], 50)
    before = db_snapshot(factory)
    seen, stop = _statements(engine)
    _fail_response(monkeypatch)
    s = factory()
    try:
        with pytest.raises(RuntimeError):
            if operation == "create":
                Lots.create_draft(s, {"grn_item_id": world["item"], "planned_qty": 60}, world["user"])
            elif operation == "update":
                Lots.update_draft(s, base["id"], {"version": 1, "planned_qty": 70}, world["user"])
            else:
                Lots.cancel(s, base["id"], {"version": 1, "reason": "x"}, world["user"])
    finally:
        s.close()
        stop()
    business = "INSERT INTO production_lots" if operation == "create" else "UPDATE production_lots"
    assert any(x.startswith(business) for x in seen) and any(x.startswith("INSERT INTO audit_logs") for x in seen)
    after = db_snapshot(factory)
    assert after == before        # quantity, status, row_version, audit history and counter unchanged
    assert after[1][0][3] == "INSERT" and len(after[1]) == 1
    assert allocated(factory, world["item"]) == 50


@pytest.mark.parametrize("operation", ["create", "cancel"])
def test_failed_audit_insert_prevents_the_business_change(operation, factory, world, monkeypatch):
    base = new_lot(factory, world, world["item"], 40)
    before = db_snapshot(factory)
    real = audit._build_rows

    def broken(session):
        rows = real(session)
        for row in rows:
            row["entity_name"] = None
        return rows
    monkeypatch.setattr(audit, "_build_rows", broken)
    s = factory()
    try:
        with pytest.raises(IntegrityError):
            if operation == "create":
                Lots.create_draft(s, {"grn_item_id": world["item"], "planned_qty": 41}, world["user"])
            else:
                Lots.cancel(s, base["id"], {"version": 1, "reason": "x"}, world["user"])
    finally:
        s.close()
    assert db_snapshot(factory) == before


def test_no_sql_after_commit_on_real_server(engine, factory, world):
    new_lot(factory, world, world["item"], 1)   # counter row exists: its separate first-use commit is not in play
    commits = {"n": 0}
    after = []

    def before(conn, cursor, statement, *args):
        if commits["n"]:
            after.append(statement)

    def on_commit(conn):
        commits["n"] += 1
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "commit", on_commit)
    s = factory()
    try:
        created = Lots.create_draft(s, {"grn_item_id": world["item"], "planned_qty": 25}, world["user"])
        assert commits["n"] == 1 and after == []
        commits["n"] = 0
        Lots.update_draft(s, created["id"], {"version": 1, "planned_qty": 26}, world["user"])
        assert commits["n"] == 1 and after == []
        commits["n"] = 0
        cancelled = Lots.cancel(s, created["id"], {"version": 2, "reason": "x"}, world["user"])
        assert commits["n"] == 1 and after == []
    finally:
        s.close()
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "commit", on_commit)
    assert cancelled["status"] == "CANCELLED" and cancelled["allocation"]["allocated_qty"] == 1
