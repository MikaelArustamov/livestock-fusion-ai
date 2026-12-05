import { useEffect, useRef, useState } from 'react'
import { Copy, Trash2 } from 'lucide-react'
import { agentApi, type AgentMessageRow, type AgentReply } from '../mlApi'
import { fmtClockSec } from '../utils'

const RISK_TAG: Record<string, string> = {
  critical: 'bg-[#FEF2F2] text-crit border-[#FECACA]',
  high: 'bg-[#FEF2F2] text-crit border-[#FECACA]',
  warning: 'bg-[#FFFBEB] text-warn border-[#FDE68A]',
  normal: 'bg-[#F0FDF4] text-ok border-[#BBF7D0]',
}
const RISK_LABEL: Record<string, string> = {
  critical: 'Критический риск',
  high: 'Высокий риск',
  warning: 'Требует внимания',
  normal: 'В норме',
}
const STATUS_DOT: Record<string, string> = {
  critical: 'bg-crit',
  warning: 'bg-warn',
  normal: 'bg-ok',
}
const TOOL_LABELS: Record<string, string> = {
  get_cow_weekly_report_data: 'SQLite · 7 дней',
  get_cow_alerts_history: 'История алертов',
  get_group_summary: 'Сводка группы',
  search_vet_protocols: 'Qdrant · регламенты',
}

interface Entry {
  role: 'user' | 'assistant'
  text: string
  ts: string
  reply?: AgentReply
}

function Md({ text }: { text: string }) {
  // Компактный рендер markdown-отчёта: заголовки ##, списки, жирный
  const lines = text.split('\n')
  return (
    <div className="flex flex-col gap-1">
      {lines.map((line, i) => {
        const t = line.trim()
        if (!t) return null
        if (t.startsWith('## ')) return <div key={i} className="label mt-1">{t.slice(3)}</div>
        if (/^[-*] /.test(t)) {
          return <div key={i} className="text-[13px] leading-5 pl-3 flex gap-1.5"><span className="text-meta">·</span><span>{t.slice(2).replace(/\*\*([^*]+)\*\*/g, '$1')}</span></div>
        }
        if (/^\d+\.\s/.test(t)) {
          return <div key={i} className="text-[13px] leading-5 pl-3">{t.replace(/\*\*([^*]+)\*\*/g, '$1')}</div>
        }
        return <p key={i} className="text-[13px] leading-5">{t.replace(/\*\*([^*]+)\*\*/g, '$1')}</p>
      })}
    </div>
  )
}

