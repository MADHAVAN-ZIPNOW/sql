"""Schema discovery for customer databases (read-only catalog queries only).

Produces one normalized, engine-independent snapshot:
{engine, database, databases[], schemas[{name, tables[{name, type, comment, row_estimate, columns[], primary_key[],
 foreign_keys[], indexes[]}]}], relationships[], truncated}
"""
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

import aiomysql

# bandit B608 below is a false positive: the f-strings only interpolate the module constants above (no user input ever reaches these catalog queries).
MAX_TABLES = 3000  # hard cap so a huge catalog cannot exhaust memory or the browser
FK_ACTIONS = {"a": "NO ACTION", "r": "RESTRICT", "c": "CASCADE", "n": "SET NULL", "d": "SET DEFAULT"}
_PG_SYS = "n.nspname not in ('pg_catalog','information_schema') and n.nspname not like 'pg\\_toast%' and n.nspname not like 'pg\\_temp%'"

_PG_TABLES = f"""select n.nspname as schema, c.relname as name, c.relkind::text as kind,
  obj_description(c.oid,'pg_class') as comment, greatest(c.reltuples,0)::bigint as rows
  from pg_class c join pg_namespace n on n.oid=c.relnamespace
  where c.relkind in ('r','p','v','m','f') and {_PG_SYS} order by 1,2 limit {MAX_TABLES + 1}"""
_PG_COLUMNS = f"""select n.nspname as schema, c.relname as tbl, a.attnum as pos, a.attname as name,
  format_type(a.atttypid,a.atttypmod) as type, not a.attnotnull as nullable,
  pg_get_expr(d.adbin,d.adrelid) as def, col_description(c.oid,a.attnum) as comment
  from pg_attribute a join pg_class c on c.oid=a.attrelid join pg_namespace n on n.oid=c.relnamespace
  left join pg_attrdef d on d.adrelid=a.attrelid and d.adnum=a.attnum
  where a.attnum>0 and not a.attisdropped and c.relkind in ('r','p','v','m','f') and {_PG_SYS} order by 1,2,3"""
_PG_CONSTRAINTS = f"""select n.nspname as schema, c.relname as tbl, con.conname as name, con.contype::text as kind,
  (select array_agg(a.attname order by k.ord) from unnest(con.conkey) with ordinality k(attnum,ord)
     join pg_attribute a on a.attrelid=con.conrelid and a.attnum=k.attnum) as cols,
  rn.nspname as ref_schema, rc.relname as ref_table,
  (select array_agg(a.attname order by k.ord) from unnest(con.confkey) with ordinality k(attnum,ord)
     join pg_attribute a on a.attrelid=con.confrelid and a.attnum=k.attnum) as ref_cols,
  con.confupdtype::text as upd, con.confdeltype::text as del
  from pg_constraint con join pg_class c on c.oid=con.conrelid join pg_namespace n on n.oid=c.relnamespace
  left join pg_class rc on rc.oid=con.confrelid left join pg_namespace rn on rn.oid=rc.relnamespace
  where con.contype in ('p','f') and {_PG_SYS} order by 1,2,3"""
_PG_INDEXES = f"""select n.nspname as schema, c.relname as tbl, ic.relname as name, i.indisunique as is_unique,
  i.indisprimary as is_primary,
  (select array_agg(a.attname order by k.ord) from unnest(i.indkey::int2[]) with ordinality k(attnum,ord)
     join pg_attribute a on a.attrelid=i.indrelid and a.attnum=k.attnum where k.attnum>0) as cols
  from pg_index i join pg_class c on c.oid=i.indrelid join pg_class ic on ic.oid=i.indexrelid
  join pg_namespace n on n.oid=c.relnamespace where {_PG_SYS} order by 1,2,3"""


