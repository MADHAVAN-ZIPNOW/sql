import Editor, { loader } from '@monaco-editor/react'
import * as monaco from 'monaco-editor'
import EditorWorker from 'monaco-editor/editor/editor.worker?worker'
import { useEffect, useRef, useState } from 'react'

// Bundle Monaco locally (no CDN): works offline and under a strict CSP. Only the core editor worker is needed for SQL.
self.MonacoEnvironment = { getWorker: () => new EditorWorker() }
loader.config({ monaco })

function useIsDark() {
  const read = () => document.documentElement.classList.contains('dark')
  const [dark, setDark] = useState(read)
  useEffect(() => {
    const obs = new MutationObserver(() => setDark(read()))
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    return () => obs.disconnect()
  }, [])
  return dark
}

export interface SqlEditorProps { value: string; onChange: (v: string) => void; onRun: () => void; engine?: 'postgresql' | 'mysql' | 'mssql' }

export default function SqlEditor({ value, onChange, onRun, engine }: SqlEditorProps) {
  const dark = useIsDark()
  const run = useRef(onRun)
  useEffect(() => { run.current = onRun }, [onRun])
  return (
    <Editor
      height="260px" language={engine === 'mysql' ? 'mysql' : engine === 'mssql' ? 'sql' : 'pgsql'} theme={dark ? 'vs-dark' : 'vs'} value={value}
      onChange={(v) => onChange(v ?? '')}
      onMount={(ed, m) => ed.addCommand(m.KeyMod.CtrlCmd | m.KeyCode.Enter, () => run.current())}
      options={{ minimap: { enabled: false }, automaticLayout: true, scrollBeyondLastLine: false, fontSize: 14, wordWrap: 'on',
        ariaLabel: 'SQL editor', tabSize: 2, renderLineHighlight: 'line', padding: { top: 8, bottom: 8 } }}
      loading={<div className="p-4 text-sm text-muted-foreground">Loading editor…</div>}
    />
  )
}
