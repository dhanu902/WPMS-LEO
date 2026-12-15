# Washing Plant Management System (WPMS)

An enterprise industrial management system designed for commercial garment washing and finishing facilities. The system tracks raw garment intake, capacity-based production batching, multi-process chemical recipes, double-entry chemical inventory, partial dispatches, historical rate freezing, and double-billing prevention.

---

## Architecture Overview (Phase 1)

### Technology Stack
- **Backend:** Python 3.10+ / Flask 3.x
- **Database:** MySQL 8.0+ (InnoDB Engine, utf8mb4)
- **ORM:** SQLAlchemy 2.x Declarative Models (`Mapped[...]`, `mapped_column(...)`)
- **Database Migrations:** Alembic
- **Frontend:** React 18 + TypeScript + Vite
- **Testing:** Pytest with in-memory SQLite fixture for rapid isolated execution

---

## Directory Structure

```
WPMS-LEO/
├── backend/
│   ├── app/
│   │   ├── __init__.py                # Flask Application Factory & Session Management
│   │   ├── config.py                  # Dev, Test, Prod configuration classes
│   │   ├── models/                    # SQLAlchemy 2.x Normalized Declarative Models
│   │   │   ├── __init__.py            # Central registry exporting all models
│   │   │   ├── base.py                # Base declarative class and TimestampMixin
│   │   │   ├── user.py                # Roles, Users, UserRoles, AuditLogs
│   │   │   ├── customer.py            # Customers, GarmentStyles, CustomerProcessRates
│   │   │   ├── vendor.py              # Chemical Vendors
│   │   │   ├── chemical.py            # ChemicalItems, ChemicalLots, Locations, StockMovements
│   │   │   ├── process.py             # ProcessDefinitions, Machines
│   │   │   └── operational.py         # GarmentReceiving, Batches, Deliveries, Invoicing, WIP
│   │   ├── routes/                    # Flask API Blueprints
│   │   │   ├── __init__.py
│   │   │   ├── health_routes.py       # System health & metadata
│   │   │   ├── customer_routes.py     # Customer & style rate card endpoints
│   │   │   ├── vendor_routes.py       # Vendor CRUD endpoints
│   │   │   ├── chemical_routes.py     # Chemical item catalog endpoints
│   │   │   └── process_routes.py      # Process recipes & machine equipment endpoints
│   │   ├── services/                  # Transactional Business Logic Layer
│   │   │   ├── customer_service.py
│   │   │   ├── vendor_service.py
│   │   │   ├── chemical_service.py
│   │   │   └── process_service.py
│   │   └── utils/
│   │       ├── responses.py           # Standardized JSON response envelopes
│   │       └── validators.py          # Input validation & decimal conversion helpers
│   ├── migrations/                    # Alembic Migrations
│   │   ├── env.py
│   │   ├── script.py.mako
│   │   └── versions/
│   │       └── 0001_phase1_master_data.py # Initial migration for master tables
│   ├── tests/                         # Pytest Suite
│   │   ├── conftest.py                # Isolated in-memory SQLite test fixtures
│   │   ├── test_customers.py
│   │   ├── test_vendors.py
│   │   ├── test_chemicals.py
│   │   └── test_processes.py
│   ├── alembic.ini                    # Alembic configuration file
│   ├── requirements.txt               # Backend Python dependencies
│   ├── .env.example                   # Backend environment template
│   └── run.py                         # WSGI Application entry point
│
├── frontend/
│   ├── public/
│   ├── src/
│   │   ├── api/                       # Typed API client services
│   │   │   ├── client.ts              # Fetch wrapper with error normalization
│   │   │   ├── customerApi.ts
│   │   │   ├── vendorApi.ts
│   │   │   ├── chemicalApi.ts
│   │   │   └── processApi.ts
│   │   ├── components/                # Modular UI Components
│   │   │   ├── common/                # Navbar, Sidebar, PageHeader, Alert, Modal, DataTable
│   │   │   ├── customers/             # CustomerList & CustomerFormModal
│   │   │   ├── vendors/               # VendorList & VendorFormModal
│   │   │   ├── chemicals/             # ChemicalList & ChemicalFormModal
│   │   │   └── processes/             # ProcessList & ProcessFormModal
│   │   ├── styles/
│   │   │   └── index.css              # Modern CSS (Variables, responsive tables, flex/grid)
│   │   ├── types/
│   │   │   └── index.ts               # TypeScript domain interfaces
│   │   ├── App.tsx                    # Main Tab Navigation Controller
│   │   └── main.tsx                   # React DOM entry point
│   ├── index.html
│   ├── package.json                   # Frontend dependencies
│   ├── tsconfig.json                  # TypeScript compiler options
│   ├── vite.config.ts                 # Vite bundler & reverse proxy config
│   └── .env.example                   # Frontend environment template
│
├── .gitignore
└── README.md
```