def _assemble(engine: str, database: str, databases: list[str], tables: list[dict], columns: list[dict],
              pks: dict, fks: list[dict], indexes: list[dict]) -> dict[str, Any]:
    truncated = len(tables) > MAX_TABLES
    tables = tables[:MAX_TABLES]
    by_key: dict[tuple[str, str], dict] = {}
    schemas: dict[str, list[dict]] = defaultdict(list)
    for t in tables:
        entry = {"name": t["name"], "type": "view" if t["kind"] in ("v", "m", "VIEW") else "table",
                 "comment": t.get("comment") or "", "row_estimate": t.get("rows"), "columns": [],
                 "primary_key": [], "foreign_keys": [], "indexes": []}
        by_key[(t["schema"], t["name"])] = entry
        schemas[t["schema"]].append(entry)
    for c in columns:
        e = by_key.get((c["schema"], c["tbl"]))
        if e is not None:
            e["columns"].append({"name": c["name"], "type": c["type"], "nullable": bool(c["nullable"]),
                                 "default": c.get("def"), "comment": c.get("comment") or "", "is_primary_key": False})
    for (schema, tbl), cols in pks.items():
        e = by_key.get((schema, tbl))
        if e is not None:
            e["primary_key"] = list(cols)
            for col in e["columns"]:
                col["is_primary_key"] = col["name"] in cols
    relationships = []
    for f in fks:
        e = by_key.get((f["schema"], f["tbl"]))
        if e is None:
            continue
        fk = {"name": f["name"], "columns": list(f["cols"]), "ref_schema": f["ref_schema"], "ref_table": f["ref_table"],
              "ref_columns": list(f["ref_cols"]), "on_update": f["upd"], "on_delete": f["del"]}
        e["foreign_keys"].append(fk)
        relationships.append({"name": f["name"], "from_schema": f["schema"], "from_table": f["tbl"], "from_columns": fk["columns"],
                              "to_schema": f["ref_schema"], "to_table": f["ref_table"], "to_columns": fk["ref_columns"]})
    for i in indexes:
        e = by_key.get((i["schema"], i["tbl"]))
        if e is not None and i["cols"]:
            e["indexes"].append({"name": i["name"], "columns": list(i["cols"]), "unique": bool(i["is_unique"]),
                                 "primary": bool(i["is_primary"])})
    return {"engine": engine, "database": database, "databases": databases, "truncated": truncated,
            "schemas": [{"name": n, "tables": ts} for n, ts in sorted(schemas.items())], "relationships": relationships}


