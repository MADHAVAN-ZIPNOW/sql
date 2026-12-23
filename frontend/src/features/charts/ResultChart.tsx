import { useState } from 'react'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Line, LineChart, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Button } from '@/components/ui/button'
import type { ChartConfig, ChartType } from '@/features/content/api'
import { formatCell } from '@/features/query/api'
import { buildSeries, formatNumber, headline, pieSlices, problem, type ChartInput } from './chartData'

const color = (i: number) => `var(--series-${(i % 8) + 1})`
const AXIS = { fill: 'var(--muted-foreground)', fontSize: 12 }

function Swatch({ c }: { c: string }) { return <span aria-hidden className="inline-block h-2.5 w-2.5 shrink-0 rounded-[3px]" style={{ background: c }} /> }

function Legend({ items }: { items: { name: string; color: string; note?: string }[] }) {
  return (
    <ul aria-label="Legend" className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-foreground">
      {items.map((it) => <li key={it.name} className="flex items-center gap-1.5"><Swatch c={it.color} />{it.name}{it.note && <span className="text-muted-foreground">{it.note}</span>}</li>)}
    </ul>
  )
}

interface TipProps { active?: boolean; label?: string | number; payload?: { dataKey?: string | number; value?: unknown; name?: string; color?: string; payload?: { name?: string; pct?: number } }[]; names?: Record<string, string> }
function Tip({ active, label, payload, names }: TipProps) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-md border bg-card px-3 py-2 text-xs shadow-md">
      {label !== undefined && <div className="mb-1 font-medium text-foreground">{String(label)}</div>}
      {payload.map((p, i) => (
        <div key={i} className="flex items-center gap-2 text-foreground">
          <Swatch c={p.color ?? color(i)} />
          <span className="text-muted-foreground">{names?.[String(p.dataKey)] ?? p.payload?.name ?? p.name}</span>
          <span className="ml-auto pl-4 font-mono">{formatNumber(typeof p.value === 'number' ? p.value : null)}{p.payload?.pct !== undefined ? ` (${(p.payload.pct * 100).toFixed(1)}%)` : ''}</span>
        </div>
      ))}
    </div>
  )
}

export function DataTable({ input, limit = 100 }: { input: ChartInput; limit?: number }) {
  return (
    <div className="max-h-72 overflow-auto rounded-md border">
      <table className="w-full text-left text-xs">
        <thead className="sticky top-0 bg-muted"><tr>{input.columns.map((c, i) => <th key={i} className="whitespace-nowrap px-2 py-1.5 font-medium">{c.name}</th>)}</tr></thead>
        <tbody>{input.rows.slice(0, limit).map((r, i) => <tr key={i} className="border-t">{r.map((c, j) => <td key={j} className={'max-w-[16rem] truncate px-2 py-1 font-mono' + (c === null ? ' italic text-muted-foreground' : '')}>{formatCell(c)}</td>)}</tr>)}</tbody>
      </table>
      {input.rows.length > limit && <p className="border-t px-2 py-1 text-xs text-muted-foreground">Showing the first {limit} of {input.rows.length} rows.</p>}
    </div>
  )
}

export interface ResultChartProps { input: ChartInput; type: ChartType; config: ChartConfig; height?: number; title?: string }

