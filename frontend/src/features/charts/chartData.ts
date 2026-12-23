import type { ChartConfig, ChartType } from '@/features/content/api'

export interface ChartInput { columns: { name: string; type: string }[]; rows: unknown[][] }
export const MAX_SERIES = 6
export const MAX_PIE_SLICES = 6
export const MAX_POINTS = 200

const NUMERIC = /^[+-]?\d+(\.\d+)?([eE][+-]?\d+)?$/

/** Backend sends big ints / decimals as strings to keep precision; accept those, never guess at other text. */
export function toNumber(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'string' && NUMERIC.test(v.trim())) return Number(v)
  return null
}

export function numericColumns(input: ChartInput): number[] {
  const out: number[] = []
  input.columns.forEach((_, i) => {
    const vals = input.rows.map((r) => r[i]).filter((v) => v !== null && v !== undefined)
    if (vals.length > 0 && vals.every((v) => toNumber(v) !== null)) out.push(i)
  })
  return out
}

/** Sensible default: first non-numeric column is the category, every numeric column is a series. */
export function suggestConfig(input: ChartInput): ChartConfig {
  const nums = new Set(numericColumns(input))
  const xi = input.columns.findIndex((_, i) => !nums.has(i))
  // A lone numeric column (e.g. SELECT count(*)) has no category: plot it as the value, not the axis.
  const x = xi >= 0 ? xi : input.columns.length > 1 ? 0 : -1
  const y = [...nums].filter((i) => i !== x).slice(0, MAX_SERIES)
  return { x: input.columns[x]?.name ?? null, y: y.map((i) => input.columns[i]!.name), stacked: false }
}

export function suggestType(input: ChartInput, cfg: ChartConfig): ChartType {
  if (input.rows.length === 1 && cfg.y.length >= 1) return 'number'
  if (cfg.y.length === 0) return 'table'
  const x = input.columns.findIndex((c) => c.name === cfg.x)
  const sample = x >= 0 ? String(input.rows[0]?.[x] ?? '') : ''
  if (/^\d{4}-\d{2}(-\d{2})?([T ]|$)/.test(sample) || /date|time/i.test(input.columns[x]?.type ?? '')) return 'line'
  return 'bar'
}

const indexOf = (input: ChartInput, name: string | null) => (name === null ? -1 : input.columns.findIndex((c) => c.name === name))

export function label(v: unknown): string {
  if (v === null || v === undefined) return '(none)'
  const s = typeof v === 'object' ? JSON.stringify(v) : String(v)
  return s.replace(/T00:00:00(\.0+)?(Z|[+-]00:?00)?$/, '')
}

export interface Series { data: Record<string, unknown>[]; keys: string[]; names: Record<string, string>; total: number; clipped: boolean }

/** Rows -> chart rows with stable keys (y0, y1, ...) so duplicate column names cannot collide. */
export function buildSeries(input: ChartInput, cfg: ChartConfig): Series {
  const xi = indexOf(input, cfg.x)
  const yi = cfg.y.map((n) => indexOf(input, n)).filter((i) => i >= 0).slice(0, MAX_SERIES)
  const keys = yi.map((_, k) => `y${k}`)
  const names = Object.fromEntries(yi.map((i, k) => [`y${k}`, input.columns[i]!.name]))
  const rows = input.rows.slice(0, MAX_POINTS)
  const data = rows.map((r, n) => {
    const d: Record<string, unknown> = { x: xi >= 0 ? label(r[xi]) : String(n + 1) }
    yi.forEach((i, k) => { d[`y${k}`] = toNumber(r[i]) })
    return d
  })
  return { data, keys, names, total: input.rows.length, clipped: input.rows.length > MAX_POINTS }
}

export interface Slice { name: string; value: number; pct: number; other?: boolean }

/** Part-to-whole: at most 6 slices; the tail is folded into "Other". Non-positive values cannot be drawn and are counted. */
export function pieSlices(input: ChartInput, cfg: ChartConfig): { slices: Slice[]; skipped: number } {
  const xi = indexOf(input, cfg.x)
  const yi = indexOf(input, cfg.y[0] ?? null)
  if (yi < 0) return { slices: [], skipped: 0 }
  let skipped = 0
  const all: { name: string; value: number }[] = []
  input.rows.forEach((r, n) => {
    const v = toNumber(r[yi])
    if (v === null || v <= 0) { skipped++; return }
    all.push({ name: xi >= 0 ? label(r[xi]) : String(n + 1), value: v })
  })
  all.sort((a, b) => b.value - a.value)
  const head = all.length > MAX_PIE_SLICES ? all.slice(0, MAX_PIE_SLICES - 1) : all
  const rest = all.length > MAX_PIE_SLICES ? all.slice(MAX_PIE_SLICES - 1) : []
  const total = all.reduce((s, a) => s + a.value, 0)
  const slices: Slice[] = head.map((a) => ({ ...a, pct: total ? a.value / total : 0 }))
  if (rest.length) { const v = rest.reduce((s, a) => s + a.value, 0); slices.push({ name: `Other (${rest.length})`, value: v, pct: total ? v / total : 0, other: true }) }
  return { slices, skipped }
}

export function headline(input: ChartInput, cfg: ChartConfig): { name: string; value: number | null } | null {
  const yi = indexOf(input, cfg.y[0] ?? null)
  if (yi < 0 || input.rows.length === 0) return null
  return { name: input.columns[yi]!.name, value: toNumber(input.rows[0]![yi]) }
}

export function formatNumber(n: number | null, compact = false): string {
  if (n === null) return '—'
  if (compact && Math.abs(n) >= 10_000) return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(n)
  return new Intl.NumberFormat('en', { maximumFractionDigits: 2 }).format(n)
}

/** Why this chart cannot be drawn (null = it can). */
export function problem(type: ChartType, input: ChartInput, cfg: ChartConfig): string | null {
  if (type === 'table') return null
  if (input.rows.length === 0) return 'The query returned no rows to chart.'
  if (cfg.y.length === 0 || cfg.y.every((n) => indexOf(input, n) < 0)) return 'Pick at least one numeric column to plot.'
  const bad = cfg.y.find((n) => { const i = indexOf(input, n); return i >= 0 && !numericColumns(input).includes(i) })
  if (bad) return `Column “${bad}” is not numeric.`
  if (type !== 'number' && type !== 'pie' && indexOf(input, cfg.x) < 0) return 'Pick a column for the horizontal axis.'
  return null
}
