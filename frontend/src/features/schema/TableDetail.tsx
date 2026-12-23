import { ArrowRight, Eye, KeyRound, Link2, Table2 } from 'lucide-react'
import { Badge, Card } from '@/components/ui/misc'
import type { SchemaDoc, Table } from './api'
import { fkColumns, keyOf, relatedTables } from './helpers'

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section aria-label={title} className="space-y-2"><h3 className="text-sm font-medium text-muted-foreground">{title}</h3>{children}</section>
}

export function TableDetail({ doc, schema, table, onSelect }: { doc: SchemaDoc; schema: string; table: Table; onSelect: (key: string) => void }) {
  const fks = fkColumns(table)
  const { incoming, outgoing } = relatedTables(doc, schema, table.name)
  return (
    <div className="space-y-5">
      <header>
        <div className="flex items-center gap-2">
          {table.type === 'view' ? <Eye className="h-5 w-5 text-muted-foreground" /> : <Table2 className="h-5 w-5 text-muted-foreground" />}
          <h2 className="text-xl font-semibold">{schema}.{table.name}</h2>
          <Badge className="text-muted-foreground">{table.type}</Badge>
        </div>
        {table.comment && <p className="mt-1 text-sm text-muted-foreground">{table.comment}</p>}
        {table.row_estimate != null && table.row_estimate > 0 && <p className="text-xs text-muted-foreground">≈ {table.row_estimate.toLocaleString()} rows (estimate)</p>}
      </header>

      <Section title="Columns">
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-sm">
            <thead className="bg-muted text-left text-xs text-muted-foreground">
              <tr><th className="px-3 py-2">Column</th><th className="px-3 py-2">Type</th><th className="px-3 py-2">Nullable</th><th className="px-3 py-2">Default</th><th className="px-3 py-2">Keys</th></tr>
            </thead>
            <tbody>
              {table.columns.map((c) => (
                <tr key={c.name} className="border-t">
                  <td className="px-3 py-1.5 font-mono">{c.name}{c.comment && <div className="font-sans text-xs text-muted-foreground">{c.comment}</div>}</td>
                  <td className="px-3 py-1.5 font-mono text-xs">{c.type}</td>
                  <td className="px-3 py-1.5">{c.nullable ? 'yes' : 'no'}</td>
                  <td className="max-w-48 truncate px-3 py-1.5 font-mono text-xs text-muted-foreground" title={c.default ?? ''}>{c.default ?? '—'}</td>
                  <td className="space-x-1 px-3 py-1.5">
                    {c.is_primary_key && <Badge className="border-primary/40 text-primary"><KeyRound className="mr-1 h-3 w-3" />PK</Badge>}
                    {fks.has(c.name) && <Badge className="text-muted-foreground"><Link2 className="mr-1 h-3 w-3" />FK</Badge>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Relationships">
        {incoming.length === 0 && outgoing.length === 0 ? <p className="text-sm text-muted-foreground">No foreign keys reference or leave this table.</p> : (
          <div className="grid items-center gap-3 md:grid-cols-[1fr_auto_1fr]">
            <ul className="space-y-2" aria-label="Referenced by">
              {incoming.map((r) => (
                <li key={r.name + r.from_table}><button className="w-full cursor-pointer text-left" onClick={() => onSelect(keyOf(r.from_schema, r.from_table))}>
                  <Card className="p-2 text-sm hover:bg-muted"><div className="font-mono">{r.from_table}</div><div className="text-xs text-muted-foreground">{r.from_columns.join(', ')} →</div></Card></button></li>
              ))}
            </ul>
            <Card className="border-primary p-3 text-center font-mono text-sm">{table.name}</Card>
            <ul className="space-y-2" aria-label="References">
              {outgoing.map((r) => (
                <li key={r.name}><button className="w-full cursor-pointer text-left" onClick={() => onSelect(keyOf(r.to_schema, r.to_table))}>
                  <Card className="p-2 text-sm hover:bg-muted"><div className="flex items-center gap-1 font-mono"><ArrowRight className="h-3 w-3" />{r.to_table}</div><div className="text-xs text-muted-foreground">{r.from_columns.join(', ')} → {r.to_columns.join(', ')}</div></Card></button></li>
              ))}
            </ul>
          </div>
        )}
      </Section>

      {table.foreign_keys.length > 0 && (
        <Section title="Foreign keys">
          <ul className="space-y-1 text-sm">
            {table.foreign_keys.map((f) => (
              <li key={f.name} className="font-mono text-xs">{f.name}: ({f.columns.join(', ')}) → {f.ref_schema}.{f.ref_table}({f.ref_columns.join(', ')}) <span className="text-muted-foreground">ON DELETE {f.on_delete} · ON UPDATE {f.on_update}</span></li>
            ))}
          </ul>
        </Section>
      )}

      {table.indexes.length > 0 && (
        <Section title="Indexes">
          <ul className="space-y-1">
            {table.indexes.map((i) => (
              <li key={i.name} className="flex flex-wrap items-center gap-2 font-mono text-xs">{i.name} ({i.columns.join(', ')})
                {i.primary && <Badge>primary</Badge>}{i.unique && !i.primary && <Badge>unique</Badge>}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  )
}