---

## Local Setup & Startup Guide

### 1. Prerequisites
- **Python 3.10+** (Python 3.13 detected)
- **Node.js v18+** (Node v22 detected) & **npm**
- **MySQL 8.0+** running locally or in Docker

---

### 2. Backend Setup

#### Step 2.1: Create Virtual Environment and Install Dependencies
```bash
cd backend
python3 -m venv venv
source venv/bin/activate    # On Windows: venv\Scripts\activate
pip install -r requirements.txt
```

#### Step 2.2: Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Edit `.env` with your local MySQL credentials:
```ini
FLASK_ENV=development
DATABASE_URL=mysql+pymysql://root:your_mysql_password@127.0.0.1:3306/wpms_db?charset=utf8mb4
PORT=5000
```

#### Step 2.3: Database Provisioning & Alembic Migrations
Create the database in MySQL:
```sql
CREATE DATABASE IF NOT EXISTS wpms_db CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

Run Alembic to apply the Phase 1 schema:
```bash
alembic upgrade head
```

#### Step 2.4: Run the Backend Test Suite
```bash
pytest -v
```
*(Tests run automatically against an in-memory SQLite database, verifying all CRUD operations without requiring an active MySQL instance).*

#### Step 2.5: Start the Flask Development Server
```bash
python run.py
```
Backend API will be accessible at `http://127.0.0.1:5000/api/v1/health`.

---

### 3. Frontend Setup

#### Step 3.1: Install Node Dependencies
Open a second terminal:
```bash
cd frontend
npm install
```

#### Step 3.2: Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

#### Step 3.3: Start Vite Development Server
```bash
npm run dev
```
Open your browser and navigate to:
```
http://localhost:5173
```

---

## Security & Architectural Guarantees

1. **Zero Secret Hardcoding:** All database credentials, JWT secrets, and hosts are loaded dynamically through `.env` configurations.
2. **Double-Billing Immunity:** Operational tables enforce composite unique constraints and `invoiced_pieces <= dispatched_pieces` checks at the database engine level.
3. **Double-Entry Chemical Ledger:** Chemical issue slips write directly to an immutable `stock_movements` table, ensuring inventory valuation reconciles to the penny.
4. **Historical Process Pricing:** Process rate cards utilize effective date ranges so rate adjustments never retroactively alter existing batch or delivery records.

---

## Authentication, Permissions & Audit

### First-time setup (run once, manually)

```bash
cd backend
source venv/bin/activate
pip install -r requirements.txt          # adds Flask-Login, Flask-WTF, Flask-Limiter
export FLASK_APP=run.py FLASK_ENV=development
alembic upgrade head                     # migration 0002: adds login/logout audit event types
flask seed-roles                         # creates the 7 roles (safe to re-run)
flask create-admin                       # first administrator; password is prompted, never echoed
```

`SECRET_KEY` in `~/Documents/Private/WPMS-LEO/backend.env` must be at least
32 characters (generate with `python -c "import secrets; print(secrets.token_hex(32))"`).
The app refuses to start with a missing, placeholder or short key, and
refuses unknown `FLASK_ENV` values (valid: development, testing, production).

`flask create-admin` only creates the **first** administrator; it refuses if
any ADMIN user already exists.

### How it works

| Concern | Implementation |
|---|---|
| Login | `POST /api/v1/auth/login` (Flask-Login). Generic "Invalid username or password" for wrong password, unknown user and inactive account. |
| Session | Flask signed cookie `wpms_session`: HttpOnly, SameSite=Lax, Secure in production. Expires 8 hours after sign-in (absolute). No "remember me". |
| CSRF | Flask-WTF. React fetches a token from `GET /api/v1/auth/csrf` and sends it as `X-CSRFToken` on POST/PUT/PATCH/DELETE. |
| Rate limiting | Flask-Limiter: 5 failed logins per username and 20 per IP in 15 minutes → HTTP 429. |
| Authorization | Every API route declares a permission; a central gate returns 401 (not signed in) or 403 (not allowed). Routes without a declared policy are denied. |
| Audit | Every create/update/deactivate of customers, rate cards, styles, vendors, chemicals, processes, machines, users and roles, plus login success/failure and logout, is written to `audit_logs` in the same transaction as the change. Passwords, hashes, cookies and tokens are never recorded. |

### Role permissions

