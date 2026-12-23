import { z } from 'zod'

export const connectionSchema = z.object({
  name: z.string().trim().min(1, 'Name is required').max(120),
  engine: z.enum(['postgresql', 'mysql', 'mssql']),
  host: z.string().trim().min(1, 'Host is required').regex(/^[A-Za-z0-9._:\-[\]]+$/, 'Host contains invalid characters'),
  port: z.coerce.number({ message: 'Port must be a number' }).int().min(1, 'Port must be 1-65535').max(65535, 'Port must be 1-65535'),
  database_name: z.string().trim().min(1, 'Database is required'),
  username: z.string().trim().min(1, 'Username is required'),
  password: z.string().min(1, 'Password is required').max(500),
  ssl_mode: z.enum(['disable', 'require', 'verify-full']),
})
export type ConnectionFormValues = z.input<typeof connectionSchema>
export type ConnectionFormOutput = z.output<typeof connectionSchema>
export const DEFAULT_PORT = { postgresql: 5432, mysql: 3306, mssql: 1433 } as const
