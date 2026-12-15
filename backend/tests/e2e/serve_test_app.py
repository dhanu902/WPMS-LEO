"""
Test-only backend for the browser tests: the real application with the
TESTING configuration (in-memory SQLite, isolated test secret). It never
reads the private environment file or touches a real database.

Seeds fictional users:
    admin        ADMIN (normal password)
    clerk        STOREKEEPER
    finance      FINANCE_OFFICER
    operator     FLOOR_OPERATOR
    planner      PRODUCTION_MANAGER (read-only for styles and GRNs)
and two fictional customers (CUST-E2E-A active, CUST-E2E-B active), plus two
"legacy" GRNs for CUST-E2E-A recorded before paper GRN numbers existed
(paper_grn_number NULL, as migration 0005 leaves them): one confirmed
(remarks "legacy confirmed") and one draft (remarks "legacy draft").
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))   # backend/
sys.path.insert(0, os.path.dirname(HERE))                    # backend/tests

from app import create_app  # noqa: E402
from app.models.base import Base  # noqa: E402
from conftest import make_user  # noqa: E402
from app.models.customer import Customer  # noqa: E402

app = create_app("testing")
Base.metadata.create_all(app.extensions["sqlalchemy_engine"])
with app.app_context():
    db = app.extensions["sqlalchemy_session"]()
    make_user(db, "admin", ["ADMIN"], email="admin@wpms.example")
    make_user(db, "clerk", ["STOREKEEPER"], email="clerk@wpms.example")
    make_user(db, "finance", ["FINANCE_OFFICER"], email="finance@wpms.example")
    make_user(db, "operator", ["FLOOR_OPERATOR"], email="operator@wpms.example")
    make_user(db, "planner", ["PRODUCTION_MANAGER"], email="planner@wpms.example")
    db.add_all([
        Customer(code="CUST-E2E-A", company_name="Fictional Denim Co", billing_address="1 Test Road"),
        Customer(code="CUST-E2E-B", company_name="Fictional Knits Ltd", billing_address="2 Test Road"),
    ])
    db.commit()

    # Legacy GRNs: created normally, then the paper number removed, which is
    # exactly the state migration 0005 leaves pre-existing GRNs in.
    from datetime import date  # noqa: E402
    from app.models.grn import Grn  # noqa: E402
    from app.services.grn_service import GrnService  # noqa: E402
    from app.services.style_service import StyleService  # noqa: E402
    from sqlalchemy import select  # noqa: E402
    from app.models.user import User  # noqa: E402
    admin_id = db.scalar(select(User.id).where(User.username == "admin"))
    cust_a = db.scalar(select(Customer.id).where(Customer.code == "CUST-E2E-A"))
    style, _ = StyleService.create_or_reuse(db, {"customer_id": cust_a, "style_code": "LEGACY-STYLE"})
    for paper, remarks, confirm in (("LEGACY-TMP-1", "legacy confirmed", True), ("LEGACY-TMP-2", "legacy draft", False)):
        grn = GrnService.create_draft(db, {
            "paper_grn_number": paper, "customer_id": cust_a, "received_date": date.today().isoformat(),
            "remarks": remarks, "items": [{"style_id": style["id"], "received_qty": 30}],
        }, admin_id)
        if confirm:
            GrnService.confirm(db, grn["id"], {"version": 1}, admin_id)
        row = db.get(Grn, grn["id"])
        row.paper_grn_number = None
        db.commit()
    app.extensions["sqlalchemy_session"].remove()

if __name__ == "__main__":
    # Single-threaded: the in-memory SQLite database lives in one thread.
    app.run(host="127.0.0.1", port=int(sys.argv[1]), threaded=False)
