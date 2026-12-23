import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertTriangle, Bot, Check, Copy, Database, Play, Send, ShieldCheck, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { EmptyState, ErrorState } from '@/components/shared/states'
import { Badge, Skeleton } from '@/components/ui/misc'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { aiErrorMessage, assistantTurn, clearChat as clearChatApi, explainSql, generateSql, getChat, isQuotaError, optimizeSql, type AIResult, type HistoryTurn } from '@/features/ai/api'
import { useAuth } from '@/features/auth/AuthContext'
import { listConnections } from '@/features/connections/api'

type Body = { kind: 'question'; text: string } | { kind: 'answer'; result: AIResult; question?: string } | { kind: 'error'; text: string; quota?: boolean }
type Entry = Body & { id: number }

const TASK_LABEL: Record<AIResult['task'], string> = { generate: 'Generated query', explain: 'Explanation', optimize: 'Optimized query', fix: 'Fixed query' }
const MAX_HISTORY = 10

function SqlBlock({ sql }: { sql: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try { await navigator.clipboard.writeText(sql); setCopied(true); setTimeout(() => setCopied(false), 1500) } catch { /* clipboard may be blocked; the text stays selectable */ }
  }
  return (
    <div className="relative rounded-md border bg-muted/40">
      <Button variant="ghost" size="sm" className="absolute right-1 top-1 h-7" onClick={() => void copy()} aria-label="Copy SQL">
        {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}{copied ? 'Copied' : 'Copy'}
      </Button>
      <pre aria-label="Generated SQL" className="overflow-x-auto p-3 pr-20 font-mono text-sm leading-relaxed whitespace-pre-wrap">{sql}</pre>
    </div>
  )
}

function Answer({ r, question, busy, onAct }: { r: AIResult; question?: string; busy: boolean; onAct: (task: 'explain' | 'optimize', sql: string) => void }) {
  const navigate = useNavigate()
  return (
    <article aria-label={TASK_LABEL[r.task]} className="space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Bot className="h-4 w-4 text-muted-foreground" aria-hidden />
        <h3 className="mr-auto text-sm font-medium">{TASK_LABEL[r.task]}</h3>
        {r.sql && (r.is_read_only
          ? <Badge className="gap-1"><ShieldCheck className="h-3 w-3" />Read-only</Badge>
          : <Badge className="gap-1 border-destructive/50 text-destructive"><AlertTriangle className="h-3 w-3" />Not read-only</Badge>)}
      </div>
      {r.sql && <SqlBlock sql={r.sql} />}
      {r.explanation && <p className="whitespace-pre-wrap text-sm">{r.explanation}</p>}
      {r.warnings.length > 0 && (
        <ul role="alert" className="space-y-1 rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          {r.warnings.map((w) => <li key={w} className="flex gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-hidden />{w}</li>)}
        </ul>
      )}
      {r.assumptions.length > 0 && <div><h4 className="text-xs font-medium uppercase text-muted-foreground">Assumptions</h4><ul className="list-disc pl-5 text-sm">{r.assumptions.map((a) => <li key={a}>{a}</li>)}</ul></div>}
      {r.suggestions.length > 0 && <div><h4 className="text-xs font-medium uppercase text-muted-foreground">Suggestions</h4><ul className="list-disc pl-5 text-sm">{r.suggestions.map((a) => <li key={a}>{a}</li>)}</ul></div>}
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {r.tables_used.length > 0 && <span>Tables: {r.tables_used.join(', ')}</span>}
        <span className="ml-auto">{r.usage.input_tokens + r.usage.output_tokens} tokens</span>
      </div>
      {r.sql && (
        <div className="flex gap-2">
          <Button variant="outline" size="sm" disabled={busy} onClick={() => onAct('explain', r.sql!)}>Explain</Button>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => onAct('optimize', r.sql!)}>Optimize</Button>
          {r.is_read_only && <Button size="sm" className="ml-auto" onClick={() => void navigate(`/editor?connection=${r.connection_id}`, { state: { sql: r.sql, source: 'ai', question: question ?? null } })}><Play className="h-3.5 w-3.5" />Open in editor</Button>}
        </div>
      )}
    </article>
  )
}

