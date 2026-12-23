import { cn } from '@/lib/utils'

/** Minimal accessible tab strip; the caller renders the active panel. */
export function Tabs<T extends string>({ label, tabs, value, onChange }: { label: string; tabs: { value: T; label: string }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex rounded-md border p-0.5">
      {tabs.map((t) => (
        <button key={t.value} role="tab" aria-selected={value === t.value} onClick={() => onChange(t.value)}
          className={cn('rounded px-3 py-1.5 text-sm font-medium', value === t.value ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted')}>{t.label}</button>
      ))}
    </div>
  )
}
