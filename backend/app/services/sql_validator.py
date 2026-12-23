"""SQL validation: the security gate in front of query execution. Fails closed.

A statement is accepted only if it parses as exactly ONE read-only query (SELECT / set operation / WITH ... SELECT)
and uses no denylisted side-effecting function or sensitive system table. This is layer 1 of 3; the execution layer
adds a read-only transaction on a read-only session, and the DB user should itself have SELECT-only grants.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.tokens import TokenType

MAX_SQL_CHARS = 20_000
DIALECTS = {"postgresql": "postgres", "mysql": "mysql", "mssql": "tsql"}

_WRITE_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Merge, exp.TruncateTable,
                exp.Grant, exp.Set, exp.Use, exp.Copy, exp.Command, exp.Transaction, exp.Commit, exp.Rollback)

# Functions with side effects, file/OS/network access, locks, or session/server control.
_DENY_FUNCS = {
    # PostgreSQL
    "pg_sleep", "pg_sleep_for", "pg_sleep_until", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_ls_logdir",
    "pg_ls_waldir", "pg_ls_tmpdir", "pg_ls_archive_statusdir", "pg_stat_file", "pg_terminate_backend",
    "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile", "pg_notify", "pg_logical_emit_message",
    "pg_create_restore_point", "pg_switch_wal", "pg_promote", "pg_backup_start", "pg_backup_stop", "set_config",
    "nextval", "setval", "currval", "lastval", "lo_import", "lo_export", "lo_create", "lo_unlink", "lo_put", "lo_get",
    "lo_from_bytea", "query_to_xml", "query_to_xml_and_xmlschema", "table_to_xml", "database_to_xml", "cursor_to_xml",
    "dblink", "dblink_exec", "dblink_connect", "dblink_send_query", "dblink_open", "dblink_fetch",
    "pg_advisory_lock", "pg_advisory_xact_lock", "pg_try_advisory_lock", "pg_try_advisory_xact_lock",
    "pg_advisory_lock_shared", "pg_advisory_xact_lock_shared", "pg_replication_slot_advance",
    "pg_create_logical_replication_slot", "pg_create_physical_replication_slot", "pg_drop_replication_slot",
    # MySQL
    "sleep", "benchmark", "load_file", "get_lock", "release_lock", "release_all_locks", "is_free_lock", "is_used_lock",
    "master_pos_wait", "source_pos_wait", "sys_exec", "sys_eval", "kill",
    # SQL Server
    "openrowset", "openquery", "opendatasource", "xp_cmdshell", "fn_xe_file_target_read_file", "fn_trace_gettable",
    "fn_dblog", "fn_dump_dblog", "fn_get_audit_file", "fn_xe_file_target_read_file",
}
_DENY_PREFIXES = ("dblink_", "pg_advisory_", "lo_", "xp_", "sp_oa")

# Tables that expose credentials, server files or cluster internals.
_DENY_TABLES = {"pg_authid", "pg_shadow", "pg_user_mapping", "pg_user_mappings", "pg_largeobject", "pg_hba_file_rules",
                "pg_ident_file_mappings", "pg_file_settings", "pg_stat_ssl", "pg_stat_gssapi", "pg_foreign_server",
                # SQL Server: logins, credentials and linked-server secrets
                "sql_logins", "syslogins", "sysxlogins", "server_principals", "credentials", "linked_logins",
                "database_scoped_credentials", "master_key_passwords"}
_DENY_SCHEMAS_MYSQL = {"mysql"}


@dataclass
class Issue:
    code: str
    message: str


@dataclass
class Validation:
    ok: bool
    parsed: bool = False
    kind: str | None = None
    errors: list[Issue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)

    @property
    def messages(self) -> list[str]:
        return [e.message for e in self.errors] + self.warnings


def _reject(v: Validation, code: str, message: str) -> None:
    if all(e.code != code or e.message != message for e in v.errors):
        v.errors.append(Issue(code, message))


def _func_name(n: exp.Func) -> str:
    return (n.name if isinstance(n, exp.Anonymous) else n.sql_name()).lower()


def _denied(name: str) -> bool:
    n = name.lower()
    return n in _DENY_FUNCS or n.startswith(_DENY_PREFIXES)


def validate(sql: str, engine: str, known: set[tuple[str, str]] | None = None, default_schema: str | None = None,
             advise: bool = True) -> Validation:
    """`known` = {(schema, table)} of the cached schema (case-insensitive); unknown tables only warn."""
    v = Validation(ok=False)
    text = (sql or "").strip()
    if not text:
        _reject(v, "EMPTY", "The query is empty.")
        return v
    if len(text) > MAX_SQL_CHARS:
        _reject(v, "TOO_LONG", f"The query is longer than {MAX_SQL_CHARS:,} characters.")
        return v
    dialect = DIALECTS.get(engine)
    if dialect is None:
        _reject(v, "UNSUPPORTED_ENGINE", "Unsupported database engine.")
        return v
    if engine == "mysql" and ("/*!" in text or "/*M!" in text):
        # MySQL/MariaDB EXECUTE the body of these "comments"; a parser treats them as comments, so they could hide code.
        _reject(v, "UNSAFE_COMMENT", "Executable comments (/*! ... */) are not allowed.")
        return v
    try:
        stmts = [s for s in sqlglot.parse(text, read=dialect) if s is not None and not isinstance(s, exp.Semicolon)]  # `;` + trailing comment parses as a Semicolon node
        tokens = sqlglot.tokenize(text, read=dialect)
    except SqlglotError:
        _reject(v, "PARSE_ERROR", "The SQL could not be parsed. Check the syntax (only plain SELECT queries are supported).")
        return v
    except RecursionError:
        _reject(v, "PARSE_ERROR", "The query is too deeply nested.")
        return v
    if not stmts:
        _reject(v, "EMPTY", "The query is empty.")
        return v
    v.parsed = True
    if len(stmts) > 1:
        _reject(v, "MULTIPLE_STATEMENTS", "Only a single statement can be run at a time.")
        return v
    stmt = stmts[0]

    if not isinstance(stmt, (exp.Select, exp.Union, exp.Subquery)):
        kind = type(stmt).__name__.upper()
        _reject(v, "NOT_READ_ONLY", f"This is not a read-only query ({kind} statements are not allowed); only SELECT is supported.")
        return v
    v.kind = "select"
    for node in stmt.find_all(*_WRITE_NODES):
        _reject(v, "NOT_READ_ONLY", f"This is not a read-only query ({type(node).__name__.upper()} is not allowed).")
    if any(s.args.get("into") for s in stmt.find_all(exp.Select)):
        _reject(v, "NOT_READ_ONLY", "This is not a read-only query (SELECT ... INTO is not allowed).")
    if stmt.find(exp.Lock) is not None:
        _reject(v, "LOCKING_READ", "Row-locking reads (FOR UPDATE / FOR SHARE) are not allowed.")

    for fn in stmt.find_all(exp.Func):
        if _denied(_func_name(fn)):
            _reject(v, "FORBIDDEN_FUNCTION", f"The function {_func_name(fn)}() is not allowed.")
    # Backstop for any syntax position the tree walk might miss: a denylisted name used as a call.
    for tok, nxt in zip(tokens, tokens[1:] + [None]):
        if nxt is not None and nxt.token_type == TokenType.L_PAREN and _denied(tok.text):
            _reject(v, "FORBIDDEN_FUNCTION", f"The function {tok.text.lower()}() is not allowed.")

    ctes = {c.alias_or_name.lower() for c in stmt.find_all(exp.CTE)}
    lowered = {(s.lower(), t.lower()) for s, t in known} if known is not None else None
    by_table: dict[str, set[str]] = {}
    for s, t in lowered or ():
        by_table.setdefault(t, set()).add(s)
    names: set[str] = set()
    for tbl in stmt.find_all(exp.Table):
        name, schema = tbl.name.lower(), (tbl.db or "").lower()
        if not name:
            continue
        if not schema and name in ctes:
            continue
        label = f"{tbl.db}.{tbl.name}" if tbl.db else tbl.name
        names.add(label)
        if name in _DENY_TABLES or (engine == "mysql" and schema in _DENY_SCHEMAS_MYSQL):
            _reject(v, "FORBIDDEN_TABLE", f"Access to {label} is not allowed.")
        if engine == "mssql" and (tbl.catalog or ""):  # db.schema.table can reach other databases (e.g. master)
            _reject(v, "FORBIDDEN_TABLE", f"Cross-database reference {tbl.catalog}.{label} is not allowed.")
        if lowered is not None:
            ok = (schema, name) in lowered if schema else name in by_table
            if not ok and not schema and default_schema:
                ok = (default_schema.lower(), name) in lowered
            if not ok and not (schema in ("pg_catalog", "information_schema", "performance_schema", "sys")):
                v.warnings.append(f"Table '{label}' was not found in the database schema.")
    v.tables = sorted(names)

    if not v.errors and advise:
        if isinstance(stmt, exp.Select) and stmt.args.get("limit") is None and not stmt.args.get("group"):
            v.warnings.append("The query has no " + ("TOP" if engine == "mssql" else "LIMIT") + "; results are capped to the connection's row limit.")
        if stmt.find(exp.Join) is not None and any(
                j.args.get("kind") == "CROSS" or (not j.args.get("on") and not j.args.get("using") and not j.args.get("kind")
                                                  and j.args.get("side") is None and j.args.get("method") is None
                                                  and not j.args.get("global"))
                for j in stmt.find_all(exp.Join)):
            v.warnings.append("A join without a join condition can produce a very large number of rows.")
    v.ok = not v.errors
    return v