async def _pg(pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        async with conn.transaction(readonly=True):
            database = await conn.fetchval("select current_database()")
            databases = [r[0] for r in await conn.fetch("select datname from pg_database where not datistemplate order by 1")]
            tables = [dict(r) for r in await conn.fetch(_PG_TABLES)]
            columns = [dict(r) for r in await conn.fetch(_PG_COLUMNS)]
            cons = [dict(r) for r in await conn.fetch(_PG_CONSTRAINTS)]
            idx = [dict(r) for r in await conn.fetch(_PG_INDEXES)]
    pks = {(c["schema"], c["tbl"]): c["cols"] for c in cons if c["kind"] == "p"}
    fks = [{**c, "upd": FK_ACTIONS.get(c["upd"], c["upd"]), "del": FK_ACTIONS.get(c["del"], c["del"])}
           for c in cons if c["kind"] == "f"]
    return _assemble("postgresql", database, databases, tables, columns, pks, fks, idx)


async def _my(pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("select database() as db")
            database = (await cur.fetchone())["db"]
            await cur.execute("show databases")
            databases = sorted(next(iter(r.values())) for r in await cur.fetchall())
            q = lambda sql: cur.execute(sql, (database,))  # noqa: E731
            await q("select table_name as name, table_type as kind, table_comment as comment, table_rows as `rows` "
                    f"from information_schema.tables where table_schema=%s order by 1 limit {MAX_TABLES + 1}")
            tables = [{**r, "schema": database} for r in await cur.fetchall()]
            await q("select table_name as tbl, ordinal_position as pos, column_name as name, column_type as type, "
                    "is_nullable='YES' as nullable, column_default as def, column_comment as comment "
                    "from information_schema.columns where table_schema=%s order by table_name, ordinal_position")
            columns = [{**r, "schema": database} for r in await cur.fetchall()]
            await q("select table_name as tbl, index_name as name, non_unique as non_unique, column_name as col, seq_in_index as seq "
                    "from information_schema.statistics where table_schema=%s order by table_name, index_name, seq_in_index")
            stats = await cur.fetchall()
            await q("select k.table_name as tbl, k.constraint_name as name, k.column_name as col, k.ordinal_position as seq, "
                    "k.referenced_table_schema as ref_schema, k.referenced_table_name as ref_table, "
                    "k.referenced_column_name as ref_col, r.update_rule as upd, r.delete_rule as del "
                    "from information_schema.key_column_usage k join information_schema.referential_constraints r "
                    "on r.constraint_schema=k.constraint_schema and r.constraint_name=k.constraint_name and r.table_name=k.table_name "
                    "where k.table_schema=%s and k.referenced_table_name is not null order by k.table_name, k.constraint_name, k.ordinal_position")
            fk_rows = await cur.fetchall()
    idx_map: dict[tuple, dict] = {}
    for s in stats:
        d = idx_map.setdefault((s["tbl"], s["name"]), {"schema": database, "tbl": s["tbl"], "name": s["name"],
                                                       "is_unique": not s["non_unique"], "is_primary": s["name"] == "PRIMARY", "cols": []})
        d["cols"].append(s["col"])
    pks = {(database, d["tbl"]): d["cols"] for d in idx_map.values() if d["is_primary"]}
    fk_map: dict[tuple, dict] = {}
    for r in fk_rows:
        d = fk_map.setdefault((r["tbl"], r["name"]), {"schema": database, "tbl": r["tbl"], "name": r["name"], "cols": [],
                                                      "ref_schema": r["ref_schema"], "ref_table": r["ref_table"], "ref_cols": [],
                                                      "upd": r["upd"], "del": r["del"]})
        d["cols"].append(r["col"])
        d["ref_cols"].append(r["ref_col"])
    return _assemble("mysql", database, databases, tables, columns, pks, list(fk_map.values()), list(idx_map.values()))


_MS_SYS = "s.name not in ('sys','INFORMATION_SCHEMA') and o.is_ms_shipped=0"
_MS_OBJ = ("from sys.objects o join sys.schemas s on s.schema_id=o.schema_id "
           "left join sys.extended_properties ep on ep.major_id=o.object_id and ep.minor_id=0 and ep.class=1 and ep.name='MS_Description'")
_MS_TABLES = (f"select top {MAX_TABLES + 1} s.name as [schema], o.name as name, case when o.type='V' then 'VIEW' else 'BASE TABLE' end as kind, "
              "cast(ep.value as nvarchar(4000)) as comment, "
              "(select sum(p.rows) from sys.partitions p where p.object_id=o.object_id and p.index_id in (0,1)) as [rows] "
              f"{_MS_OBJ} where o.type in ('U','V') and {_MS_SYS} order by 1,2")
_MS_COLUMNS = ("select s.name as [schema], o.name as tbl, c.column_id as pos, c.name as name, "
               "case when ty.name in ('varchar','nvarchar','char','nchar','varbinary','binary') then ty.name+'('+case when c.max_length=-1 then 'max' "
               "else cast(case when ty.name in ('nvarchar','nchar') then c.max_length/2 else c.max_length end as varchar(10)) end+')' "
               "when ty.name in ('decimal','numeric') then ty.name+'('+cast(c.precision as varchar(5))+','+cast(c.scale as varchar(5))+')' "
               "else ty.name end as type, c.is_nullable as nullable, dc.definition as def, cast(cep.value as nvarchar(4000)) as comment "
               "from sys.columns c join sys.objects o on o.object_id=c.object_id join sys.schemas s on s.schema_id=o.schema_id "
               "join sys.types ty on ty.user_type_id=c.user_type_id "
               "left join sys.default_constraints dc on dc.object_id=c.default_object_id "
               "left join sys.extended_properties cep on cep.major_id=c.object_id and cep.minor_id=c.column_id and cep.class=1 and cep.name='MS_Description' "
               f"where o.type in ('U','V') and {_MS_SYS} order by 1,2,3")
_MS_INDEXES = ("select s.name as [schema], o.name as tbl, i.name as name, i.is_unique as is_unique, i.is_primary_key as is_primary, "
               "c.name as col, ic.key_ordinal as seq "
               "from sys.indexes i join sys.objects o on o.object_id=i.object_id join sys.schemas s on s.schema_id=o.schema_id "
               "join sys.index_columns ic on ic.object_id=i.object_id and ic.index_id=i.index_id "
               "join sys.columns c on c.object_id=ic.object_id and c.column_id=ic.column_id "
               f"where o.type='U' and i.name is not null and ic.is_included_column=0 and ic.key_ordinal>0 and {_MS_SYS} order by 1,2,3,7")
_MS_FKS = ("select s.name as [schema], o.name as tbl, fk.name as name, pc.name as col, rs.name as ref_schema, ro.name as ref_table, "
           "rc.name as ref_col, fkc.constraint_column_id as seq, fk.update_referential_action_desc as upd, fk.delete_referential_action_desc as del "
           "from sys.foreign_keys fk join sys.objects o on o.object_id=fk.parent_object_id join sys.schemas s on s.schema_id=o.schema_id "
           "join sys.objects ro on ro.object_id=fk.referenced_object_id join sys.schemas rs on rs.schema_id=ro.schema_id "
           "join sys.foreign_key_columns fkc on fkc.constraint_object_id=fk.object_id "
           "join sys.columns pc on pc.object_id=fkc.parent_object_id and pc.column_id=fkc.parent_column_id "
           "join sys.columns rc on rc.object_id=fkc.referenced_object_id and rc.column_id=fkc.referenced_column_id "
           f"where {_MS_SYS} order by 1,2,3,8")


def _ms_rows(cur, sql: str) -> list[dict]:
    cur.execute(sql)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def _ms_sync(pool) -> dict[str, Any]:
    conn = pool.connect()
    try:
        cur = conn.cursor()
        cur.execute("select db_name()")
        database = cur.fetchone()[0]
        databases = [r["name"] for r in _ms_rows(cur, "select name from sys.databases order by 1")]
        tables = _ms_rows(cur, _MS_TABLES)
        columns = _ms_rows(cur, _MS_COLUMNS)
        stats = _ms_rows(cur, _MS_INDEXES)
        fk_rows = _ms_rows(cur, _MS_FKS)
        conn.rollback()
    finally:
        conn.close()
    idx_map: dict[tuple, dict] = {}
    for r in stats:
        d = idx_map.setdefault((r["schema"], r["tbl"], r["name"]), {"schema": r["schema"], "tbl": r["tbl"], "name": r["name"],
                                                                      "is_unique": bool(r["is_unique"]), "is_primary": bool(r["is_primary"]), "cols": []})
        d["cols"].append(r["col"])
    pks = {(d["schema"], d["tbl"]): d["cols"] for d in idx_map.values() if d["is_primary"]}
    fk_map: dict[tuple, dict] = {}
    for r in fk_rows:
        d = fk_map.setdefault((r["schema"], r["tbl"], r["name"]), {
            "schema": r["schema"], "tbl": r["tbl"], "name": r["name"], "cols": [], "ref_schema": r["ref_schema"],
            "ref_table": r["ref_table"], "ref_cols": [], "upd": str(r["upd"]).replace("_", " "), "del": str(r["del"]).replace("_", " ")})
        d["cols"].append(r["col"])
        d["ref_cols"].append(r["ref_col"])
    return _assemble("mssql", database, databases, tables, columns, pks, list(fk_map.values()), list(idx_map.values()))


async def _ms(pool) -> dict[str, Any]:
    async with pool.sem:
        return await asyncio.to_thread(_ms_sync, pool)


async def introspect(pool, engine: str, timeout: float = 30) -> dict[str, Any]:
    async with asyncio.timeout(timeout):
        return await {"postgresql": _pg, "mysql": _my, "mssql": _ms}[engine](pool)
