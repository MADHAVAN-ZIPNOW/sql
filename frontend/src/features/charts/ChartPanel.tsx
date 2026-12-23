import { Label } from '@/components/ui/misc'
import { Select } from '@/components/ui/select'
import type { ChartConfig, ChartType } from '@/features/content/api'
import { MAX_SERIES, numericColumns, type ChartInput } from './chartData'
import { ResultChart } from './ResultChart'

export const CHART_TYPES: { value: ChartType; label: string }[] = [
  { value: 'bar', label: 'Bar' }, { value: 'line', label: 'Line' }, { value: 'area', label: 'Area' },
  { value: 'pie', label: 'Donut' }, { value: 'number', label: 'Single value' }, { value: 'table', label: 'Table' },
]

export interface ChartState { type: ChartType; config: ChartConfig }

/** Controlled chart builder: pick a chart type, the category column and up to six numeric series. */
export function ChartPanel({ input, state, onChange, height }: { input: ChartInput; state: ChartState; onChange: (s: ChartState) => void; height?: number }) {
  const nums = new Set(numericColumns(input))
  const { type, config } = state
  const set = (patch: Partial<ChartConfig>) => onChange({ type, config: { ...config, ...patch } })
  const toggleY = (name: string) => {
    const has = config.y.includes(name)
    if (!has && config.y.length >= MAX_SERIES) return
    set({ y: has ? config.y.filter((n) => n !== name) : [...config.y, name] })
  }
  const needsX = type !== 'number' && type !== 'table' && type !== 'pie'
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1"><Label htmlFor="chart-type">Chart type</Label>
          <Select id="chart-type" className="w-36" value={type} onChange={(e) => onChange({ type: e.target.value as ChartType, config })}>
            {CHART_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select></div>
        {type !== 'number' && type !== 'table' && (
          <div className="space-y-1"><Label htmlFor="chart-x">{needsX ? 'Horizontal axis' : 'Labels'}</Label>
            <Select id="chart-x" className="w-44" value={config.x ?? ''} onChange={(e) => set({ x: e.target.value || null })}>
              <option value="">(row number)</option>
              {input.columns.map((c, i) => <option key={i} value={c.name}>{c.name}</option>)}
            </Select></div>
        )}
        {type !== 'table' && (
          <fieldset className="space-y-1">
            <legend className="text-sm font-medium">{type === 'pie' || type === 'number' ? 'Value' : 'Values'}</legend>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              {input.columns.map((c, i) => nums.has(i) && (
                <label key={i} className="flex items-center gap-1.5 text-sm">
                  <input type={type === 'pie' || type === 'number' ? 'radio' : 'checkbox'} name="chart-y" checked={config.y.includes(c.name)}
                    onChange={() => (type === 'pie' || type === 'number') ? set({ y: [c.name] }) : toggleY(c.name)} />{c.name}
                </label>
              ))}
              {nums.size === 0 && <span className="text-sm text-muted-foreground">No numeric columns in this result.</span>}
            </div>
          </fieldset>
        )}
        {(type === 'bar' || type === 'area') && config.y.length > 1 && (
          <label className="flex items-center gap-1.5 pb-2 text-sm"><input type="checkbox" checked={config.stacked} onChange={(e) => set({ stacked: e.target.checked })} />Stacked</label>
        )}
      </div>
      <ResultChart input={input} type={type} config={config} height={height} />
    </div>
  )
}
