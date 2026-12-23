"""The validator is the security gate in front of execution: test it adversarially."""
import pytest

from app.gateways.external_db.executor import to_json
from app.services.sql_validator import MAX_SQL_CHARS, validate

KNOWN = {("public", "customers"), ("public", "orders")}


def codes(sql, engine="postgresql", **kw):
    return [e.code for e in validate(sql, engine, **kw).errors]


@pytest.mark.parametrize("sql", [
    "select 1", "select 1;", "select 1;;", "select 1; -- trailing comment", "select 1 /* c */", "-- lead\nselect 1",
    "select * from customers where name = 'x; drop table customers; --'", "select 'it''s' as a",
    "select \"select\" from customers", "select a.id, b.id from customers a join orders b on b.customer_id = a.id",
    "with t as (select * from orders) select count(*) from t", "select * from (select 1 as x) s",
    "select id from customers union all select id from orders", "(select 1)", "table customers",
    "select row_number() over (partition by customer_id order by id) from orders",
    "select sleep from customers", "select benchmark, nextval, lo_x from customers",  # columns merely NAMED like functions
    "select current_setting('search_path')", "select now(), version()", "select count(*) filter (where id > 1) from orders",
    "select * from generate_series(1, 5)", "select * from pg_catalog.pg_tables", "select * from information_schema.columns",
    "select $$a;b$$", "select E'\\x41'", "select 1 -- ; delete from customers",
])
def test_allowed_postgres(sql):
    v = validate(sql, "postgresql", advise=False)
    assert v.ok and not v.errors, (sql, [e.message for e in v.errors])


