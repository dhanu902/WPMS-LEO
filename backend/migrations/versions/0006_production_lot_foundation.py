"""Production Lot foundation (Step 9.3.1)

Creates ``production_lots`` only. No existing table or record is changed:
GRNs, GRN items, styles and the preliminary (unmigrated) models in
app/models/operational.py are untouched. Lot numbers use the existing
``document_sequences`` table (sequence LOT); no rows are created here.

Safety (MySQL/MariaDB DDL is not transactional — each statement commits):
  * Every check runs before any change. The referenced tables must exist
    with exactly the expected key types, and the server must enforce CHECK
    constraints. An existing ``production_lots`` table (left by an
    interrupted run) is accepted ONLY if it matches the expected schema in
    every verified property (see "Schema verification" below); otherwise
    the upgrade stops with "nothing was changed". An incompatible table is
    never dropped, recreated or altered, and its rows are never touched.
  * Resumable: CREATE TABLE is a single statement. If a run stopped after
    it, running the upgrade again verifies the table and creates only the
    named indexes that are missing. An index that exists under an expected
    name but with a different definition is rejected, not replaced.
  * Post-verification: after the table and indexes exist, the full
    verification runs again (no missing index allowed). alembic_version
    moves to 0006 only if it passes.
  * Downgrade refuses while any production lot exists (records are never
    destroyed by a downgrade).

Schema verification (what "matches" means)
  Verified from the database catalogue: information_schema on MySQL and
  MariaDB; PRAGMA data and the stored CREATE statement on SQLite.
  * Columns: exactly the expected set; nullability; exact type including
    integer width (INT vs BIGINT) and signedness (MySQL/MariaDB), VARCHAR
    length, TEXT, DATETIME with no fractional seconds, ENUM values in
    order ('DRAFT', 'CANCELLED'); defaults (CURRENT_TIMESTAMP on the two
    timestamps, none elsewhere); no generated columns, no ON UPDATE.
    Integer display widths such as int(11) are ignored (formatting only).
    SQLite: identifiers are declared INTEGER, the intentional variant of
    BIGINT that keeps ``id`` a rowid alias; ``status`` is VARCHAR(9), and
    its two values are enforced by ck_production_lots_cancellation.
  * Primary key exactly (id); ``id`` is the only auto-increment column
    (SQLite: INTEGER PRIMARY KEY rowid alias, not WITHOUT ROWID).
  * uq_production_lots_lot_number: a full (non-prefix, non-partial) unique
    index on exactly (lot_number).
  * Named indexes: exact columns and order, non-unique, plain B-tree, no
    prefix, partial or expression parts. Other indexes are allowed only if
    they are the non-unique single-purpose indexes MySQL/MariaDB create
    automatically for a foreign key (their columns equal that key's).
  * Foreign keys: exactly four; local columns, referenced table and
    columns; type of local column identical to the referenced key;
    ON DELETE and ON UPDATE must be RESTRICT or NO ACTION (equivalent for
    InnoDB; immediate in SQLite without DEFERRABLE). CASCADE, SET NULL and
    SET DEFAULT are rejected. A deferrable foreign key is rejected.
  * CHECK constraints: exactly the three named ones, each compared by
    parsing both expressions into a normalised tree (keyword case,
    quoting, charset introducers, redundant parentheses and operand order
    of AND / OR / = / <> do not matter; precedence does). Enforcement: MySQL
    ENFORCED = YES; MariaDB @@check_constraint_checks = 1; SQLite
    ignore_check_constraints = 0.
  * Table: InnoDB engine, not partitioned, and no column with a collation
    different from the table's own (MySQL/MariaDB).
  Not verified (documented limitation): the table's default character set
  and collation, index visibility (MySQL INVISIBLE / MariaDB IGNORED),
  AUTO_INCREMENT start value, and comments. None of them changes which
  rows the database accepts. Any other database dialect is refused for
  an existing table, because compatibility cannot be established.

Revision ID: 0006_production_lot_foundation
Revises: 0005_paper_grn_reference
Create Date: 2026-12-04 19:00:00.000000

"""
import re
from typing import Dict, List, Optional, Sequence, Tuple, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "0006_production_lot_foundation"
down_revision: Union[str, None] = "0005_paper_grn_reference"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "production_lots"
BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
STATUS_VALUES = ("DRAFT", "CANCELLED")
LOT_STATUS = sa.Enum(*STATUS_VALUES, name="productionlotstatusenum")
MAX_LINE_QTY = 1_000_000          # frozen copy of app.models.grn.MAX_LINE_QTY at 0006

INDEXES = (
    ("ix_production_lots_item_status", ["grn_item_id", "status"]),
    ("ix_production_lots_status_created", ["status", "created_at"]),
    ("ix_production_lots_created_by_id", ["created_by_id"]),
    ("ix_production_lots_updated_by_id", ["updated_by_id"]),
    ("ix_production_lots_cancelled_by_id", ["cancelled_by_id"]),
)
UNIQUE_NAME = "uq_production_lots_lot_number"
UNIQUE_COLUMNS = ["lot_number"]