| Role | Customers | Vendors | Chemicals | Processes | Machines | Garment styles | GRNs |
|---|---|---|---|---|---|---|---|
| ADMIN | manage | manage | manage | manage | manage | manage | manage + confirm |
| PRODUCTION_MANAGER | read | read | read | manage | manage | read | read |
| FLOOR_OPERATOR | – | – | read | read | read | – | – |
| QUALITY_INSPECTOR | – | – | read | read | – | – | – |
| STOREKEEPER | – | manage | manage | – | – | manage | manage + confirm |
| MERCHANDISER | manage | – | – | read | – | read | – |
| FINANCE_OFFICER | read | read | read | – | – | – | – |

Users with several roles get the combined permissions. The table lives in
`backend/app/security/permissions.py`; the frontend only uses the
permission list from `/auth/me` to hide buttons — the backend re-checks
every request.

### Session limitations (signed cookies)

Flask's default session is stored **in the browser cookie**, signed with
`SECRET_KEY` — not on the server. Consequences:

- An individual session cannot be revoked server-side before it expires.
  "Log out" clears the cookie in that browser only.
- Mitigations in place: every request re-loads the user, so **deactivating
  a user locks them out immediately**; **changing a user's password
  invalidates all of their sessions**; sessions end 8 hours after sign-in.
- **Rotating `SECRET_KEY` signs everyone out at once** (emergency option).
- Login rate limits use in-memory storage, which is per process. If the
  backend later runs with several worker processes, set
  `RATELIMIT_STORAGE_URI` to Redis or Memcached.

If per-session revocation becomes a requirement, switch to server-side
sessions (e.g. a database or Redis session store).

### Running migrations with a privileged account

The application account (`wpms_leo_app`) only has SELECT/INSERT/UPDATE/DELETE,
so schema migrations use a separate, migration-only connection supplied in
`ALEMBIC_DATABASE_URL`. Only Alembic reads it (the Flask app never does), and
for `FLASK_ENV=development` it is refused unless the database is exactly
`wpms_leo_dev`; after connecting, `SELECT DATABASE()` is checked again.
The URL and password are never logged. When the variable is not set,
Alembic uses the application configuration as before.

See the step-by-step commands in the project notes; the password is typed
at a hidden prompt and never appears in shell history or command arguments.

---

## User Management (administrators)

**User Management** appears in the sidebar for ADMIN users only; every
endpoint under `/api/v1/admin/users` also requires ADMIN on the server.

| Action | Endpoint | Notes |
|---|---|---|
| List / search / filter | `GET /api/v1/admin/users?q=&role=&status=` | |
| Details | `GET /api/v1/admin/users/<id>` | |
| Create employee | `POST /api/v1/admin/users` | username, full_name, email, password, roles[], is_active. The initial password is temporary. |
| Edit profile | `PATCH /api/v1/admin/users/<id>` | username, full_name, email only; other fields are rejected |
| Set roles | `PUT /api/v1/admin/users/<id>/roles` | replaces the role set; takes effect on the next request |
| Activate / deactivate | `PATCH /api/v1/admin/users/<id>/status` | soft deactivation; no permanent deletion |
| Reset password | `POST /api/v1/admin/users/<id>/reset-password` | temporary password; signs the user out everywhere |

**Safety rules:** the last active administrator can never be deactivated or
lose the ADMIN role; administrators cannot deactivate themselves or remove
their own ADMIN role. These checks lock the ADMIN role row
(`SELECT … FOR UPDATE`), so two administrators acting at the same moment
cannot both succeed and leave the system without an administrator.

**Temporary passwords:** new accounts and reset passwords are temporary. At
sign-in the employee sees *Set your own password*; until they change it,
every business API returns 403 `PASSWORD_CHANGE_REQUIRED`. Users change
their own password with `POST /api/v1/auth/change-password` (current
password required, rate limited).

All of these actions are audit-logged (actor, target, change) without
passwords, hashes, cookies or tokens.

### Applying migration 0003

Migration `0003_user_admin_password_flags` adds `users.must_change_password`
(existing accounts get `false`) and two audit event types. Apply it with the
migration-only account, as described in *Running migrations with a
privileged account*, then `alembic current` should show
`0003_user_admin_password_flags`.

### Optional test suites

```bash
# Real MySQL concurrency tests (use a throwaway database whose name ends in _test):
WPMS_TEST_MYSQL_URL='mysql+pymysql://user:pw@127.0.0.1:3306/wpms_scratch_test' pytest tests/test_user_admin_concurrency.py

# Browser tests (needs: pip install playwright && python -m playwright install chromium):
WPMS_E2E=1 pytest tests/e2e -q
```
Both are skipped by default.

---

## Changing your own password

