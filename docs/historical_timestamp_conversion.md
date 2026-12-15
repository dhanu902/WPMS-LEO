# Historical timestamp conversion: provenance, inventory and migration 0007 design

Step 9.3.1D.3. **Design only. Migration 0007 is not implemented, and no conversion is authorised.**

This document covers:
- how the existing timestamps were written;
- how the read-only inventory (`backend/tools/timestamp_inventory.py`, version 2.0) classifies them;
- what the approval fingerprints cover;
- how migration 0007 must behave when it is eventually written.

---

## 1. Historical provenance (source evidence)

### Sources reviewed
- The current source tree, identical to the baseline verified on the development Mac.
- Migrations 0001–0006.
- The eleven `_backup_before_*` folders. They hold earlier versions of models, migrations, services, `audit.py` and `config.py`, starting before authentication was added.

The project has no Git history, so commits in between are **not available**. The backups cover each changed file at each step, not every intermediate edit.

### Findings

| Column group | How it has been written | Evidence |
|---|---|---|
| `created_at`, `updated_at` on every mixin table | MySQL `NOW()`: `server_default=func.now()` on insert, and `onupdate=func.now()`, which SQLAlchemy renders as `col = now()` in UPDATE statements | `models/base.py` in every version; DDL in 0001, 0004, 0006 |
| `audit_logs.timestamp` | MySQL `NOW()` from the server default; audit rows never supply the column | `audit.py` row dictionaries (all backups) have no `timestamp` key; written in `after_flush`, in the same transaction as the change |
| `stock_movements.created_at`, `dispensed_at`, `allocated_at`, `snapshot_timestamp` | Server default `NOW()`; no application writer exists yet | models (all versions) |
| `grns.confirmed_at` / `cancelled_at`, `production_lots.cancelled_at` | Python UTC (`datetime.now(timezone.utc)`, made naive) | `_utcnow()` in every version of the GRN and lot services |
| Business dates (`received_date`, `effective_from/to`, ...) | Python `date` values; no time zone | services |

- **No historical code path writes UTC into a candidate column.** The only `datetime.now(...)` calls in all versions are the three Python-UTC columns above.
- **No migration or setup command inserts timestamps.** Migrations 0001–0006 contain DDL and `SELECT` safety checks. The only data change is 0004's `UPDATE garment_styles SET style_code_key = ...` backfill, which doesn't touch timestamps: raw SQL bypasses the ORM `onupdate`, and the DDL has no `ON UPDATE` clause. `ALTER TABLE` never shifts stored DATETIME values. `flask seed-roles` and `flask create-admin` create `Role` and `User` objects without timestamps, so the server defaults apply.
- **No setup scripts exist.** There are no SQL, shell or Docker files. The README says MySQL may run "locally or in Docker".
- **Writers outside the app:** the owner confirms there were no manual changes outside the normal workflows.
- **Inventory coverage:** a unit test checks that the inventory's allowlists contain every `DateTime` column in the models, so no column was missed. The live database had no unclassified timestamp columns and no schema problems.

### What the evidence supports
Every candidate value was written by MySQL `NOW()`, so its basis is whatever the MySQL session time zone was when it was written. All columns are `DATETIME`, which MySQL stores literally: a dump and restore, an upgrade, or a move between servers does not shift the values.

