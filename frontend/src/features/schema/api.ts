import { api } from '@/lib/api'

export interface Column { name: string; type: string; nullable: boolean; default: string | null; comment: string; is_primary_key: boolean }
export interface ForeignKey { name: string; columns: string[]; ref_schema: string; ref_table: string; ref_columns: string[]; on_update: string; on_delete: string }
export interface IndexInfo { name: string; columns: string[]; unique: boolean; primary: boolean }
export interface Table {
  name: string; type: 'table' | 'view'; comment: string; row_estimate: number | null
  columns: Column[]; primary_key: string[]; foreign_keys: ForeignKey[]; indexes: IndexInfo[]
}
export interface Relationship {
  name: string; from_schema: string; from_table: string; from_columns: string[]
  to_schema: string; to_table: string; to_columns: string[]
}
export interface SchemaDoc {
  engine: 'postgresql' | 'mysql' | 'mssql'; database: string; databases: string[]; truncated: boolean
  schemas: { name: string; tables: Table[] }[]; relationships: Relationship[]
}
export interface SchemaSnapshot { connection_id: string; captured_at: string; content_hash: string; schema: SchemaDoc }

export const getSchema = (connectionId: string) => api<SchemaSnapshot>(`/connections/${connectionId}/schema`)
export const refreshSchema = (connectionId: string) => api<SchemaSnapshot>(`/connections/${connectionId}/schema/refresh`, { method: 'POST' })