Every signed-in user (all seven roles, including administrators) can open
the account menu in the top bar — their name and role — and choose
**Change password**. The menu contains only *Change password* and
*Log out*; administrator functions stay in the sidebar.

The form asks for the current password, the new password and a
confirmation. The browser checks the password rules for quick feedback; the
server re-checks everything (`POST /api/v1/auth/change-password`, the same
endpoint used for the first-login change). The account is always taken
from the session — the request cannot name another user.

### Exact session behaviour

| Event | This browser | Other browsers/devices of the same user |
|---|---|---|
| Change own password | Stays signed in. The session is re-issued: a new signed cookie bound to the new password and a new CSRF token. Replaying the previous cookie is rejected. | Signed out on their next request ("Your session has ended"). |
| Administrator resets the password | Signed out on next request. | Signed out on next request. At next sign-in the temporary password must be replaced. |
| Account deactivated | Signed out on next request. | Signed out on next request. Sign-in is refused. |
| Role change | Stays signed in; new permissions apply on the next request. | Same. |
| Logout | Authentication removed from the cookie. | Unaffected (see limitations). |

The absolute 8-hour session lifetime always counts from the original
sign-in, including after a password change. Wrong current passwords are
rate limited (5 per 15 minutes per user).

When a session ends for any reason, the app returns to the sign-in page with
a short explanation and discards all loaded data; it never shows the
password-change page for a revoked session.

**Limitation (signed-cookie sessions):** logging out in one browser does not
sign out other browsers. To sign out everywhere, change your password.


---

## Garment Styles & Goods Received Notes (Step 9.2)

### Garment style master

* A style belongs to one customer. The **customer's style number is stored
  exactly as typed** (only outer spaces are trimmed); the system never
  generates or rewrites it.
* Duplicate check: case and extra spaces are ignored; punctuation and leading
  zeros count. `abc-001`, `ABC-001` and ` Abc-001 ` are the same style;
  `ABC001`, `ABC-01` and `ABC-001` are three different styles. The normalised
  form is stored in `garment_styles.style_code_key` with
  `UNIQUE(customer_id, style_code_key)`, so the rule also holds under
  concurrent requests. The same number may exist for different customers.
* Re-entering an existing number **reuses** the existing style
  (`POST /garment-styles` returns 200 with `meta.reused = true`). If that style
  is inactive the request is refused (409 `STYLE_INACTIVE`): reactivate it.
* Styles are never deleted, only deactivated/reactivated. The customer of a
  style cannot be changed. The style number can be corrected only until the
  style appears on a GRN; other details stay editable.
* API: `GET/POST /api/v1/garment-styles`, `GET/PUT /api/v1/garment-styles/<id>`,
  `PATCH /api/v1/garment-styles/<id>/status`. The older
  `POST /api/v1/customers/<id>/styles` now uses the same rules.
* `GET /api/v1/lookups/customers` returns only id, code, name and status so
  storekeepers can pick a customer without seeing credit or tax details.

### Goods Received Notes

* Lifecycle: **DRAFT → CONFIRMED** (locked) or **DRAFT → CANCELLED**.
  Confirmed GRNs can never be edited, cancelled or deleted; there is no
  delete endpoint at all. Cancelled drafts are kept for the record.
* Numbers are assigned by the system when the draft is first saved:
  `GRN-<year>-<6 digits>` (e.g. `GRN-2026-000001`), restarting each year,
  from a row-locked counter (`document_sequences`). Numbers are unique; a
  failed save may leave a gap, and cancelled numbers are never reused.
* One customer per GRN; one line per style per GRN
  (`UNIQUE(grn_id, style_id)`); quantity is a whole number from 1 to
  1,000,000 (also a database CHECK). Composite foreign keys
  `(grn_id, customer_id)` and `(style_id, customer_id)` make it impossible,
  even in the database, for a line to reference another customer's style.
* Concurrency: every change locks the GRN row and checks the `version`
  the client loaded. A stale edit or a second "Confirm" (double click, two
  users) gets 409 (`STALE_VERSION` / `GRN_ALREADY_CONFIRMED`) and nothing is
  changed twice. Confirm also requires at least one line, an active customer
  and active styles.
* Audit: inserts/updates of styles, GRNs and GRN lines are recorded in the
  same transaction; confirm and cancel appear as `STATUS_TRANSITION`
  (old/new status, who, when, cancel reason).
* API: `GET/POST /api/v1/grns`, `GET/PUT /api/v1/grns/<id>`,
  `POST /api/v1/grns/<id>/confirm`, `POST /api/v1/grns/<id>/cancel`.
  List filters: `customer_id`, `status`, `date_from`, `date_to`, `q`,
  `page`, `page_size`.

