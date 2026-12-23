import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { ChartPanel, type ChartState } from './ChartPanel'
import { buildSeries, formatNumber, headline, MAX_POINTS, numericColumns, pieSlices, problem, suggestConfig, suggestType, toNumber, type ChartInput } from './chartData'
import { ResultChart } from './ResultChart'

const col = (name: string, type = 'text') => ({ name, type })
const SALES: ChartInput = { columns: [col('region'), col('revenue', 'numeric'), col('orders', 'int8')], rows: [['North', '1200.50', 10], ['South', '800', '7'], ['East', null, 3]] }

describe('chart data helpers', () => {
  it('accepts numbers and numeric strings, never guesses at other text', () => {
    expect(toNumber(5)).toBe(5)
    expect(toNumber('9007199254740993')).toBe(Number('9007199254740993'))
    expect(toNumber(' -1.5e3 ')).toBe(-1500)
    expect(toNumber('12abc')).toBeNull()
    expect(toNumber('')).toBeNull()
    expect(toNumber(NaN)).toBeNull()
    expect(toNumber(null)).toBeNull()
    expect(toNumber(true)).toBeNull()
  })
  it('finds numeric columns, tolerating NULLs but not all-NULL or mixed columns', () => {
    expect(numericColumns(SALES)).toEqual([1, 2])
    expect(numericColumns({ columns: [col('a'), col('b')], rows: [[null, 'x'], [null, 1]] })).toEqual([])
  })
  it('suggests a category column, numeric series and a fitting chart type', () => {
    const cfg = suggestConfig(SALES)
    expect(cfg).toEqual({ x: 'region', y: ['revenue', 'orders'], stacked: false })
    expect(suggestType(SALES, cfg)).toBe('bar')
    const ts: ChartInput = { columns: [col('day', 'date'), col('n', 'int4')], rows: [['2026-01-01', 1], ['2026-01-02', 2]] }
    expect(suggestType(ts, suggestConfig(ts))).toBe('line')
    const one: ChartInput = { columns: [col('total', 'int8')], rows: [[42]] }
    expect(suggestType(one, suggestConfig(one))).toBe('number')
    const text: ChartInput = { columns: [col('a'), col('b')], rows: [['x', 'y'], ['z', 'w']] }
    expect(suggestType(text, suggestConfig(text))).toBe('table')
  })
  it('builds series with stable keys and clips long results', () => {
    const s = buildSeries(SALES, { x: 'region', y: ['revenue', 'orders'], stacked: false })
    expect(s.keys).toEqual(['y0', 'y1'])
    expect(s.data[0]).toEqual({ x: 'North', y0: 1200.5, y1: 10 })
    expect(s.data[2]).toMatchObject({ y0: null })
    const big: ChartInput = { columns: [col('i'), col('v')], rows: Array.from({ length: MAX_POINTS + 50 }, (_, i) => [String(i), i]) }
    const b = buildSeries(big, { x: 'i', y: ['v'], stacked: false })
    expect(b.data).toHaveLength(MAX_POINTS)
    expect(b.clipped).toBe(true)
    expect(b.total).toBe(MAX_POINTS + 50)
  })
  it('folds the pie tail into Other and counts undrawable rows', () => {
    const rows = Array.from({ length: 9 }, (_, i) => [`c${i}`, 100 - i * 10])
    rows.push(['zero', 0], ['neg', -4], ['text', 'n/a'] as never)
    const { slices, skipped } = pieSlices({ columns: [col('c'), col('v')], rows }, { x: 'c', y: ['v'], stacked: false })
    expect(slices).toHaveLength(6)
    expect(slices[5]).toMatchObject({ name: 'Other (4)', other: true })
    expect(slices.reduce((s, x) => s + x.pct, 0)).toBeCloseTo(1)
    expect(skipped).toBe(3)
  })
  it('reports why a chart cannot be drawn', () => {
    const cfg = suggestConfig(SALES)
    expect(problem('bar', SALES, cfg)).toBeNull()
    expect(problem('bar', { ...SALES, rows: [] }, cfg)).toMatch(/no rows/)
    expect(problem('bar', SALES, { ...cfg, y: [] })).toMatch(/numeric column/)
    expect(problem('bar', SALES, { ...cfg, y: ['region'] })).toMatch(/not numeric/)
    expect(problem('bar', SALES, { ...cfg, x: null })).toMatch(/horizontal axis/)
    expect(problem('number', SALES, { ...cfg, x: null })).toBeNull()
    expect(problem('table', { ...SALES, rows: [] }, cfg)).toBeNull()
  })
  it('formats headline numbers', () => {
    expect(headline(SALES, { x: null, y: ['revenue'], stacked: false })).toEqual({ name: 'revenue', value: 1200.5 })
    expect(formatNumber(null)).toBe('—')
    expect(formatNumber(1234.567)).toBe('1,234.57')
    expect(formatNumber(2_500_000, true)).toBe('2.5M')
  })
})