### Remaining uncertainty
The evidence cannot show **which zone** the server used before the first paired event (2026-12-03 16:02:48 local).
- The owner confirms the Mac and MySQL time zones never changed.
- Whether the same MySQL instance was used throughout is **UNKNOWN**. This matters only if an earlier instance ran under a different zone. For example, a Docker MySQL defaults to UTC, and the README mentions Docker. The server is now MySQL 8.4.10 while the README asks for 8.0+, so an upgrade or reinstall happened at some point; neither changes stored DATETIME values.
- **Independent evidence that could settle this** (optional, owner's choice): MySQL binary logs record each write with a UTC epoch time. If logs from before 2026-12-03 still exist, they would show the offset directly.

Without such evidence, values outside the paired window rest on a **documented assumption**. The tool never reports them as verified.

---

## 2. Classifications (inventory 2.0)

| Class | Meaning | Basis reported | Can convert? |
|---|---|---|---|
| `paired_local` | the row's own local/UTC pair shows the verified offset | `independently_verified` | yes |
| `covered` | inside the window spanned by verified pairs | `independently_verified` | yes |
| `assumed_local` | outside the window, inside the reviewer-stated interval | `documented_assumption_only` | only with explicit owner approval |
| `already_utc` | the row's own pair shows ~0 | `already_utc` | never |
| `unresolved:*` | future value, no verified offset, outside the window or interval, after UTC evidence, or conflicting with its own audit INSERT | `unresolved` | blocks everything |

**Assumption interval.** It is stated with all three of `--assumption-start`, `--assumption-end` and `--assumption-offset`.
- **Never widened:** a value outside either boundary stays unresolved, and the verdict stays BLOCKED.
- **Rejected (BLOCKED)** if:
  - start is not before end;
  - end is later than the server's current time;
  - the offset differs from the verified offset;
  - there is no single verified offset;
  - the interval contains an already-UTC paired event.
- **Labelled `STATED_NOT_APPROVED`** in the report. Stating it is not approval.

**Audit cross-check.** For audited tables, an entity's `created_at` and its audit INSERT `timestamp` come from the same `NOW()` in the same transaction. A difference of more than 120 s marks the value `unresolved:conflicts_with_audit_insert`. Agreement shows a consistent writer; it does not prove the offset.

**Verdicts.**
- With no assumption stated, the default stays **BLOCKED** whenever values fall outside the evidence.
- `READY_FOR_REVIEW`: everything is verified.
- `READY_FOR_OWNER_APPROVAL`: some values are assumption-based.
- `NO_LOCAL_EVIDENCE`: never treated as proof that the data is UTC, and an assumption cannot override it.

---

## 3. Deterministic fingerprints

Both are SHA-256 over canonical JSON: sorted keys, compact separators, ASCII, and datetimes as `YYYY-MM-DD HH:MM:SS[.ffffff]`. Lists are sorted by (table, column, primary key). Each is computed from **every** candidate and pair, regardless of `--max-rows`.

### `dataset_sha256`: stored facts
- The format tag `wpms-timestamp-dataset-v1`.
- For every DATETIME/TIMESTAMP column: table, column, data type, column type, precision, nullability, default, extra (including `ON UPDATE`), provenance, and the table's engine.
- Every candidate: `[table, column, id, stored value]`.
- Every paired event: `[source, table, id, local value, utc value]`. This includes the Python-UTC values the evidence depends on.
- Conversion tracking rows. An empty tracking table counts the same as no table (see §5.4).

### `approval_policy_sha256`: what would be done
- `wpms-timestamp-policy-v1` and `dataset_sha256`.
- The conversion policy: the convertible columns and classes, the verified offset, both tolerances, the preserved columns, and the assumption interval (start, end, offset) or null.
- Every decision: `[table, column, id, classification, proposed value]`.
- The problems list and the verdict.

### Excluded
Report time, the server's current time and version, the database name (the approval file pins it separately), display limits, and all non-timestamp business data.

### Changes that invalidate an approval
Changing or deleting a candidate value, inserting a candidate row, changing a relevant column definition, changing pair evidence (including a Python-UTC value), or changing tracking rows all change `dataset_sha256`, and therefore both fingerprints. Changing the assumption, offset, tolerance or classification changes `approval_policy_sha256`. All of this is covered by tests.

One time-dependent element: a value later than the server's clock is `unresolved:future_value`. It blocks anyway, and the decision can change once the clock passes it.

---

## 4. Recommended assumption boundaries

- **Start:** the earliest stored candidate value in the final inventory (`classification_summary.stored_value_ranges`). It must not be earlier than the start of development, which the owner confirms.
- **End:** the latest stored candidate value at the moment the application is stopped for the maintenance window. The current application still writes local time, so values after the 9.3.1D.1 run are local by the same source evidence. The end is set at the final pre-migration inventory, never in advance; the tool refuses an end later than the server's clock.
- **Offset:** +05:30, the only offset measured (14 of 14 pairs).

**Justification:**
- The source evidence in §1 shows a single writer mechanism for every candidate column.
- The owner confirms the time zone never changed and that there were no outside writers.
- 14 consistent pairs, no conflicting offsets, and the audit cross-check (reported per run).

**Not justified by the evidence:** values from any period when a different MySQL instance with another zone might have been used. The "same instance: UNKNOWN" answer is recorded in the approval.

---

## 5. Migration 0007 design (not implemented)

### 5.1 Approval file
The owner writes this file; a tool may prepare a template but never fills in the approval. It lives outside the repository and its path is passed in `WPMS_TIMESTAMP_APPROVAL_FILE`. Fields:
- `database`
- `dataset_sha256` and `approval_policy_sha256`, copied from the final inventory
- `verified_offset`
- `historical_assumption` {start, end, offset} or null
- counts per class
- `assumption_based_values_approved: true` (required when any `assumed_local` exist)
- `owner`, `approved_at_utc`
- the owner's answers to the provenance questions, including "same instance: UNKNOWN"
- `inventory_tool_version`

### 5.2 Preconditions (all must pass, otherwise nothing is done)
1. A MySQL/MariaDB dialect, the existing Alembic target-database checks, and the approval file's database equal to `DATABASE()`.
2. `GET_LOCK('wpms_timestamp_conversion', 0)`, so a second migration run cannot start.
3. Maintenance check: `information_schema.PROCESSLIST` shows no other client session on this database. The migration fails if any exist. This needs the `PROCESS` privilege to see sessions of other MySQL users; the runbook also requires stopping every writer by hand.
4. Tracking state (§5.4) decides between converting, stamping only, or refusing.

### 5.3 Conversion (one locked InnoDB transaction)
1. `CREATE TABLE IF NOT EXISTS wpms_timestamp_conversion (...)`. This is DDL, so it commits on its own, and it runs **before** the data transaction. Columns:
   - `conversion_key` (primary key)
   - `status`
   - both fingerprints
   - offset and assumption JSON
   - counts
   - pre- and post-conversion checksums of the converted set
   - owner, `started_utc`, `completed_utc`
2. `SET autocommit = 0`, then `LOCK TABLES` WRITE on every candidate table, `grns`, `production_lots` and the tracking table. This is MySQL's documented way to lock InnoDB tables inside a transaction; no other session can read or write them until the commit.
3. Re-run the inventory classification **under the lock**, with the same code as the tool. Recompute both fingerprints and require them to equal the approval file. Require verdict `READY_FOR_REVIEW`, or `READY_FOR_OWNER_APPROVAL` with `assumption_based_values_approved: true`.
4. Compute `pre_checksum`: the SHA-256 of the converted set `(table, column, id, value)`.
5. Run one guarded statement per value: `UPDATE t SET col = col - INTERVAL <offset> SECOND WHERE id = :id AND col = :before`. Each must affect exactly 1 row, otherwise roll back. Raw SQL never fires the ORM `onupdate`, and the inventory has already proved there is no DDL `ON UPDATE`.
6. Re-read the converted set. Require `post_checksum` to equal the checksum of the preview's proposed values.
7. `INSERT` the tracking row with status `COMPLETED`, both fingerprints, both checksums and the counts. The primary key `conversion_key = 'utc-normalisation-v1'` makes a second conversion impossible.
8. `COMMIT`, then `UNLOCK TABLES`. Alembic then records revision 0007.

Not touched: Python-UTC columns, DATE columns, document numbers and sequence periods, audit JSON, row versions, and all other columns.

If the database has no candidates (a fresh installation), the migration writes a `NOT_REQUIRED` tracking row and converts nothing.

### 5.4 Failure and recovery (MySQL DDL is not transactional)

| Where it stops | State left behind | What a re-run does |
|---|---|---|
| Before step 1 | nothing | runs normally |
| After step 1, before the commit (error, lock timeout, lost connection) | empty tracking table; InnoDB rolled back all data | runs normally; the empty table doesn't change the fingerprint, so the approval stays valid |
| After the commit, before Alembic records the revision | COMPLETED row and converted data | verifies `post_checksum` against the current data. If equal, it only records the revision. If not, it **refuses** and requires manual review. It never converts twice. |
| Connection lost during `COMMIT` | either of the two rows above | the tracking row is atomic with the data, so its presence or absence tells which |
| Anything unexpected | n/a | restore the §5.6 backup |

### 5.5 Post-conversion verification
- Re-run the inventory. The verdict must be `ALREADY_CONVERTED`, and every paired event must now classify as `utc` (local value ≈ Python UTC value).
- The tracking `post_checksum` must match the current converted set.
- Row counts must be unchanged, and the Python-UTC and DATE columns must be byte-identical. Compare per-table checksums of those columns before and after.

### 5.6 Backup and downgrade
- **Backup:** right before the migration, with every writer stopped:
  `mysqldump --single-transaction --routines --triggers --no-tablespaces <db>`.
  The restore must be **tested** into a scratch database (`<db>_restore_check`), with row counts compared. The dump contains business data, so it is stored privately and never committed.
- **Downgrade:** only within the same maintenance window, before the UTC application has written anything. It runs only if the tracking row exists and `post_checksum` still equals the current converted set. It adds the offset back in one locked transaction and deletes the tracking row. In every other case the downgrade refuses, and recovery is restoring the backup.

---

## 6. Coordinated deployment (maintenance window)

1. Stop the Flask application and any other server process. Close MySQL Workbench and other clients. Confirm `SHOW PROCESSLIST` shows only your own session.
2. Take the backup and test the restore (§5.6).
3. Run the final inventory with the reviewed interval. Set its end to the latest stored value; the app is stopped, so nothing new arrives.
4. The owner reviews the complete preview and writes the approval file with both fingerprints.
5. Deliver the 9.3.1C UTC application code and migration 0007 together. Run `alembic upgrade head`; it verifies the fingerprints under the lock.
6. Post-conversion verification (§5.5).
7. Start the application and smoke-test in several browser time zones.
8. If any step fails: the application stays stopped. Follow §5.4, or restore the backup and redeploy the previous code.

The MySQL global time zone is never changed. The UTC application sets `+00:00` per session.