### GRN — future integration (not implemented yet)

`grn_items.id` is the permanent identifier of "this style received on this
GRN". Production allocation (one batch from several GRN items), receiving
discrepancies, and dispatch (each GRN item dispatched once) will be separate
tables referencing it, so no speculative columns were added now. The older
unmigrated draft models in `app/models/operational.py` (production batches,
delivery notes, invoices) now point at `grn_items` and will be redesigned in
their own phases.

### Applying migration 0004

Migration `0004_garment_styles_grn` is additive: it extends `garment_styles`
(existing rows kept; `style_code_key` is filled in from the current numbers,
`is_active = true`) and creates `document_sequences`, `grns` and `grn_items`.

**How it protects your data.** MySQL/MariaDB commit every `ALTER`/`CREATE`
on its own, so a migration cannot be rolled back as a whole. 0004 therefore:

* runs all checks **before the first change** and stops with a list of
  problems (nothing changed) if two existing styles of one customer would
  collide — by the normalisation rule *or* by the database collation (for
  example `café 9` and `CAFE  9` under an accent-insensitive collation) —
  or if GRN tables left by an earlier attempt contain data;
* is **resumable**: if a run stops half way (lost connection, server error),
  `alembic current` still shows 0003; fix the cause and run the same
  upgrade again — finished steps are skipped;
* keeps the existing column collations, and gives `style_code_key` the same
  collation as `style_code`.

**Procedure**

1. Stop the Flask backend (styles added while the migration runs would be
   missed, and old code cannot insert styles after it).
2. Optional read-only preview with any account that can read the table —
   should return no rows in the first query:
   ```sql
   SELECT customer_id, UPPER(TRIM(REGEXP_REPLACE(style_code, '[[:space:]]+', ' '))) AS normalised,
          COUNT(*) AS n, GROUP_CONCAT(id ORDER BY id) AS style_ids
   FROM garment_styles GROUP BY customer_id, normalised HAVING COUNT(*) > 1;
   SELECT table_name FROM information_schema.TABLES
   WHERE table_schema = DATABASE() AND table_name IN ('grns', 'grn_items', 'document_sequences');
   ```
3. Back up the database (password typed at the hidden prompt; keep the file
   outside the project folder):
   ```bash
   mkdir -p ~/Documents/Private/WPMS-LEO/backups
   mysqldump -h 127.0.0.1 -u <migration_user> -p --single-transaction --no-tablespaces \
     --skip-add-locks wpms_leo_dev > ~/Documents/Private/WPMS-LEO/backups/wpms_leo_dev_before_0004.sql
   tail -1 ~/Documents/Private/WPMS-LEO/backups/wpms_leo_dev_before_0004.sql   # "-- Dump completed ..."
   ```
4. Apply 0004 with the migration-only account as for 0003 (*Running
   migrations with a privileged account*), then check `alembic current`
   shows `0004_garment_styles_grn`.
5. Start the backend with the 9.2 code.

**If it stops with an error:** read the message. "nothing was changed"
means fix the listed styles and run it again. Any other error: fix the
cause and run the same upgrade again (it resumes). To return to the
pre-0004 state instead, with the backend stopped: if `alembic current`
shows 0004 run `alembic downgrade 0003_user_admin_password_flags` (it
refuses while GRNs exist); otherwise restore the backup — drop the new
tables first (`DROP TABLE IF EXISTS grn_items, grns, document_sequences;`)
and then load the dump into `wpms_leo_dev` with
`mysql -h 127.0.0.1 -u <migration_user> -p wpms_leo_dev < <backup file>`.
(`--skip-add-locks` matters: the migration account has no LOCK TABLES
privilege, and a dump containing `LOCK TABLES` would stop part-way through
the restore.)

Optional MySQL concurrency tests for this step:
`WPMS_TEST_MYSQL_URL=... pytest tests/test_grn_concurrency.py` (double
confirm, confirm vs cancel, concurrent numbering including the first GRN of
a year, composite keys, concurrent style registration).

---

## Customer editing and activation

* **Editing** (`PUT /api/v1/customers/<id>`) is a partial update: only the
  fields sent are changed, so an edit can never reset other fields to
  defaults. The edit form loads the customer's saved values each time it
  opens and sends only the fields the user changed.
* The **customer code** cannot be changed. Sending the current code is
  accepted (older clients); a different code is refused.
