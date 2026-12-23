import { useQuery } from '@tanstack/react-query'
import { Database } from 'lucide-react'
import { Link } from 'react-router-dom'
import { EmptyState } from '@/components/shared/states'
import { Button } from '@/components/ui/button'
import { Badge, Card } from '@/components/ui/misc'
import { useAuth } from '@/features/auth/AuthContext'
import { listConnections } from '@/features/connections/api'

export default function DashboardPage() {
  const { me, can } = useAuth()
  const conns = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const org = me?.organizations.find((o) => o.id === me.active_organization_id)
  // Only real data is shown here. Query/usage metrics arrive with the stages that produce them (7-9).
  const facts = [
    { label: 'Organization', value: org?.name ?? '—' },
    { label: 'Your role', value: org?.role.replace('_', ' ') ?? '—' },
    { label: 'Email', value: me?.email_verified ? 'Verified' : 'Not verified' },
    { label: 'Two-factor auth', value: me?.mfa_enabled ? 'Enabled' : 'Off' },
  ]
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Welcome, {me?.full_name}</h1>
        <p className="text-sm text-muted-foreground">Here is your workspace at a glance.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {facts.map((f) => (
          <Card key={f.label} className="p-4">
            <div className="text-xs text-muted-foreground">{f.label}</div>
            <div className="mt-1 truncate text-lg font-medium capitalize">{f.value}</div>
          </Card>
        ))}
      </div>
      {conns.isLoading ? null : conns.data && conns.data.length > 0 ? (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-medium">Database connections</h2>
            <Button asChild variant="ghost" size="sm"><Link to="/connections">Manage</Link></Button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {conns.data.map((c) => (
              <Card key={c.id} className="flex items-center justify-between p-4">
                <div className="min-w-0">
                  <div className="truncate font-medium">{c.name}</div>
                  <div className="truncate text-xs text-muted-foreground">{c.engine} · {c.host}:{c.port}/{c.database_name}</div>
                </div>
                <Badge className="capitalize">{c.status}</Badge>
              </Card>
            ))}
          </div>
        </div>
      ) : (
        <EmptyState icon={<Database className="h-8 w-8" />} title="No database connections yet"
          description="Connect a PostgreSQL, MySQL or SQL Server database to start asking questions."
          action={can('connection:create') ? <Button asChild variant="outline" size="sm"><Link to="/connections">Go to connections</Link></Button> : <Badge>Ask an admin to add one</Badge>} />
      )}
    </div>
  )
}