export function ResultChart({ input, type, config, height = 280, title }: ResultChartProps) {
  const [asTable, setAsTable] = useState(false)
  const why = problem(type, input, config)
  if (type === 'table') return <DataTable input={input} />
  if (why) return <p role="status" className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">{why}</p>

  if (type === 'number') {
    const h = headline(input, config)
    return (
      <div role="group" aria-label={title ?? 'Single value'} className="py-2">
        <div className="text-4xl font-semibold tracking-tight text-foreground" data-testid="headline">{formatNumber(h?.value ?? null)}</div>
        <div className="mt-1 text-sm text-muted-foreground">{h?.name}</div>
        {input.rows.length > 1 && <p className="mt-1 text-xs text-muted-foreground">Showing the first row of {input.rows.length}.</p>}
      </div>
    )
  }

  const s = buildSeries(input, config)
  const pie = type === 'pie' ? pieSlices(input, config) : null
  const names = s.keys.map((k) => s.names[k]!)
  const summary = pie ? `Donut chart of ${config.y[0]} by ${config.x ?? 'row'}` : `${type} chart of ${names.join(', ')} by ${config.x}`
  const legend = pie ? pie.slices.map((sl, i) => ({ name: sl.name, color: sl.other ? 'var(--series-other)' : color(i), note: ` ${formatNumber(sl.value, true)} · ${(sl.pct * 100).toFixed(1)}%` }))
    : s.keys.length >= 2 ? s.keys.map((k, i) => ({ name: s.names[k]!, color: color(i) })) : []

  return (
    <figure className="space-y-2">
      {title && <figcaption className="sr-only">{title}</figcaption>}
      {asTable ? <DataTable input={input} /> : (
        <div role="img" aria-label={summary} style={{ height }}>
          <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 640, height }}>
            {pie ? (
              <PieChart>
                <Tooltip content={<Tip />} />
                <Pie data={pie.slices} dataKey="value" nameKey="name" innerRadius="55%" outerRadius="85%" stroke="var(--card)" strokeWidth={2} isAnimationActive={false}>
                  {pie.slices.map((sl, i) => <Cell key={sl.name} fill={sl.other ? 'var(--series-other)' : color(i)} />)}
                </Pie>
              </PieChart>
            ) : type === 'bar' ? (
              <BarChart data={s.data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barGap={2}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="x" tickLine={false} axisLine={{ stroke: 'var(--border)' }} tick={AXIS} minTickGap={16} />
                <YAxis tickLine={false} axisLine={false} tick={AXIS} width={52} tickFormatter={(v: number) => formatNumber(v, true)} />
                <Tooltip content={<Tip names={s.names} />} cursor={{ fill: 'var(--muted)', opacity: 0.5 }} />
                {s.keys.map((k, i) => (
                  <Bar key={k} dataKey={k} fill={color(i)} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false}
                    stackId={config.stacked ? 'a' : undefined} stroke={config.stacked ? 'var(--card)' : undefined} strokeWidth={config.stacked ? 2 : 0} />
                ))}
              </BarChart>
            ) : type === 'line' ? (
              <LineChart data={s.data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="x" tickLine={false} axisLine={{ stroke: 'var(--border)' }} tick={AXIS} minTickGap={24} />
                <YAxis tickLine={false} axisLine={false} tick={AXIS} width={52} tickFormatter={(v: number) => formatNumber(v, true)} />
                <Tooltip content={<Tip names={s.names} />} cursor={{ stroke: 'var(--border)' }} />
                {s.keys.map((k, i) => (
                  <Line key={k} type="monotone" dataKey={k} stroke={color(i)} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" isAnimationActive={false}
                    dot={s.data.length <= 24 ? { r: 4, fill: color(i), stroke: 'var(--card)', strokeWidth: 2 } : false} activeDot={{ r: 5, fill: color(i), stroke: 'var(--card)', strokeWidth: 2 }} />
                ))}
              </LineChart>
            ) : (
              <AreaChart data={s.data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="x" tickLine={false} axisLine={{ stroke: 'var(--border)' }} tick={AXIS} minTickGap={24} />
                <YAxis tickLine={false} axisLine={false} tick={AXIS} width={52} tickFormatter={(v: number) => formatNumber(v, true)} />
                <Tooltip content={<Tip names={s.names} />} cursor={{ stroke: 'var(--border)' }} />
                {s.keys.map((k, i) => (
                  <Area key={k} type="monotone" dataKey={k} stroke={color(i)} strokeWidth={2} fill={color(i)} fillOpacity={0.1} isAnimationActive={false}
                    stackId={config.stacked ? 'a' : undefined} activeDot={{ r: 5, fill: color(i), stroke: 'var(--card)', strokeWidth: 2 }} />
                ))}
              </AreaChart>
            )}
          </ResponsiveContainer>
        </div>
      )}
      {!asTable && legend.length > 0 && <Legend items={legend} />}
      <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
        {s.clipped && !pie && <span role="status">Showing the first {s.data.length} of {s.total} rows.</span>}
        {pie && pie.skipped > 0 && <span role="status">{pie.skipped} zero, negative or non-numeric row{pie.skipped === 1 ? '' : 's'} not shown.</span>}
        <Button variant="ghost" size="sm" className="ml-auto h-7 px-2 text-xs" aria-pressed={asTable} onClick={() => setAsTable((v) => !v)}>{asTable ? 'View as chart' : 'View as table'}</Button>
      </div>
    </figure>
  )
}