export default function AssistantPage() {
  const { can } = useAuth()
  const conns = useQuery({ queryKey: ['connections'], queryFn: listConnections })
  const [connId, setConnId] = useState('')
  const [question, setQuestion] = useState('')
  const [thread, setThread] = useState<Entry[]>([])
  const history = useRef<HistoryTurn[]>([])
  const nextId = useRef(1)
  const connectionId = connId || conns.data?.[0]?.id || ''
  // The conversation lives in the database (saved by the server after every answer); load it whenever this page opens.
  const chat = useQuery({ queryKey: ['ai-chat', connectionId], queryFn: () => getChat(connectionId), enabled: !!connectionId,
    gcTime: 0, staleTime: Infinity, refetchOnWindowFocus: false })
  const loadedFor = useRef('')
  useEffect(() => {
    if (!chat.data || loadedFor.current === connectionId) return
    loadedFor.current = connectionId
    const t: Entry[] = []
    const h: HistoryTurn[] = []
    chat.data.forEach((m, i) => {
      if (m.role === 'user') t.push({ id: i + 1, kind: 'question', text: m.content })
      else if (m.result) {
        t.push({ id: i + 1, kind: 'answer', result: m.result, question: m.question ?? undefined })
        if (m.task === 'generate' && m.question) h.push({ role: 'user', content: m.question }, assistantTurn(m.result))
      }
    })
    nextId.current = t.length + 1
    history.current = h.slice(-MAX_HISTORY)
    setThread(t)
  }, [chat.data, connectionId])
  const clearChat = useMutation({
    mutationFn: () => clearChatApi(connectionId),
    onSuccess: () => { setThread([]); history.current = [] },
  })
  const push = (e: Body) => setThread((t) => [...t, { ...e, id: nextId.current++ }])

  const ask = useMutation({
    mutationFn: (q: string) => generateSql(connectionId, q, history.current.slice(-MAX_HISTORY)),
    onSuccess: (r, q) => {
      history.current = [...history.current, { role: 'user' as const, content: q }, assistantTurn(r)].slice(-MAX_HISTORY)
      push({ kind: 'answer', result: r, question: q })
    },
    onError: (e) => push({ kind: 'error', text: aiErrorMessage(e), quota: isQuotaError(e) }),
  })
  const act = useMutation({
    mutationFn: ({ task, sql }: { task: 'explain' | 'optimize'; sql: string }) => (task === 'explain' ? explainSql : optimizeSql)(connectionId, sql),
    onSuccess: (r) => push({ kind: 'answer', result: r }),
    onError: (e) => push({ kind: 'error', text: aiErrorMessage(e), quota: isQuotaError(e) }),
  })
  const busy = ask.isPending || act.isPending || chat.isPending

  const submit = () => {
    const q = question.trim()
    if (q.length < 3 || busy || !connectionId) return
    push({ kind: 'question', text: q })
    setQuestion('')
    ask.mutate(q)
  }
  const switchConnection = (id: string) => { setConnId(id); setThread([]); history.current = []; loadedFor.current = '' }  // each database has its own saved conversation

  if (conns.isPending) return <Skeleton className="h-64" aria-busy="true" />
  if (conns.isError) return <ErrorState message="Could not load connections." onRetry={() => void conns.refetch()} />
  if (!can('ai:generate'))
    return <div className="mx-auto max-w-3xl"><EmptyState icon={<Bot className="h-8 w-8" />} title="AI assistant unavailable" description="Your role does not include access to the AI SQL assistant." /></div>
  if (conns.data.length === 0)
    return (
      <div className="mx-auto max-w-3xl"><EmptyState icon={<Database className="h-8 w-8" />} title="No connections yet" description="Add a database connection first, then ask questions about its data."
        action={<Button asChild variant="outline" size="sm"><Link to="/connections">Go to connections</Link></Button>} /></div>
    )

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">AI SQL Assistant</h1>
        {thread.length > 0 && <Button variant="outline" size="sm" disabled={busy} loading={clearChat.isPending} onClick={() => clearChat.mutate()}>Clear chat</Button>}
        <Select aria-label="Connection" className="w-56" value={connectionId} onChange={(e) => switchConnection(e.target.value)}>
          {conns.data.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
      </div>
      <p className="text-sm text-muted-foreground">Ask a question in plain English. The assistant sees your table and column names (never your data or credentials) and writes read-only SQL. Always review a query before using it.</p>

      <section aria-label="Conversation" aria-live="polite" className="space-y-3">
        {thread.length === 0 && <EmptyState icon={<Sparkles className="h-8 w-8" />} title="Ask your first question" description="For example: “How many orders did each customer place last month?”" />}
        {thread.map((e) => e.kind === 'question'
          ? <div key={e.id} className="ml-auto max-w-[85%] rounded-lg bg-primary px-4 py-2 text-sm text-primary-foreground">{e.text}</div>
          : e.kind === 'error'
            ? <div key={e.id} role="alert" className="rounded-lg border border-destructive/40 p-3 text-sm">{e.text}{e.quota && <> <Link to="/subscription" className="font-medium underline">View your plan</Link></>}</div>
            : <Answer key={e.id} r={e.result} question={e.question} busy={busy} onAct={(task, sql) => act.mutate({ task, sql })} />)}
        {busy && <Skeleton className="h-24" aria-busy="true" aria-label="Thinking" />}
      </section>

      <form className="sticky bottom-0 flex items-end gap-2 bg-background pb-2 pt-1" onSubmit={(e) => { e.preventDefault(); submit() }}>
        <textarea
          aria-label="Your question" rows={2} maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit() } }}
          placeholder="Ask about your data… (Ctrl+Enter to send)"
          className="min-h-[4rem] flex-1 resize-y rounded-md border border-input bg-transparent px-3 py-2 text-sm placeholder:text-muted-foreground"
        />
        <Button type="submit" loading={ask.isPending} disabled={busy || question.trim().length < 3}><Send className="h-4 w-4" />Ask</Button>
      </form>
    </div>
  )
}