* **Status** is changed only with `PATCH /api/v1/customers/<id>/status`
  `{"is_active": true|false}` (strict boolean; permission `customers:write`;
  recorded in the audit log as `STATUS_TRANSITION`). An ordinary edit that
  tries to change it gets 400 `USE_STATUS_ENDPOINT`. `DELETE
  /api/v1/customers/<id>` still works and only deactivates.
* **Validation:** company name and billing address required; text lengths
  match the database (code 20, name 150, contact 100, email 120, phone 30,
  tax number 50, address 1000); payment terms 0–3650 whole days; credit
  limit 0 or more with at most 2 decimals. Optional fields can be cleared
  (`null` or empty). Unknown customers return 404; a duplicate code 409.
* **Inactive customers** keep all history: their styles, GRNs (including
  confirmed ones) and rate cards stay visible. New garment styles and GRNs
  are refused for them (409 `CUSTOMER_INACTIVE`) and their draft GRNs cannot
  be confirmed until they are reactivated. The style form shows inactive
  customers greyed out and explains when no active customer exists.

### Checking for records changed by the old edit form

Before this fix, saving the customer edit form could blank the contact
person, email, phone and tax number, reset payment terms to 30 and the credit
limit to 0.00, and reactivate the customer. The audit log keeps the values
from before each change. This read-only query lists changes that look like
that pattern (review them; nothing is restored automatically):

```sql
SELECT id, timestamp, user_id, entity_id AS customer_id, action, old_state, new_state
FROM audit_logs
WHERE entity_name = 'customers'
  AND action IN ('UPDATE', 'STATUS_TRANSITION')
  AND (
        JSON_TYPE(JSON_EXTRACT(new_state, '$.contact_person')) = 'NULL'
     OR JSON_TYPE(JSON_EXTRACT(new_state, '$.email'))          = 'NULL'
     OR JSON_TYPE(JSON_EXTRACT(new_state, '$.phone'))          = 'NULL'
     OR JSON_TYPE(JSON_EXTRACT(new_state, '$.tax_number'))     = 'NULL'
     OR JSON_EXTRACT(new_state, '$.payment_terms_days') = 30
     OR JSON_UNQUOTE(JSON_EXTRACT(new_state, '$.credit_limit')) = '0.00'
     OR (JSON_EXTRACT(new_state, '$.is_active') = true AND JSON_LENGTH(new_state) > 1)
  )
ORDER BY id;
```

`old_state` holds the earlier values. Edits made before audit logging was
introduced (the authentication phase) are not recorded anywhere.


---

## Paper GRN numbers (Step 9.2.1)

The plant's physical GRN books have preprinted, continuously numbered pages.
Every GRN in WPMS-LEO now records that number as `paper_grn_number`; it is the
**primary user-facing reference** (list, detail heading, confirmation). The
system number (`GRN-2026-000001`) is still generated as before and shown as the
secondary reference. Internal relationships keep using database ids
(`grns.id`, `grn_items.id`); future production, QC, dispatch and invoicing
screens should show the paper number to users.

* **Required** when a GRN is created and before a draft can be confirmed.
* **Format:** surrounding spaces are trimmed, inner spaces collapsed, letters
  stored in upper case; leading zeros and punctuation are kept exactly
  (`000123`, `0123` and `123` are different numbers). Allowed: letters,
  digits, spaces and `. / # _ -`; at most 50 characters.
* **Globally unique** — across customers, years and statuses
  (`UNIQUE uq_grns_paper_grn_number`; `bk-1` and `BK-1` are the same number).
  A duplicate, including two people saving the same number at the same
  moment, gets 409 `DUPLICATE_PAPER_GRN` naming the GRN that already has it.
* **Correctable only while DRAFT.** Confirmed and cancelled GRNs keep their
  number; a cancelled GRN's number can never be reused.
* **Search:** the GRN list search matches paper and system numbers.
* **Audit:** the paper number appears in the INSERT / UPDATE audit records.
* **Legacy GRNs** recorded before this step have no paper number (shown as
  "No paper GRN no."). Confirmed ones stay readable and locked; drafts must
  be given a paper number before they can be confirmed.

### Applying migration 0005

`0005_paper_grn_reference` adds the nullable column and its unique
constraint to `grns`. Existing GRNs and items are untouched; no numbers are
invented or copied. It follows the 0004 conventions: checks before any
change, resumable if interrupted (`alembic current` stays at 0004 until it
completes; run the same upgrade again), and a downgrade that refuses while
any paper number is recorded.

1. Stop the Flask backend.
2. Back up (same command as for 0004, new file name):
   ```bash
   mysqldump -h 127.0.0.1 -u <migration_user> -p --single-transaction --no-tablespaces \
     --skip-add-locks wpms_leo_dev > ~/Documents/Private/WPMS-LEO/backups/wpms_leo_dev_before_0005.sql
   ```