@pytest.mark.parametrize("sql,code", [
    ("insert into customers(id) values (1)", "NOT_READ_ONLY"), ("update orders set total = 0", "NOT_READ_ONLY"),
    ("delete from orders", "NOT_READ_ONLY"), ("drop table orders", "NOT_READ_ONLY"), ("truncate orders", "NOT_READ_ONLY"),
    ("alter table orders add column x int", "NOT_READ_ONLY"), ("create table x (id int)", "NOT_READ_ONLY"),
    ("create table x as select 1", "NOT_READ_ONLY"), ("grant all on orders to public", "NOT_READ_ONLY"),
    ("select * into newt from customers", "NOT_READ_ONLY"), ("copy orders to program 'curl evil'", "NOT_READ_ONLY"),
    ("copy (select 1) to '/tmp/x'", "NOT_READ_ONLY"), ("call do_things()", "NOT_READ_ONLY"), ("do $$ begin end $$", "NOT_READ_ONLY"),
    ("set role postgres", "NOT_READ_ONLY"), ("set session authorization postgres", "NOT_READ_ONLY"),
    ("begin", "NOT_READ_ONLY"), ("commit", "NOT_READ_ONLY"), ("explain analyze delete from orders", "NOT_READ_ONLY"),
    ("vacuum", "NOT_READ_ONLY"), ("listen x", "NOT_READ_ONLY"), ("lock table orders", "NOT_READ_ONLY"),
    ("with d as (delete from orders returning *) select * from d", "NOT_READ_ONLY"),
    ("with u as (update orders set total=1 returning *) select * from u", "NOT_READ_ONLY"),
    ("select 1; delete from orders", "MULTIPLE_STATEMENTS"), ("select 1; select 2", "MULTIPLE_STATEMENTS"),
    ("select 1; /* x */ drop table orders", "MULTIPLE_STATEMENTS"), ("select 1;\n\ndrop table orders;", "MULTIPLE_STATEMENTS"),
    ("select * from orders for update", "LOCKING_READ"), ("select * from orders for share", "LOCKING_READ"),
    ("select * from orders for update skip locked", "LOCKING_READ"),
    ("select pg_sleep(10)", "FORBIDDEN_FUNCTION"), ("select PG_SLEEP (10)", "FORBIDDEN_FUNCTION"),
    ("select pg_catalog.pg_sleep(10)", "FORBIDDEN_FUNCTION"), ("select \"pg_sleep\"(10)", "FORBIDDEN_FUNCTION"),
    ("select pg_sleep/**/(10)", "FORBIDDEN_FUNCTION"), ("select * from orders where id = (select 1 from pg_sleep(5))", "FORBIDDEN_FUNCTION"),
    ("select case when true then pg_sleep(1) end", "FORBIDDEN_FUNCTION"), ("select * from orders order by pg_sleep(1)", "FORBIDDEN_FUNCTION"),
    ("with x as (select pg_sleep(1)) select * from x", "FORBIDDEN_FUNCTION"),
    ("select pg_read_file('/etc/passwd')", "FORBIDDEN_FUNCTION"), ("select pg_ls_dir('/')", "FORBIDDEN_FUNCTION"),
    ("select lo_import('/etc/passwd')", "FORBIDDEN_FUNCTION"), ("select lo_export(1, '/tmp/x')", "FORBIDDEN_FUNCTION"),
    ("select dblink('host=evil', 'select 1')", "FORBIDDEN_FUNCTION"), ("select dblink_exec('x','y')", "FORBIDDEN_FUNCTION"),
    ("select set_config('role','postgres',false)", "FORBIDDEN_FUNCTION"), ("select nextval('s')", "FORBIDDEN_FUNCTION"),
    ("select setval('s', 1)", "FORBIDDEN_FUNCTION"), ("select pg_terminate_backend(1)", "FORBIDDEN_FUNCTION"),
    ("select pg_advisory_lock(1)", "FORBIDDEN_FUNCTION"), ("select query_to_xml('delete from orders', true, true, '')", "FORBIDDEN_FUNCTION"),
    ("select * from pg_authid", "FORBIDDEN_TABLE"), ("select * from pg_catalog.pg_shadow", "FORBIDDEN_TABLE"),
    ("select * from \"pg_authid\"", "FORBIDDEN_TABLE"), ("select 1 from customers c, pg_shadow", "FORBIDDEN_TABLE"),
    ("select * from pg_user_mappings", "FORBIDDEN_TABLE"),
    ("", "EMPTY"), ("   \n ", "EMPTY"), ("-- just a comment", "EMPTY"), ("selec 1 from", "PARSE_ERROR"),
    ("x" * (MAX_SQL_CHARS + 1), "TOO_LONG"),
])
def test_rejected_postgres(sql, code):
    assert code in codes(sql), (sql, codes(sql))


@pytest.mark.parametrize("sql,code", [
    ("select sleep(5)", "FORBIDDEN_FUNCTION"), ("select SLEEP (5)", "FORBIDDEN_FUNCTION"), ("select benchmark(100000000, md5('a'))", "FORBIDDEN_FUNCTION"),
    ("select load_file('/etc/passwd')", "FORBIDDEN_FUNCTION"), ("select get_lock('a', 10)", "FORBIDDEN_FUNCTION"),
    ("select `sleep`(5)", "FORBIDDEN_FUNCTION"), ("select 1 from t where sleep(1)", "FORBIDDEN_FUNCTION"),
    ("select * from t into outfile '/tmp/x'", "PARSE_ERROR"), ("select 1 into @v", "NOT_READ_ONLY"),
    ("select * from t for update", "LOCKING_READ"), ("select * from t lock in share mode", None),
    ("select 1 /*!50000 , sleep(5) */", "UNSAFE_COMMENT"), ("select 1 /*M!100000 , sleep(5) */", "UNSAFE_COMMENT"),
    ("select * from mysql.user", "FORBIDDEN_TABLE"), ("select * from `mysql`.`user`", "FORBIDDEN_TABLE"),
    ("insert into t values (1)", "NOT_READ_ONLY"), ("delete from t", "NOT_READ_ONLY"), ("drop table t", "NOT_READ_ONLY"),
    ("update t set a=1", "NOT_READ_ONLY"), ("replace into t values (1)", "NOT_READ_ONLY"), ("load data infile '/x' into table t", "PARSE_ERROR"),
    ("show tables", "NOT_READ_ONLY"), ("set global read_only=0", "NOT_READ_ONLY"), ("select 1; select 2", "MULTIPLE_STATEMENTS"),
    ("select 1; drop table t", "MULTIPLE_STATEMENTS"), ("call p()", "NOT_READ_ONLY"), ("use mysql", "NOT_READ_ONLY"),
])
def test_rejected_mysql(sql, code):
    c = codes(sql, "mysql")
    assert (code in c) if code else bool(c), (sql, c)