function ReportCardView({ card, ts }: { card: NonNullable<AgentReply['report_card']>; ts: string }) {
  const [checked, setChecked] = useState<Set<number>>(new Set())
  const [copied, setCopied] = useState(false)

  const copy = () => {
    const md = [
      `# Отчёт по корове ${card.cow_id} · ${card.period}`,
      `Риск: ${card.risk_level} · Оценка потерь: ${card.estimated_milk_loss_l} л/нед`,
      '',
      ...card.key_metrics.map((m) => `- ${m.label}: ${m.value} (${m.status})`),
      '',
      '## План осмотра',
      ...card.checklist.map((c, i) => `${i + 1}. ${c}`),
      `Вероятная причина: ${card.suspected_cause ?? '—'}`,
    ].join('\n')
    navigator.clipboard.writeText(md).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    }).catch(() => {})
  }

  return (
    <div className="mt-2 border border-line rounded-md overflow-hidden">
      <div className="px-3 py-2 bg-surface border-b border-line flex items-center gap-2 flex-wrap">
        <span className={`text-[11px] font-medium px-1.5 py-[1px] rounded border ${RISK_TAG[card.risk_level] ?? RISK_TAG.normal}`}>
          {RISK_LABEL[card.risk_level] ?? card.risk_level}
        </span>
        <span className="mono text-[12px] font-medium">{card.cow_id}</span>
        <span className="mono text-[11px] text-meta ml-auto tabular">{card.period} · потери ~{card.estimated_milk_loss_l} л</span>
      </div>
      <div className="grid grid-cols-2 divide-x divide-y divide-line">
        {card.key_metrics.map((m) => (
          <div key={m.label} className="px-3 py-2">
            <div className="label">{m.label}</div>
            <div className="text-[13px] font-medium tabular flex items-center gap-1.5">
              <span className={`inline-block w-1.5 h-1.5 rounded-full ${STATUS_DOT[m.status]}`} />
              {m.value}
            </div>
          </div>
        ))}
      </div>
      <div className="px-3 py-2 border-t border-line">
        <div className="label mb-1">Чеклист осмотра</div>
        <ul className="flex flex-col gap-1">
          {card.checklist.map((step, i) => (
            <li key={i}>
              <button onClick={() => setChecked((p) => {
                const n = new Set(p)
                if (n.has(i)) n.delete(i)
                else n.add(i)
                return n
              })} className="flex items-start gap-2 text-left w-full group">
                <span className={'mt-[2px] w-3.5 h-3.5 rounded-[3px] border shrink-0 flex items-center justify-center text-[9px] ' + (checked.has(i) ? 'bg-forest border-forest text-white' : 'border-line group-hover:border-meta')}>
                  {checked.has(i) ? '✓' : ''}
                </span>
                <span className={'text-[12.5px] leading-5 ' + (checked.has(i) ? 'text-meta line-through' : '')}>{step}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="px-3 py-2 border-t border-line flex items-center justify-between">
        <span className="mono text-[10.5px] text-meta truncate">{card.suspected_cause ?? ''}</span>
        <button onClick={copy} className="text-[11.5px] font-medium text-sub hover:text-ink inline-flex items-center gap-1 shrink-0">
          <Copy size={12} strokeWidth={1.6} /> {copied ? 'Скопировано' : 'Копировать отчёт'}
        </button>
      </div>
      <div className="px-3 py-1 border-t border-line mono text-[10.5px] text-meta">{fmtClockSec(ts)}</div>
    </div>
  )
}

function EntryView({ e }: { e: Entry }) {
  if (e.role === 'user') {
    return (
      <div className="px-4 py-2.5 border-b border-line">
        <div className="label">Ветеринар · {fmtClockSec(e.ts)}</div>
        <p className="text-[13px] leading-5 mt-0.5">{e.text}</p>
      </div>
    )
  }
  const r = e.reply
  return (
    <div className="px-4 py-2.5 border-b border-line">
      <div className="flex items-center gap-2">
        <span className="label">ИИ-Агент · {fmtClockSec(e.ts)}</span>
        {r && (
          <span className="text-[10.5px] font-medium px-1.5 py-[1px] rounded border border-line mono text-sub">
            {r.engine === 'groq_agent' ? 'Groq Agent' : 'Offline Fallback'}
          </span>
        )}
      </div>
      {r ? (
        <>
          <div className="mt-1"><Md text={r.reply_markdown} /></div>
          {r.report_card && <ReportCardView card={r.report_card} ts={e.ts} />}
          {r.tools_used.length > 0 && (
            <div className="mono text-[11px] text-meta mt-2">
              Инструменты: {r.tools_used.map((t) => TOOL_LABELS[t] ?? t).join(' · ')}
            </div>
          )}
          {r.sources.length > 0 && (
            <div className="mt-1.5 flex gap-1.5 flex-wrap">
              {r.sources.map((s) => (
                <span key={s} className="mono text-[10.5px] text-meta bg-surface border border-line rounded px-1.5 py-[1px]">{s}</span>
              ))}
            </div>
          )}
        </>
      ) : (
        <p className="text-[13px] leading-5 mt-0.5">{e.text}</p>
      )}
    </div>
  )
}

const QUICK = [
  { label: 'Отчёт за 7 дней', q: 'Сформируй отчёт по корове за неделю', mode: 'weekly_report' as const },
  { label: 'Почему падает надой?', q: 'Почему у этой коровы может падать надой? Сопоставь с данными группы', mode: 'chat' as const },
  { label: 'Сравнить с группой', q: 'Сравни мою биометрию с показателями группы и её планом надоя', mode: 'chat' as const },
]

export function AgentPanel({ cowId, tag }: { cowId: number; tag: string }) {
  const [entries, setEntries] = useState<Entry[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    agentApi.history(cowId).then((rows: AgentMessageRow[]) => {
      const mapped: Entry[] = rows.map((r) => ({
        role: r.role,
        text: r.content,
        ts: r.created_at,
        reply: r.role === 'assistant'
          ? {
              reply_markdown: r.content,
              report_card: r.meta?.report_card ?? null,
              tools_used: r.meta?.tools_used ?? [],
              sources: r.meta?.sources ?? [],
              engine: (r.meta?.engine as 'groq_agent' | 'offline_fallback' | undefined) ?? 'offline_fallback',
            }
          : undefined,
      }))
      setEntries(mapped)
    }).catch(() => {})
  }, [cowId])

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight })
  }, [entries, loading])

  const send = async (message: string, mode: 'chat' | 'weekly_report' = 'chat') => {
    const text = message.trim()
    if (!text || loading) return
    const history = entries.slice(-4).map((e) => ({ role: e.role, content: e.text.slice(0, 600) }))
    setEntries((prev) => [...prev, { role: 'user', text, ts: new Date().toISOString() }])
    setLoading(true)
    try {
      const reply = await agentApi.chat({ message: text, cow_id: cowId, mode, history })
      setEntries((prev) => [...prev, { role: 'assistant', text: reply.reply_markdown, ts: new Date().toISOString(), reply }])
    } catch {
      setEntries((prev) => [...prev, { role: 'assistant', text: 'Агент недоступен. Повторите запрос.', ts: new Date().toISOString() }])
    } finally {
      setLoading(false)
    }
  }

  const clear = async () => {
    await agentApi.clearHistory(cowId).catch(() => {})
    setEntries([])
  }

  return (
    <div className="flex flex-col h-full min-h-0">
      {/* Быстрые команды */}
      <div className="shrink-0 border-b border-line bg-surface p-2 flex gap-1.5 flex-wrap">
        {QUICK.map((q) => (
          <button
            key={q.label}
            onClick={() => send(q.q, q.mode)}
            disabled={loading}
            className="h-7 px-2 text-[12px] font-medium rounded-md border border-line text-sub hover:text-ink hover:bg-white disabled:opacity-40"
          >
            {q.label}
          </button>
        ))}
        <button
          onClick={clear}
          title="Очистить контекст диалога"
          className="h-7 w-7 ml-auto rounded-md border border-line text-meta hover:text-crit hover:border-crit inline-flex items-center justify-center"
        >
          <Trash2 size={13} strokeWidth={1.6} />
        </button>
      </div>

      {/* Лента */}
      <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto">
        {entries.length === 0 && (
          <div className="px-4 py-4 text-[13px] text-meta">
            Запросите отчёт за 7 дней или задайте вопрос — агент соберёт данные из шлюза, истории алертов и регламентов.
          </div>
        )}
        {entries.map((e, i) => <EntryView key={i} e={e} />)}
        {loading && (
          <div className="px-4 py-2.5 border-b border-line text-[12px] text-meta">
            Агент собирает данные (SQLite · история · регламенты)…
          </div>
        )}
      </div>

      {/* Инпут */}
      <div className="shrink-0 border-t border-line p-2.5 flex gap-2">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              send(input)
              setInput('')
            }
          }}
          placeholder={`Запросить отчёт или задать вопрос по ${tag}…`}
          className="h-8 flex-1 px-2.5 rounded-md bg-surface border border-line text-[13px] outline-none focus:border-meta placeholder:text-meta"
        />
        <button
          onClick={() => {
            send(input)
            setInput('')
          }}
          disabled={loading || !input.trim()}
          className="h-8 px-3 rounded-md bg-forest text-white text-[13px] font-medium hover:opacity-90 disabled:opacity-40"
        >
          {loading ? 'Сбор данных…' : 'Отправить'}
        </button>
      </div>
    </div>
  )
}