3. Apply with the migration account as before; `alembic current` should show
   `0005_paper_grn_reference`.
4. Start the backend with the 9.2.1 code, then enter the paper number on any
   existing drafts before confirming them.

Recovery: rerun the upgrade after fixing the reported cause, or with the
backend stopped run `alembic downgrade 0004_garment_styles_grn` (refused once
paper numbers have been entered), or restore the backup as described for 0004.

---

## Production Lots (Step 9.3.1)

A **Production Lot** is a defined quantity of garments from **one confirmed
GRN item** that will later share a processing plan. Several lots may reserve
parts of the same GRN item; the rest stays unallocated (e.g. paper GRN
000125, style TEST-A100, 550 pcs → lot 1: 300, lot 2: 200, unallocated: 50).
Production batches, process plans, machines, QC, dispatch and invoicing are
**not** part of this step.

* **Lifecycle:** `DRAFT` → `CANCELLED` only. A draft reserves its planned
  quantity; a cancelled lot keeps its record and number but reserves nothing.
  Cancelled lots cannot be edited or reopened; there is no delete.
* **Quantities:** allocated = sum of draft lots of the item; available =
  received − allocated. Allocation can never exceed the received quantity.
  Item summaries show `UNALLOCATED` / `PARTIALLY_ALLOCATED` /
  `FULLY_ALLOCATED` (not lot statuses; nothing here means "production-ready").
* **Eligibility:** only items of CONFIRMED GRNs. A confirmed item stays
  eligible if its customer or style is later deactivated (a warning is shown;
  nothing is reactivated).
* **Numbers:** `LOT-YYYY-NNNNNN` from `document_sequences` (sequence `LOT`,
  yearly, max 999,999), shared logic in `app/services/document_sequence_service.py`
  (GRN numbering uses the same code, unchanged behaviour). Never reused.
* **Immutable:** source GRN item, lot number, status (use cancel), history fields.
* **Concurrency:** every reservation change takes, in order, the GRN item row
  lock (`FOR UPDATE`), reads the GRN status, locks the lot (update/cancel),
  reads the item's draft lots with `FOR UPDATE`, and takes the sequence row
  last — in its own READ COMMITTED transaction (current rows, no InnoDB gap
  locks). Deadlocks / lock timeouts roll back completely and return 409
  `CONCURRENT_UPDATE`. Row versions reject stale edits (`STALE_VERSION`).
* **Permissions:** `production_lots:read` — Admin, Production Manager, Floor
  Operator, Quality Inspector, Storekeeper, Merchandiser; `production_lots:write`
  — Admin, Production Manager. Finance Officer: none. The minimal customer
  lookup (id, code, name, status) is also open to `production_lots:read`.
* **Audit:** INSERT on create, UPDATE on draft changes, STATUS_TRANSITION on
  cancel — automatic, in the same transaction.
* **Timestamps:** returned as stored (naive): `created_at`/`updated_at` use
  the database server clock, `cancelled_at` UTC — the same convention as GRNs.

### API

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/production-lots` | `q, status, customer_id, grn_item_id, sort (newest/oldest/lot_number/qty_desc/qty_asc), page, page_size (≤200)` |
| GET | `/api/v1/production-lots/summary` | global totals over all confirmed GRN items (filters never apply) |
| GET | `/api/v1/production-lots/available-items` | `allocation (open/unallocated/partial/full/all), q, customer_id, grn_item_id, page, page_size` |
| GET | `/api/v1/production-lots/<id>` | detail incl. allocation context and `max_planned_qty` |
| POST | `/api/v1/production-lots` | `{grn_item_id, planned_qty, lot_name?, customer_instructions? (≤5000), remarks? (≤500)}` |
| PUT | `/api/v1/production-lots/<id>` | **partial**: `{version, …changed fields}`; omitted fields unchanged, `null`/`""` clears an optional field |
| POST | `/api/v1/production-lots/<id>/cancel` | `{version, reason}` (reason required) |

Errors: 404 NOT_FOUND (item/lot), 409 GRN_NOT_CONFIRMED,
INSUFFICIENT_AVAILABLE_QTY (with `available_qty`), LOT_NOT_DRAFT,
STALE_VERSION, SEQUENCE_EXHAUSTED, CONCURRENT_UPDATE; 400 VALIDATION_ERROR,
IMMUTABLE_FIELD.

### Applying migration 0006

`0006_production_lot_foundation` creates only `production_lots` (no change
to existing tables or records). It checks first (required tables, key types,
and refuses an existing `production_lots` table whose schema does not
match), is resumable after an interruption, and its downgrade refuses while
any lot exists.

1. Stop the Flask backend.
2. Back up:
   ```bash
   mysqldump -h 127.0.0.1 -u <migration_user> -p --single-transaction --no-tablespaces \
     --skip-add-locks wpms_leo_dev > ~/Documents/Private/WPMS-LEO/backups/wpms_leo_dev_before_0006.sql
   ```
3. Apply with the migration account as before; `alembic current` must show
   `0006_production_lot_foundation`.
4. Start the backend with the 9.3.1 code.

Optional MySQL concurrency tests: `WPMS_TEST_MYSQL_URL=... pytest
tests/test_production_lot_concurrency.py` (dedicated `*_test` database only).

Schema verification: an existing `production_lots` table (from an
interrupted run) is accepted only if every verified property matches —
exact integer types and signedness, nullability, defaults, ENUM values,
primary key and auto-increment, the unique constraint, named index
columns, foreign keys (referenced columns, RESTRICT / NO ACTION only) and
the three CHECK expressions with enforcement — see the migration's
docstring for the full list and the documented limitations. Anything else
stops the upgrade before any change; such a table is never altered. The
server must enforce CHECK constraints (MySQL 8.0.16+ / MariaDB 10.2.22+).
Optional real-server tests of this verification (dedicated `*_test`
database; every table in it is dropped):
`WPMS_TEST_MIGRATION_MYSQL_URL=mysql+pymysql://user:pw@127.0.0.1:3306/wpms_migration_test pytest tests/test_migration_0006_mysql.py`.