CHECKS: Dict[str, str] = {
    "ck_production_lots_qty": f"planned_qty >= 1 AND planned_qty <= {MAX_LINE_QTY}",
    "ck_production_lots_row_version": "row_version >= 1",
    "ck_production_lots_cancellation": (
        "(status = 'DRAFT' AND cancelled_by_id IS NULL AND cancelled_at IS NULL "
        "AND cancel_reason IS NULL) OR "
        "(status = 'CANCELLED' AND cancelled_by_id IS NOT NULL AND cancelled_at IS NOT NULL "
        "AND cancel_reason IS NOT NULL AND TRIM(cancel_reason) <> '')"
    ),
}

# column -> (kind, argument, nullable, default). Kinds: bigint / int (signed),
# varchar (length), text, enum (values), datetime (no fractional seconds).
# default: None (no default) or "now" (CURRENT_TIMESTAMP).
Spec = Tuple[str, object, bool, Optional[str]]
EXPECTED: Dict[str, Spec] = {
    "id": ("bigint", None, False, None),
    "lot_number": ("varchar", 20, False, None),
    "grn_item_id": ("bigint", None, False, None),
    "planned_qty": ("int", None, False, None),
    "lot_name": ("varchar", 150, True, None),
    "customer_instructions": ("text", None, True, None),
    "remarks": ("varchar", 500, True, None),
    "status": ("enum", STATUS_VALUES, False, None),
    "row_version": ("int", None, False, None),
    "created_by_id": ("int", None, False, None),
    "updated_by_id": ("int", None, True, None),
    "cancelled_by_id": ("int", None, True, None),
    "cancelled_at": ("datetime", None, True, None),
    "cancel_reason": ("varchar", 255, True, None),
    "created_at": ("datetime", None, False, "now"),
    "updated_at": ("datetime", None, False, "now"),
}
# local column -> (referenced table, referenced column)
FOREIGN_KEYS: Dict[str, Tuple[str, str]] = {
    "grn_item_id": ("grn_items", "id"),
    "created_by_id": ("users", "id"),
    "updated_by_id": ("users", "id"),
    "cancelled_by_id": ("users", "id"),
}
# Referenced keys created by migrations 0001 (users) and 0004 (grn_items).
REFERENCED_KEYS: Dict[str, str] = {"users": "int", "grn_items": "bigint"}
RESTRICTIVE = {"RESTRICT", "NO ACTION"}


# ---------------------------------------------------------------------------
# SQL boolean-expression normalisation (for CHECK constraints)
# ---------------------------------------------------------------------------