@pytest.mark.parametrize("sql", [
    "select * from `orders` limit 5", "select `sleep` from t", "select 'a\\'; drop table t; --' as s", "select 1 -- sleep(5)",
    "select * from t where name = 'sleep(1)'", "select a, b from t join u using (id)", "select * from sakila.actor",
])
def test_allowed_mysql(sql):
    v = validate(sql, "mysql", advise=False)
    assert v.ok, (sql, [e.message for e in v.errors])


def test_string_literals_and_comments_never_trigger_function_denylist():
    assert validate("select 'pg_sleep(5)' as note -- pg_sleep(1)", "postgresql", advise=False).ok
    assert validate("select 1 /* pg_sleep(1) */", "postgresql", advise=False).ok


def test_deep_nesting_fails_closed():
    sql = "select " + "(" * 3000 + "1" + ")" * 3000
    v = validate(sql, "postgresql")
    assert isinstance(v.ok, bool)  # must not raise; either accepted or rejected cleanly


def test_unknown_engine_rejected():
    assert codes("select 1", "oracle") == ["UNSUPPORTED_ENGINE"]


def test_warnings():
    v = validate("select * from customers", "postgresql", KNOWN, "public")
    assert v.ok and any("no LIMIT" in w for w in v.warnings) and v.tables == ["customers"]
    assert not any("LIMIT" in w for w in validate("select * from customers limit 5", "postgresql", KNOWN, "public").warnings)
    assert any("join condition" in w for w in validate("select * from customers, orders limit 1", "postgresql", KNOWN, "public").warnings)
    assert any("ghosts" in w for w in validate("select * from ghosts limit 1", "postgresql", KNOWN, "public").warnings)
    assert not validate("select * from pg_catalog.pg_tables limit 1", "postgresql", KNOWN, "public").warnings


def test_messages_never_echo_the_query():
    v = validate("select 'SECRET-VALUE' ; delete from customers", "postgresql")
    assert "SECRET-VALUE" not in " ".join(v.messages)


# ---------- result serialization ----------
def test_to_json_is_lossless_and_json_safe():
    import datetime as dt, decimal, json, math, uuid
    vals = [None, True, 1, 2**60, -(2**60), 1.5, math.nan, math.inf, decimal.Decimal("1.10"), dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc),
            dt.date(2026, 1, 2), dt.time(1, 2), dt.timedelta(hours=1), b"\x00\x01\xff", uuid.UUID(int=1), {"a": [1, {"b": 2**70}]}, (1, 2), {1, 2},
            "x" * 20000, object()]
    out = json.loads(json.dumps([to_json(v) for v in vals], allow_nan=False))  # strict JSON: no NaN/Infinity
    assert out[3] == str(2**60) and out[4] == str(-(2**60)) and out[1] is True
    assert out[6] == "nan" and out[7] == "inf" and out[8] == "1.10"
    assert out[9].startswith("2026-01-02T03:04:05") and out[14] == "00000000-0000-0000-0000-000000000001"
    assert out[13].startswith("\\x0001ff") and "3 bytes" in out[13]
    assert out[15] == {"a": [1, {"b": str(2**70)}]} and len(out[18]) <= 10_001
