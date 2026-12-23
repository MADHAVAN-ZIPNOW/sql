import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { CheckCircle2, XCircle } from 'lucide-react'
import { useForm } from 'react-hook-form'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Field } from '@/features/auth/AuthLayout'
import { ApiError } from '@/lib/api'
import { testUnsaved, type ConnectionInput } from './api'
import { connectionSchema, DEFAULT_PORT, type ConnectionFormOutput, type ConnectionFormValues } from './schema'

export function ConnectionForm({ onSubmit, submitting, error }: {
  onSubmit: (v: ConnectionInput) => void; submitting: boolean; error: string | null
}) {
  const { register, handleSubmit, getValues, trigger, setValue, formState: { errors } } =
    useForm<ConnectionFormValues, unknown, ConnectionFormOutput>({
      resolver: zodResolver(connectionSchema),
      defaultValues: { engine: 'postgresql', port: 5432, ssl_mode: 'require' },
    })
  const test = useMutation({ mutationFn: testUnsaved })

  const runTest = async () => {
    if (!(await trigger(['engine', 'host', 'port', 'database_name', 'username', 'password', 'ssl_mode']))) return
    test.mutate(connectionSchema.parse({ ...getValues(), name: getValues('name') || 'test' }))
  }
  const r = test.data
  return (
    <form onSubmit={handleSubmit((v) => onSubmit(v))} noValidate className="space-y-3">
      <Field label="Connection name" id="name" error={errors.name?.message}><Input id="name" {...register('name')} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Engine" id="engine">
          <Select id="engine" {...register('engine', { onChange: (e) => setValue('port', DEFAULT_PORT[e.target.value as keyof typeof DEFAULT_PORT]) })}>
            <option value="postgresql">PostgreSQL</option><option value="mysql">MySQL</option><option value="mssql">SQL Server</option>
          </Select>
        </Field>
        <Field label="SSL mode" id="ssl_mode">
          <Select id="ssl_mode" {...register('ssl_mode')}>
            <option value="require">Require</option><option value="verify-full">Verify full</option><option value="disable">Disable</option>
          </Select>
        </Field>
      </div>
      <div className="grid grid-cols-3 gap-3">
        <div className="col-span-2"><Field label="Host" id="host" error={errors.host?.message}><Input id="host" {...register('host')} /></Field></div>
        <Field label="Port" id="port" error={errors.port?.message}><Input id="port" inputMode="numeric" {...register('port')} /></Field>
      </div>
      <Field label="Database" id="database_name" error={errors.database_name?.message}><Input id="database_name" {...register('database_name')} /></Field>
      <div className="grid grid-cols-2 gap-3">
        <Field label="Username" id="username" error={errors.username?.message}><Input id="username" autoComplete="off" {...register('username')} /></Field>
        <Field label="Password" id="password" error={errors.password?.message}><Input id="password" type="password" autoComplete="new-password" {...register('password')} /></Field>
      </div>
      <p className="text-xs text-muted-foreground">Use a read-only database user. Credentials are encrypted and never shown again.</p>
      {(r || test.error) && (
        <div role="status" className="rounded-md border p-3 text-sm">
          {test.error ? <span className="text-destructive">{test.error instanceof ApiError ? test.error.message : 'Test failed'}</span>
            : r?.ok ? <div className="space-y-1"><div className="flex items-center gap-2 text-success"><CheckCircle2 className="h-4 w-4" />Connected ({r.latency_ms} ms, v{r.server_version})</div>
                {r.warnings.map((w) => <p key={w} className="text-xs text-amber-500">{w}</p>)}</div>
              : <div className="flex items-center gap-2 text-destructive"><XCircle className="h-4 w-4" />{r?.message}</div>}
        </div>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        <Button type="button" variant="outline" loading={test.isPending} onClick={() => void runTest()}>Test connection</Button>
        <Button type="submit" loading={submitting}>Save connection</Button>
      </div>
    </form>
  )
}