### Transactions, outcomes and known limits (Step 9.3.1A)

> **Step 9.3.2 must revise reservations.** Reserved quantity is computed from
> `DRAFT` lots only (`RESERVING_STATUSES` in
> `app/services/production_lot_service.py`), which is correct while lots can
> only be DRAFT or CANCELLED. Any new active, approved or released status must
> be added to `RESERVING_STATUSES`; otherwise approving or releasing a lot
> would silently release its reserved quantity and allow over-allocation.

* **Prepared responses.** Create / edit / cancel lock, change and flush (the
  audit row is inserted in the same transaction), build the complete
  response as plain values, then COMMIT and return it. Nothing is read from
  the database after COMMIT. If preparing the response fails, the change and
  its audit row roll back together.
* **Outcomes.** Any failure before COMMIT, or a COMMIT the server rejects,
  is a confirmed rollback ("Nothing was saved"; deadlock / lock timeout →
  409 `CONCURRENT_UPDATE`). If the connection fails *during* COMMIT the
  outcome is unknown: 503 `COMMIT_OUTCOME_UNKNOWN`, never retried
  automatically. The screen tells the employee to check the Production Lots
  list (or reopen the lot) before trying again.
* **Not idempotent yet.** This narrows the post-commit failure window but is
  not request idempotency: a client that resubmits a creation after an
  unknown outcome can create a second lot. There is no idempotency key yet.
* **Transaction ownership.** Each write owns its transaction. If the
  session already holds unsaved work (pending or flushed-but-uncommitted
  changes) the service refuses with `TransactionOwnershipError` (a
  programming error, HTTP 500) and neither commits nor discards that work.
  These standalone services are not designed to be composed inside a larger
  caller-owned transaction.
* **Stale edits.** No silent overwrite: the employee reviews the latest saved
  values against their own changes, then either loads the latest values or
  applies only the fields they edited on top of the latest version and
  saves again (the backend re-checks the version and the quantity). A lot
  cancelled meanwhile cannot be edited or restored.
* **Input bounds.** Quantities, identifiers and versions accept only plain
  whole numbers within their column ranges (booleans, NaN/Infinity,
  fractions, non-ASCII digits and over-long strings → 400; ids beyond
  BIGINT → 404).
* **Audit content.** Sensitive keys (password, secret, token, csrf, cookie)
  are removed at every nesting level, but filtering is by key name only: a
  secret someone types into remarks or customer instructions is stored as
  typed.

Real-server tests (disposable `*_test` database only; a `_test` suffix is a
minimum safeguard, not proof that a database is disposable). Both dialect
spellings are supported for a MariaDB server:
`WPMS_TEST_MYSQL_URL=mysql+pymysql://…/wpms_scratch_test` or
`WPMS_TEST_MYSQL_URL=mariadb+pymysql://…/wpms_scratch_test`, then
`pytest tests/test_production_lot_concurrency.py tests/test_grn_concurrency.py`.

### Offline operation

The frontend no longer loads Google Fonts or any other external asset; it
uses system font stacks and locally bundled SVG icons, so it works without
internet access.