describe('ResultChart', () => {
  const cfg = { x: 'region', y: ['revenue', 'orders'], stacked: false }
  it('draws a labelled chart with a legend for several series and offers a table view', async () => {
    render(<ResultChart input={SALES} type="bar" config={cfg} title="Sales" />)
    expect(screen.getByRole('img', { name: /bar chart of revenue, orders by region/ })).toBeInTheDocument()
    expect(screen.getByText('revenue')).toBeInTheDocument() // legend entry
    await userEvent.click(screen.getByRole('button', { name: 'View as table' }))
    expect(screen.getByRole('columnheader', { name: /region/ })).toBeInTheDocument()
    expect(screen.getByText('North')).toBeInTheDocument()
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'View as chart' }))
    expect(screen.getByRole('img')).toBeInTheDocument()
  })
  it('has no legend for a single series', () => {
    render(<ResultChart input={SALES} type="line" config={{ x: 'region', y: ['revenue'], stacked: false }} />)
    expect(screen.queryByText('revenue')).not.toBeInTheDocument()
  })
  it('renders a donut with percentages in its legend', () => {
    render(<ResultChart input={SALES} type="pie" config={{ x: 'region', y: ['revenue'], stacked: false }} />)
    expect(screen.getByRole('img', { name: /Donut chart of revenue by region/ })).toBeInTheDocument()
    expect(screen.getByText(/60\.0%/)).toBeInTheDocument() // 1200.5 / (1200.5+800)
    expect(screen.getByText(/1 zero, negative or non-numeric row not shown/)).toBeInTheDocument()
  })
  it('shows a single value as a stat tile', () => {
    render(<ResultChart input={SALES} type="number" config={{ x: null, y: ['revenue'], stacked: false }} title="Revenue" />)
    expect(screen.getByTestId('headline')).toHaveTextContent('1,200.5')
    expect(screen.getByText('Showing the first row of 3.')).toBeInTheDocument()
  })
  it('explains instead of drawing when the config cannot work', () => {
    render(<ResultChart input={SALES} type="bar" config={{ x: 'region', y: ['region'], stacked: false }} />)
    expect(screen.getByRole('status')).toHaveTextContent(/not numeric/)
  })
  it('renders the table type as a table', () => {
    render(<ResultChart input={SALES} type="table" config={cfg} />)
    expect(screen.getByRole('table')).toBeInTheDocument()
  })
})

describe('ChartPanel', () => {
  function Harness() {
    const [state, set] = useState<ChartState>({ type: 'bar', config: suggestConfig(SALES) })
    return <><ChartPanel input={SALES} state={state} onChange={set} /><output data-testid="state">{JSON.stringify(state)}</output></>
  }
  it('lets the user switch type and stack series', async () => {
    render(<Harness />)
    const state = () => JSON.parse(screen.getByTestId('state').textContent!) as ChartState
    await userEvent.click(screen.getByLabelText('Stacked'))
    expect(state().config.stacked).toBe(true)
    await userEvent.click(screen.getByLabelText('orders'))
    expect(state().config.y).toEqual(['revenue'])
    expect(screen.queryByLabelText('Stacked')).not.toBeInTheDocument() // one series: nothing to stack
    await userEvent.selectOptions(screen.getByLabelText('Chart type'), 'line')
    expect(state().type).toBe('line')
  })
})