class _Unparseable(Exception):
    pass


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<intro>_[A-Za-z0-9]+(?='))            # charset introducer: _utf8mb4'x'
  | (?P<str>'(?:[^']|'')*')
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<qid>`(?:[^`]|``)*`|"(?:[^"]|"")*"|\[[^\]]*\])
  | (?P<word>[A-Za-z_][A-Za-z0-9_$]*)
  | (?P<op><>|!=|>=|<=|=|<|>)
  | (?P<sym>.)
""", re.VERBOSE | re.DOTALL)


def _tokens(sql: str) -> List[Tuple[str, str]]:
    # MySQL's information_schema shows quotes inside CHECK_CLAUSE escaped
    # with a backslash (\'); none of the expected expressions contain a
    # literal backslash, so unescaping is safe here.
    sql = sql.replace("\\'", "'")
    out = []
    for m in _TOKEN.finditer(sql):
        kind = m.lastgroup
        text = m.group(kind)
        if kind in ("ws", "intro"):
            continue
        if kind == "str":
            out.append(("str", text[1:-1].replace("''", "'")))
        elif kind == "num":
            out.append(("num", text))
        elif kind == "qid":
            out.append(("qid", text[1:-1].lower()))
        elif kind == "word":
            out.append(("word", text.lower()))
        else:
            out.append((kind, text))
    return out


class _Parser:
    """and/or/not, comparisons, IS [NOT] NULL, function calls, literals."""

    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    def peek(self, offset=0):
        j = self.i + offset
        return self.toks[j] if j < len(self.toks) else (None, None)

    def take(self):
        tok = self.peek()
        if tok[0] is None:
            raise _Unparseable("unexpected end")
        self.i += 1
        return tok

    def word(self, value):
        tok = self.peek()
        if tok == ("word", value):
            self.i += 1
            return True
        return False

    def expect(self, kind, value):
        if self.take() != (kind, value):
            raise _Unparseable(f"expected {value}")

    def parse(self):
        node = self.or_()
        if self.peek()[0] is not None:
            raise _Unparseable("trailing tokens")
        return node

    def or_(self):
        parts = [self.and_()]
        while self.word("or"):
            parts.append(self.and_())
        return _flat("or", parts)

    def and_(self):
        parts = [self.not_()]
        while self.word("and"):
            parts.append(self.not_())
        return _flat("and", parts)

    def not_(self):
        if self.word("not"):
            return ("not", self.not_())
        return self.cmp()

    def cmp(self):
        left = self.primary()
        kind, value = self.peek()
        if kind == "op":
            self.i += 1
            return _cmp(value, left, self.primary())
        if self.word("is"):
            negated = self.word("not")
            if not self.word("null"):
                raise _Unparseable("expected NULL")
            return ("notnull" if negated else "isnull", left)
        return left

    def primary(self):
        kind, value = self.take()
        if (kind, value) == ("sym", "("):
            node = self.or_()
            self.expect("sym", ")")
            return node
        if kind == "str":
            return ("str", value)
        if kind == "num":
            return ("num", str(int(value)) if value.isdigit() else value)
        if kind == "word" and value in ("and", "or", "not", "is", "null"):
            raise _Unparseable(f"unexpected {value}")
        if kind in ("word", "qid"):
            if kind == "word" and self.peek() == ("sym", "("):
                self.i += 1
                args = []
                if self.peek() != ("sym", ")"):
                    args.append(self.or_())
                    while self.peek() == ("sym", ","):
                        self.i += 1
                        args.append(self.or_())
                self.expect("sym", ")")
                return ("fn", value, tuple(args))
            return ("col", value)
        raise _Unparseable(f"unexpected token {value!r}")


def _flat(kind, parts):
    items = []
    for part in parts:
        items.extend(part[1] if part[0] == kind else [part])
    if len(items) == 1:
        return items[0]
    return (kind, tuple(sorted(items, key=repr)))


_MIRROR = {">": "<", "<": ">", ">=": "<=", "<=": ">=", "=": "=", "<>": "<>"}


def _cmp(op_, left, right):
    op_ = "<>" if op_ == "!=" else op_
    literal = ("str", "num")
    if left[0] in literal and right[0] not in literal:
        left, right, op_ = right, left, _MIRROR[op_]
    if op_ in ("=", "<>") and repr(right) < repr(left) and (left[0] in literal) == (right[0] in literal):
        left, right = right, left
    return ("cmp", op_, left, right)


def normalise_expression(sql: str):
    """Canonical tree of a CHECK expression, or None if it cannot be parsed
    (an unparseable expression never matches — fail safe)."""
    try:
        return _Parser(_tokens(sql)).parse()
    except (_Unparseable, KeyError, ValueError):
        return None


EXPECTED_CHECK_TREES = {name: normalise_expression(sql) for name, sql in CHECKS.items()}


# ---------------------------------------------------------------------------
# Catalogue reflection -> normalised facts
# ---------------------------------------------------------------------------

def _bind():
    return op.get_bind()


def _inspector():
    return sa.inspect(_bind())  # fresh each call: the schema changes as we go


def _dialect() -> str:
    name = _bind().dialect.name
    return "mysql" if name in ("mysql", "mariadb") else name


def _is_mariadb() -> bool:
    return bool(getattr(_bind().dialect, "is_mariadb", False)) or _bind().dialect.name == "mariadb"


def _rows(sql: str, **params):
    return _bind().execute(sa.text(sql), params).mappings().all()


def _norm_default(raw) -> Optional[str]:
    if raw is None:
        return None
    text = str(raw).strip()
    if text.upper() == "NULL":           # MariaDB shows "no default" as 'NULL'
        return None
    bare = re.sub(r"[\s()]", "", text).lower()
    if bare in ("current_timestamp", "now"):
        return "now"
    return text


def _mysql_columns(table: str) -> Dict[str, dict]:
    cols = {}
    rows = _rows(
        "SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, EXTRA, "
        "CHARACTER_MAXIMUM_LENGTH, DATETIME_PRECISION, COLLATION_NAME "
        "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t",
        t=table)
    for r in rows:
        data_type = (r["DATA_TYPE"] or "").lower()
        column_type = (r["COLUMN_TYPE"] or "").lower()
        extra_text = (r["EXTRA"] or "").lower()
        info = {
            "kind": data_type, "length": r["CHARACTER_MAXIMUM_LENGTH"],
            "unsigned": "unsigned" in column_type, "zerofill": "zerofill" in column_type,
            "nullable": r["IS_NULLABLE"] == "YES", "default": _norm_default(r["COLUMN_DEFAULT"]),
            "autoincrement": "auto_increment" in extra_text,
            "precision": r["DATETIME_PRECISION"], "collation": r["COLLATION_NAME"],
            "extra_problems": [],
        }
        if data_type == "enum":
            info["values"] = tuple(v.replace("''", "'") for v in re.findall(r"'((?:[^']|'')*)'", r["COLUMN_TYPE"]))
        if "generated" in extra_text and "default_generated" not in extra_text:
            info["extra_problems"].append("is a generated column")
        if "on update" in extra_text:
            info["extra_problems"].append("has ON UPDATE behaviour")
        cols[r["COLUMN_NAME"]] = info
    return cols


def _mysql_facts() -> dict:
    facts = {"problems": []}
    table_row = _rows(
        "SELECT ENGINE, CREATE_OPTIONS, TABLE_COLLATION FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t", t=TABLE)[0]
    if (table_row["ENGINE"] or "").lower() != "innodb":
        facts["problems"].append(f"storage engine is {table_row['ENGINE']}, expected InnoDB")
    if "partitioned" in (table_row["CREATE_OPTIONS"] or "").lower():
        facts["problems"].append("table is partitioned")
    cols = _mysql_columns(TABLE)
    for name, info in cols.items():
        if info["collation"] and info["collation"] != table_row["TABLE_COLLATION"]:
            facts["problems"].append(f"{name} has collation {info['collation']}, "
                                     f"different from the table's {table_row['TABLE_COLLATION']}")
    facts["columns"] = cols

    indexes: Dict[str, dict] = {}
    for r in _rows(
            "SELECT INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME, SUB_PART, INDEX_TYPE "
            "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :t "
            "ORDER BY INDEX_NAME, SEQ_IN_INDEX", t=TABLE):
        idx = indexes.setdefault(r["INDEX_NAME"], {"columns": [], "unique": not int(r["NON_UNIQUE"]),
                                                   "plain": True})
        idx["columns"].append(r["COLUMN_NAME"])
        if r["COLUMN_NAME"] is None or r["SUB_PART"] is not None or (r["INDEX_TYPE"] or "").upper() != "BTREE":
            idx["plain"] = False
    facts["pk"] = indexes.pop("PRIMARY", {"columns": []})["columns"]
    facts["indexes"] = indexes

    fks: Dict[str, dict] = {}
    current_schema = _rows("SELECT DATABASE() AS d")[0]["d"]
    for r in _rows(
            "SELECT rc.CONSTRAINT_NAME, rc.UPDATE_RULE, rc.DELETE_RULE, k.COLUMN_NAME, "
            "k.REFERENCED_TABLE_SCHEMA, k.REFERENCED_TABLE_NAME, k.REFERENCED_COLUMN_NAME "
            "FROM information_schema.REFERENTIAL_CONSTRAINTS rc "
            "JOIN information_schema.KEY_COLUMN_USAGE k ON k.CONSTRAINT_SCHEMA = rc.CONSTRAINT_SCHEMA "
            " AND k.CONSTRAINT_NAME = rc.CONSTRAINT_NAME AND k.TABLE_NAME = rc.TABLE_NAME "
            "WHERE rc.CONSTRAINT_SCHEMA = DATABASE() AND rc.TABLE_NAME = :t "
            "ORDER BY rc.CONSTRAINT_NAME, k.ORDINAL_POSITION", t=TABLE):
        fk = fks.setdefault(r["CONSTRAINT_NAME"], {
            "columns": [], "ref_columns": [], "ref_table": r["REFERENCED_TABLE_NAME"],
            "on_delete": (r["DELETE_RULE"] or "").upper(), "on_update": (r["UPDATE_RULE"] or "").upper(),
            "deferrable": False, "same_schema": True})
        fk["columns"].append(r["COLUMN_NAME"])
        fk["ref_columns"].append(r["REFERENCED_COLUMN_NAME"])
        if r["REFERENCED_TABLE_SCHEMA"] != current_schema:
            fk["same_schema"] = False
    facts["fks"] = list(fks.values())

    enforced_sql = "" if _is_mariadb() else ", tc.ENFORCED"
    checks = {}
    for r in _rows(
            "SELECT tc.CONSTRAINT_NAME, cc.CHECK_CLAUSE" + enforced_sql + " "
            "FROM information_schema.TABLE_CONSTRAINTS tc "
            "JOIN information_schema.CHECK_CONSTRAINTS cc ON cc.CONSTRAINT_SCHEMA = tc.CONSTRAINT_SCHEMA "
            " AND cc.CONSTRAINT_NAME = tc.CONSTRAINT_NAME "
            + (" AND cc.TABLE_NAME = tc.TABLE_NAME " if _is_mariadb() else "") +
            "WHERE tc.TABLE_SCHEMA = DATABASE() AND tc.TABLE_NAME = :t AND tc.CONSTRAINT_TYPE = 'CHECK'",
            t=TABLE):
        enforced = True if _is_mariadb() else (r["ENFORCED"] or "").upper() == "YES"
        checks[r["CONSTRAINT_NAME"]] = {"sql": r["CHECK_CLAUSE"], "enforced": enforced}
    facts["checks"] = checks
    facts["unnamed_checks"] = 0
    return facts


def _sqlite_split_definitions(create_sql: str) -> Tuple[List[List[Tuple[str, str]]], bool]:
    """Top-level definitions of a CREATE TABLE as token lists, plus WITHOUT ROWID."""
    toks = _tokens(create_sql)
    start = next(i for i, t in enumerate(toks) if t == ("sym", "("))
    depth, current, defs, end = 0, [], [], None
    for i in range(start, len(toks)):
        tok = toks[i]
        if tok == ("sym", "("):
            depth += 1
            if depth == 1:
                continue
        elif tok == ("sym", ")"):
            depth -= 1
            if depth == 0:
                defs.append(current)
                end = i
                break
        elif tok == ("sym", ",") and depth == 1:
            defs.append(current)
            current = []
            continue
        current.append(tok)
    tail = [t[1] for t in toks[end + 1:]] if end is not None else []
    without_rowid = "without" in tail and "rowid" in tail
    return defs, without_rowid


def _balanced(toks, open_index):
    """Tokens inside the parentheses that open at open_index."""
    depth = 0
    for j in range(open_index, len(toks)):
        if toks[j] == ("sym", "("):
            depth += 1
        elif toks[j] == ("sym", ")"):
            depth -= 1
            if depth == 0:
                return toks[open_index + 1:j]
    raise _Unparseable("unbalanced")


def _sqlite_checks(create_sql: str):
    defs, without_rowid = _sqlite_split_definitions(create_sql)
    named, unnamed = {}, 0
    for d in defs:
        for i, tok in enumerate(d):
            if tok != ("word", "check") or i + 1 >= len(d) or d[i + 1] != ("sym", "("):
                continue
            inner = _balanced(d, i + 1)
            name = None
            if i >= 2 and d[i - 2] == ("word", "constraint") and d[i - 1][0] in ("word", "qid"):
                name = d[i - 1][1]
            try:
                tree = _Parser(inner).parse()
            except _Unparseable:
                tree = None
            if name is None:
                unnamed += 1
            else:
                named[name] = {"tree": tree, "enforced": True}
    return named, unnamed, without_rowid


def _sqlite_columns(table: str) -> Tuple[Dict[str, dict], List[str]]:
    cols, pk = {}, []
    for _cid, name, declared, notnull, dflt, pk_pos in _bind().exec_driver_sql(
            f"PRAGMA table_info({table})").fetchall():
        declared_norm = re.sub(r"\s+", "", (declared or "")).upper()
        info = {"declared": declared_norm, "nullable": not notnull, "default": _norm_default(dflt),
                "unsigned": False, "zerofill": False, "autoincrement": False, "precision": 0,
                "extra_problems": []}
        m = re.fullmatch(r"VARCHAR\((\d+)\)", declared_norm)
        if declared_norm == "INTEGER":
            info["kind"] = "integer"
        elif m:
            info["kind"], info["length"] = "varchar", int(m.group(1))
        elif declared_norm == "TEXT":
            info["kind"] = "text"
        elif declared_norm == "DATETIME":
            info["kind"] = "datetime"
        else:
            info["kind"] = declared_norm.lower() or "(none)"
        cols[name] = info
        if pk_pos:
            pk.append((pk_pos, name))
    hidden = [r[1] for r in _bind().exec_driver_sql(f"PRAGMA table_xinfo({table})").fetchall() if r[6] != 0]
    for name in hidden:
        cols.setdefault(name, {"kind": "generated", "nullable": True, "default": None, "unsigned": False,
                               "zerofill": False, "autoincrement": False, "precision": 0,
                               "extra_problems": ["is a generated column"]})
    return cols, [name for _, name in sorted(pk)]


def _sqlite_facts() -> dict:
    facts = {"problems": []}
    bind = _bind()
    create_sql = bind.exec_driver_sql(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).scalar() or ""
    cols, pk = _sqlite_columns(TABLE)
    named, unnamed, without_rowid = _sqlite_checks(create_sql)
    if without_rowid:
        facts["problems"].append("table is WITHOUT ROWID (id would not auto-increment)")
    if pk == ["id"] and cols.get("id", {}).get("kind") == "integer" and not without_rowid:
        cols["id"]["autoincrement"] = True      # INTEGER PRIMARY KEY = rowid alias
    facts["columns"], facts["pk"] = cols, pk
    facts["checks"] = named
    facts["unnamed_checks"] = unnamed
    if bind.exec_driver_sql("PRAGMA ignore_check_constraints").scalar():
        facts["problems"].append("CHECK constraints are switched off (PRAGMA ignore_check_constraints)")

    indexes = {}
    unique_names = {u["name"]: u["column_names"] for u in _inspector().get_unique_constraints(TABLE) if u.get("name")}
    for _seq, name, unique, origin, partial in bind.exec_driver_sql(f"PRAGMA index_list({TABLE})").fetchall():
        if origin == "pk":
            continue
        info_rows = bind.exec_driver_sql(f"PRAGMA index_xinfo('{name}')").fetchall()
        key_rows = [r for r in info_rows if r[5]]           # key columns only
        columns = [r[2] for r in key_rows]
        entry = {"columns": columns, "unique": bool(unique),
                 "plain": not partial and all(c is not None for c in columns)}
        if origin == "u":
            # Unique table constraint: SQLite names the index sqlite_autoindex_*;
            # map it to the constraint name that declares the same columns.
            match = [n for n, c in unique_names.items() if list(c) == columns]
            indexes[match[0] if match else name] = entry
        else:
            indexes[name] = entry
    facts["indexes"] = indexes

    fks: Dict[int, dict] = {}
    for fk_id, seq, ref_table, local, ref_col, on_update, on_delete, match in bind.exec_driver_sql(
            f"PRAGMA foreign_key_list({TABLE})").fetchall():
        fk = fks.setdefault(fk_id, {"columns": [], "ref_columns": [], "ref_table": ref_table,
                                    "on_delete": on_delete.upper(), "on_update": on_update.upper(),
                                    "deferrable": False, "same_schema": True})
        fk["columns"].append(local)
        fk["ref_columns"].append(ref_col if ref_col is not None else "id")
    if re.search(r"\bDEFERRABLE\b", create_sql, re.IGNORECASE) and not re.search(
            r"\bNOT\s+DEFERRABLE\b", create_sql, re.IGNORECASE):
        for fk in fks.values():
            fk["deferrable"] = True
    facts["fks"] = list(fks.values())
    return facts


def _column_signature(table: str, column: str) -> Optional[Tuple]:
    """Exact storage type of a key column, for foreign-key compatibility."""
    if _dialect() == "mysql":
        info = _mysql_columns(table).get(column)
        return None if info is None else (info["kind"], info["unsigned"], info["zerofill"])
    if _dialect() == "sqlite":
        info = _sqlite_columns(table)[0].get(column)
        return None if info is None else (info["kind"],)
    return None


def _expected_signature(kind: str) -> Tuple:
    if _dialect() == "sqlite":
        return ("integer",)
    return (kind, False, False)


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def _column_problems(name: str, spec: Spec, info: dict) -> List[str]:
    kind, arg, nullable, default = spec
    found = info["kind"]
    problems = []
    if _dialect() == "sqlite":
        wanted = {"bigint": "integer", "int": "integer"}.get(kind, kind)
        length = arg if kind == "varchar" else None
        if kind == "enum":       # SQLAlchemy stores an Enum as VARCHAR(longest value) on SQLite
            wanted, length = "varchar", max(len(v) for v in arg)
        if found != wanted or (length is not None and info.get("length") != length):
            shown = info.get("declared") or found
            exp = "INTEGER" if wanted == "integer" else (f"VARCHAR({length})" if length else wanted.upper())
            problems.append(f"{name} is declared {shown}, expected {exp}")
    else:
        if kind in ("bigint", "int"):
            if found != kind or info["unsigned"] or info["zerofill"]:
                desc = found + (" unsigned" if info["unsigned"] else "") + (" zerofill" if info["zerofill"] else "")
                problems.append(f"{name} is {desc.upper()}, expected signed {kind.upper()}")
        elif kind == "varchar":
            if found != "varchar" or info["length"] != arg:
                problems.append(f"{name} is {found}({info['length']}), expected varchar({arg})")
        elif kind == "enum":
            if found != "enum" or tuple(info.get("values", ())) != tuple(arg):
                vals = info.get("values")
                problems.append(f"{name} is {found}{list(vals) if vals else ''}, expected ENUM{list(arg)}")
        elif kind == "datetime":
            if found != "datetime" or (info["precision"] or 0) != 0:
                problems.append(f"{name} is {found}({info['precision']}), expected DATETIME")
        elif found != kind:
            problems.append(f"{name} is {found}, expected {kind}")
    if info["nullable"] != nullable:
        problems.append(f"{name} {'allows' if info['nullable'] else 'does not allow'} NULL, "
                        f"expected {'nullable' if nullable else 'NOT NULL'}")
    if info["default"] != default:
        exp = "CURRENT_TIMESTAMP" if default == "now" else "no default"
        got = "CURRENT_TIMESTAMP" if info["default"] == "now" else (info["default"] or "no default")
        problems.append(f"{name} default is {got}, expected {exp}")
    if info["autoincrement"] != (name == "id"):
        problems.append(f"{name} {'is' if info['autoincrement'] else 'is not'} auto-increment"
                        + ("" if name == "id" else ", expected not"))
    problems.extend(f"{name} {p}" for p in info["extra_problems"])
    return problems


def _schema_problems(allow_missing_indexes: bool = True) -> List[str]:
    dialect = _dialect()
    if dialect == "mysql":
        facts = _mysql_facts()
    elif dialect == "sqlite":
        facts = _sqlite_facts()
    else:
        return [f"verification of an existing table is not supported on '{dialect}'"]

    problems = list(facts["problems"])
    cols = facts["columns"]
    missing = sorted(set(EXPECTED) - set(cols))
    extra = sorted(set(cols) - set(EXPECTED))
    if missing:
        problems.append("missing columns: " + ", ".join(missing))
    if extra:
        problems.append("unexpected columns: " + ", ".join(extra))
    for name, spec in EXPECTED.items():
        if name in cols:
            problems.extend(_column_problems(name, spec, cols[name]))

    if facts["pk"] != ["id"]:
        problems.append(f"primary key is ({', '.join(facts['pk']) or 'none'}), expected (id)")

    indexes = dict(facts["indexes"])
    uq = indexes.pop(UNIQUE_NAME, None)
    if uq is None:
        problems.append(f"unique constraint {UNIQUE_NAME} is missing")
    elif not uq["unique"] or uq["columns"] != UNIQUE_COLUMNS or not uq["plain"]:
        problems.append(f"{UNIQUE_NAME} is {'UNIQUE' if uq['unique'] else 'NOT UNIQUE'} on "
                        f"({', '.join(str(c) for c in uq['columns'])})"
                        f"{'' if uq['plain'] else ' (prefix/partial/expression)'}, "
                        f"expected a full unique index on (lot_number)")

    for name, columns in INDEXES:
        idx = indexes.pop(name, None)
        if idx is None:
            if not allow_missing_indexes:
                problems.append(f"index {name} is missing")
            continue
        if idx["unique"] or idx["columns"] != columns or not idx["plain"]:
            problems.append(f"index {name} is {'UNIQUE ' if idx['unique'] else ''}on "
                            f"({', '.join(str(c) for c in idx['columns'])})"
                            f"{'' if idx['plain'] else ' (prefix/partial/expression)'}, "
                            f"expected ({', '.join(columns)})")
    fk_column_sets = [list(fk["columns"]) for fk in facts["fks"]]
    for name, idx in indexes.items():
        harmless = (dialect == "mysql" and not idx["unique"] and idx["plain"]
                    and idx["columns"] in fk_column_sets)
        if not harmless:
            problems.append(f"unexpected {'unique ' if idx['unique'] else ''}index {name} on "
                            f"({', '.join(str(c) for c in idx['columns'])})")

    found_fks = {}
    for fk in facts["fks"]:
        if len(fk["columns"]) != 1:
            problems.append(f"unexpected composite foreign key on ({', '.join(fk['columns'])})")
            continue
        col = fk["columns"][0]
        if col in found_fks or col not in FOREIGN_KEYS:
            problems.append(f"unexpected foreign key on {col}")
            continue
        found_fks[col] = fk
    for col, (ref_table, ref_col) in FOREIGN_KEYS.items():
        fk = found_fks.get(col)
        if fk is None:
            problems.append(f"foreign key {col} -> {ref_table}.{ref_col} is missing")
            continue
        if fk["ref_table"] != ref_table or fk["ref_columns"] != [ref_col] or not fk["same_schema"]:
            problems.append(f"foreign key {col} references {fk['ref_table']}"
                            f"({', '.join(str(c) for c in fk['ref_columns'])}), expected {ref_table}({ref_col})")
        for action in ("on_delete", "on_update"):
            if fk[action] not in RESTRICTIVE:
                problems.append(f"foreign key {col} has {action.replace('_', ' ').upper()} {fk[action]}, "
                                "expected RESTRICT / NO ACTION")
        if fk["deferrable"]:
            problems.append(f"foreign key {col} is DEFERRABLE")
        local_sig = _column_signature(TABLE, col)
        ref_sig = _column_signature(fk["ref_table"], fk["ref_columns"][0]) if fk["ref_columns"][0] else None
        if local_sig is not None and ref_sig is not None and local_sig != ref_sig:
            problems.append(f"foreign key {col} type {local_sig} differs from {fk['ref_table']}"
                            f".{fk['ref_columns'][0]} type {ref_sig}")

    checks = facts["checks"]
    for name, expected_tree in EXPECTED_CHECK_TREES.items():
        found = checks.get(name)
        if found is None:
            problems.append(f"CHECK constraint {name} is missing")
            continue
        tree = found["tree"] if "tree" in found else normalise_expression(found["sql"])
        if tree is None or tree != expected_tree:
            problems.append(f"CHECK constraint {name} has a different expression")
        if not found["enforced"]:
            problems.append(f"CHECK constraint {name} is NOT ENFORCED")
    for name in sorted(set(checks) - set(EXPECTED_CHECK_TREES)):
        problems.append(f"unexpected CHECK constraint {name}")
    if facts["unnamed_checks"]:
        problems.append(f"{facts['unnamed_checks']} unexpected unnamed CHECK constraint(s)")
    return problems


# ---------------------------------------------------------------------------
# Preflight, creation, upgrade, downgrade
# ---------------------------------------------------------------------------

def _server_problems() -> List[str]:
    """The server must enforce CHECK constraints (the lot rules rely on them)."""
    if _dialect() != "mysql":
        if _dialect() == "sqlite" and _bind().exec_driver_sql("PRAGMA ignore_check_constraints").scalar():
            return ["CHECK constraints are switched off (PRAGMA ignore_check_constraints)"]
        return []
    has_checks = _rows(
        "SELECT COUNT(*) AS n FROM information_schema.TABLES "
        "WHERE TABLE_SCHEMA = 'information_schema' AND TABLE_NAME = 'CHECK_CONSTRAINTS'")[0]["n"]
    if not has_checks:
        return ["this server does not enforce CHECK constraints "
                "(MySQL 8.0.16+ or MariaDB 10.2.22+ is required)"]
    if _is_mariadb():
        if not int(_rows("SELECT @@check_constraint_checks AS v")[0]["v"]):
            return ["CHECK constraints are switched off (check_constraint_checks = 0)"]
    return []


def _preflight() -> None:
    insp = _inspector()
    problems = []
    if _dialect() not in ("mysql", "sqlite"):
        problems.append(f"database dialect '{_bind().dialect.name}' is not supported by this migration")
    for table in ("grn_items", "grns", "users", "document_sequences"):
        if not insp.has_table(table):
            problems.append(f"required table '{table}' is missing (apply earlier migrations first)")
    if not problems:
        problems.extend(_server_problems())
        for table, kind in REFERENCED_KEYS.items():
            pk = insp.get_pk_constraint(table).get("constrained_columns") or []
            if pk != ["id"]:
                problems.append(f"{table} primary key is ({', '.join(pk)}), expected (id)")
            sig = _column_signature(table, "id")
            if sig != _expected_signature(kind):
                problems.append(f"{table}.id has type {sig}, expected {_expected_signature(kind)}")
    if not problems and insp.has_table(TABLE):
        schema = _schema_problems(allow_missing_indexes=True)
        if schema:
            problems.append(f"an existing '{TABLE}' table does not match the expected schema ("
                            + "; ".join(schema) + ")")
    if problems:
        raise RuntimeError(
            "Cannot upgrade to 0006 — nothing was changed:\n  - " + "\n  - ".join(problems)
        )


def _create_table() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", BigId, autoincrement=True, nullable=False),
        sa.Column("lot_number", sa.String(length=20), nullable=False),
        sa.Column("grn_item_id", BigId, nullable=False),
        sa.Column("planned_qty", sa.Integer(), nullable=False),
        sa.Column("lot_name", sa.String(length=150), nullable=True),
        sa.Column("customer_instructions", sa.Text(), nullable=True),
        sa.Column("remarks", sa.String(length=500), nullable=True),
        sa.Column("status", LOT_STATUS, nullable=False),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("cancelled_by_id", sa.Integer(), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("cancel_reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(*UNIQUE_COLUMNS, name=UNIQUE_NAME),
        sa.ForeignKeyConstraint(["grn_item_id"], ["grn_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["cancelled_by_id"], ["users.id"], ondelete="RESTRICT"),
        *[sa.CheckConstraint(sql, name=name) for name, sql in CHECKS.items()],
        mysql_engine="InnoDB",
    )


def upgrade() -> None:
    if context.is_offline_mode():
        _create_table()
        for name, columns in INDEXES:
            op.create_index(name, TABLE, columns)
        return

    _preflight()                      # raises before any DDL if anything is incompatible
    if not _inspector().has_table(TABLE):
        _create_table()
    existing = {i["name"] for i in _inspector().get_indexes(TABLE)}
    for name, columns in INDEXES:
        if name not in existing:      # an existing one was already verified by _preflight
            op.create_index(name, TABLE, columns)

    final = _schema_problems(allow_missing_indexes=False)
    if final:
        raise RuntimeError(
            f"0006: '{TABLE}' was created but does not verify; alembic_version stays at 0005 "
            "and no data was changed:\n  - " + "\n  - ".join(final)
        )


def downgrade() -> None:
    bind = op.get_bind()
    if not _inspector().has_table(TABLE):
        return
    count = bind.execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar() or 0
    if count:
        raise RuntimeError(
            f"Cannot downgrade: {count} production lot(s) exist and would be destroyed. "
            "Production lot records are never deleted automatically. Nothing was changed."
        )
    op.drop_table(TABLE)   # its indexes and constraints go with it
    LOT_STATUS.drop(bind, checkfirst=True)
