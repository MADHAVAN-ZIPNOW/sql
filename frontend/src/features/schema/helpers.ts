import type { Relationship, SchemaDoc, Table } from './api'

export interface TableRef { schema: string; table: Table }
export const keyOf = (schema: string, table: string) => `${schema}.${table}`

export function filterSchemas(doc: SchemaDoc, query: string): { name: string; tables: Table[] }[] {
  const q = query.trim().toLowerCase()
  if (!q) return doc.schemas
  return doc.schemas
    .map((s) => ({
      name: s.name,
      // match on table name, schema name, or any column name
      tables: s.tables.filter((t) => t.name.toLowerCase().includes(q) || s.name.toLowerCase().includes(q) || t.columns.some((c) => c.name.toLowerCase().includes(q))),
    }))
    .filter((s) => s.tables.length > 0)
}

export function findTable(doc: SchemaDoc, key: string | null): TableRef | null {
  if (!key) return null
  for (const s of doc.schemas) for (const t of s.tables) if (keyOf(s.name, t.name) === key) return { schema: s.name, table: t }
  return null
}

/** Tables this table points at (outgoing) and tables that point at it (incoming). Self references appear in both. */
export function relatedTables(doc: SchemaDoc, schema: string, table: string): { outgoing: Relationship[]; incoming: Relationship[] } {
  return {
    outgoing: doc.relationships.filter((r) => r.from_schema === schema && r.from_table === table),
    incoming: doc.relationships.filter((r) => r.to_schema === schema && r.to_table === table),
  }
}

export function countTables(doc: SchemaDoc): number {
  return doc.schemas.reduce((n, s) => n + s.tables.length, 0)
}

export function fkColumns(t: Table): Set<string> {
  return new Set(t.foreign_keys.flatMap((f) => f.columns))
}
