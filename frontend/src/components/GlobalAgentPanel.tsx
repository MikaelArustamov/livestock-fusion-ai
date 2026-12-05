import { useEffect, useMemo, useRef, useState } from 'react'
import { Copy, PanelRightClose, Trash2 } from 'lucide-react'
import { agentApi, mlApi, type AgentMessageRow, type AgentReply, type Alert } from '../mlApi'
import { api } from '../api'
import { fmtClockSec, parseTs, stripMd } from '../utils'
import { useUi, uiContextLabel } from '../ui'
import { StatusDot } from './Shell'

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
const SEV_DOT: Record<string, 'ok' | 'warn' | 'crit'> = {
  critical: 'crit', high: 'crit', medium: 'warn', low: 'ok',
}
const STATUS_DOT: Record<string, string> = { critical: 'bg-crit', warning: 'bg-warn', normal: 'bg-ok' }
const TOOL_LABELS: Record<string, string> = {
  get_cow_weekly_report_data: 'SQLite · 7 дней',
  get_cow_alerts_history: 'История алертов',
  get_group_summary: 'Сводка группы',
  search_vet_protocols: 'Qdrant · регламенты',
  list_herd_overview: 'Сводка стада',
  find_cows: 'Поиск по стаду',
}

interface Entry {
  role: 'user' | 'assistant'
  text: string
  ts: string
  reply?: AgentReply
}

/** Разбивает текст на части, делая #ID коров кликабельными. */
function Linkify({ text }: { text: string }) {
  const { openCowByTag } = useUi()
  const parts = text.split(/(#[1-2]\d{3})/g)
  return (
    <>
      {parts.map((part, i) =>
        /^#[1-2]\d{3}$/.test(part) ? (
          <button
            key={i}
            onClick={(e) => {
              e.stopPropagation()
              openCowByTag(part)
            }}
            className="mono text-[12.5px] text-forest underline decoration-line hover:decoration-forest"
          >
            {part}
          </button>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
    </>
  )
}

function Md({ text }: { text: string }) {
  const lines = text.split('\n')
  return (
    <div className="flex flex-col gap-1">
      {lines.map((line, i) => {
        const t = line.trim()
        if (!t) return null
        const clean = t.replace(/\*\*([^*]+)\*\*/g, '$1')
        if (t.startsWith('## ')) return <div key={i} className="label mt-1">{t.slice(3)}</div>
        if (/^[-*] /.test(t)) {
          return (
            <div key={i} className="text-[13px] leading-5 pl-3 flex gap-1.5">
              <span className="text-meta">·</span>
              <span><Linkify text={clean.slice(2)} /></span>
            </div>
          )
        }
        if (/^\d+\.\s/.test(t)) {
          return <div key={i} className="text-[13px] leading-5 pl-3"><Linkify text={clean} /></div>
        }
        return <p key={i} className="text-[13px] leading-5"><Linkify text={clean} /></p>
      })}
    </div>
  )
}

function ReportCardView({ card }: { card: NonNullable<AgentReply['report_card']> }) {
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
          <Copy size={12} strokeWidth={1.6} /> {copied ? 'Скопировано' : 'Копировать'}
        </button>
      </div>
    </div>
  )
}

function EntryView({ e, onOpenCowByTag }: { e: Entry; onOpenCowByTag: (tag: string) => void }) {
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
          {r.report_card && <ReportCardView card={r.report_card} />}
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
        <p className="text-[13px] leading-5 mt-0.5"><Linkify text={e.text} /></p>
      )}
    </div>
  )
}

/** Сквозная правая панель «ИИ-Ветеринар»: Алерты по стаду + Агент с отчётами. */
export function GlobalAgentPanel({ onClose, onOpenCow, onOpenCowByTag, onOpenGroup }: {
  onClose: () => void
  onOpenCow: (id: number) => void
  onOpenCowByTag: (tag: string) => void
  onOpenGroup: (id: number) => void
}) {
  const ui = useUi()
  const [tab, setTab] = useState<'alerts' | 'agent'>(ui.agentSeed ? 'agent' : 'alerts')
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [entries, setEntries] = useState<Entry[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const seedRef = useRef(ui.agentSeed?.nonce ?? 0)

  // Контекст: тег коровы для подстановки в чат
  const [cowTag, setCowTag] = useState<string | null>(null)
  useEffect(() => {
    if (!ui.cowId) {
      setCowTag(null)
      return
    }
    api.cows(String(ui.cowId)).then((cows: { id: number; tag_number: string }[]) => {
      const c = cows.find((x) => x.id === ui.cowId)
      setCowTag(c ? c.tag_number : null)
    }).catch(() => {})
  }, [ui.cowId])

  useEffect(() => {
    mlApi.alerts({ unacknowledged_only: true }).then(setAlerts).catch(() => {})
    const t = setInterval(() => mlApi.alerts({ unacknowledged_only: true }).then(setAlerts).catch(() => {}), 8000)
    return () => clearInterval(t)
  }, [])

  // История глобальной сессии
  useEffect(() => {
    agentApi.history().then((rows: AgentMessageRow[]) => {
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
  }, [])

  // Внешний триггер (кнопка «Сформировать отчёт» из карточки коровы и т.п.)
  useEffect(() => {
    if (!ui.agentSeed || ui.agentSeed.nonce === seedRef.current) return
    seedRef.current = ui.agentSeed.nonce
    setTab('agent')
    void send(ui.agentSeed.message, ui.agentSeed.mode)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ui.agentSeed?.nonce])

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
      const reply = await agentApi.chat({
        message: text,
        mode,
        context: { page: ui.page, cow_id: ui.cowId, group_id: ui.groupId },
        history,
      })
      setEntries((prev) => [...prev, { role: 'assistant', text: reply.reply_markdown, ts: new Date().toISOString(), reply }])
    } catch {
      setEntries((prev) => [...prev, { role: 'assistant', text: 'Агент недоступен. Повторите запрос.', ts: new Date().toISOString() }])
    } finally {
      setLoading(false)
    }
  }

  const clear = async () => {
    await agentApi.clearHistory().catch(() => {})
    setEntries([])
  }

  const quickByContext = useMemo(() => {
    if (ui.page === 'groups' || ui.groupId) {
      return [
        { label: 'Причины недобора', q: 'Почему группа не добирает план по молоку? Разбери причины', mode: 'chat' as const },
        { label: 'План осмотра группы', q: 'Составь план осмотра группы на сегодня', mode: 'chat' as const },
      ]
    }
    if (ui.cowId) {
      return [
        { label: 'Отчёт за 7 дней', q: 'Сформируй отчёт по этой корове за неделю', mode: 'weekly_report' as const },
        { label: 'Почему падает надой?', q: 'Почему у коровы может падать надой? Сопоставь с данными', mode: 'chat' as const },
        { label: 'Сравнить с группой', q: 'Сравни биометрию коровы с показателями группы', mode: 'chat' as const },
      ]
    }
    return [
      { label: 'Кого смотреть сегодня?', q: 'Кого сегодня смотреть в первую очередь по всему стаду?', mode: 'chat' as const },
      { label: 'Сводка по стаду', q: 'Дай сводку по всему стаду', mode: 'chat' as const },
      { label: 'Разбери проблемную корову', q: 'Возьми самую проблемную корову и сделай короткий разбор за неделю', mode: 'weekly_report' as const },
    ]
  }, [ui.page, ui.cowId, ui.groupId])

  return (
    <aside className="fixed md:static inset-0 z-40 md:z-auto w-full md:w-[360px] shrink-0 border-l border-line bg-white flex flex-col">
      {/* Шапка */}
      <div className="h-11 shrink-0 border-b border-line flex items-center justify-between px-4">
        <span className="label">ИИ-Ветеринар</span>
        <div className="flex items-center rounded-md border border-line p-0.5 gap-0.5">
          <button
            onClick={() => setTab('alerts')}
            className={'h-7 px-2 rounded text-[12px] font-medium inline-flex items-center gap-1.5 ' + (tab === 'alerts' ? 'bg-active text-ink' : 'text-sub hover:text-ink')}
          >
            Алерты
            {alerts.length > 0 && <span className="w-1.5 h-1.5 rounded-full bg-crit" />}
          </button>
          <button
            onClick={() => setTab('agent')}
            className={'h-7 px-2 rounded text-[12px] font-medium ' + (tab === 'agent' ? 'bg-active text-ink' : 'text-sub hover:text-ink')}
          >
            Агент
          </button>
          <button onClick={onClose} className="h-7 w-7 rounded text-meta hover:text-ink inline-flex items-center justify-center md:hidden">
            <PanelRightClose size={14} strokeWidth={1.6} />
          </button>
        </div>
      </div>

      {/* Контекстная строка */}
      <div className="shrink-0 bg-surface border-b border-line px-3 py-1.5 text-[11px] text-sub truncate">
        Контекст: {ui.contextLabel}
      </div>

      {tab === 'alerts' ? (
        <>
          <div className="flex-1 min-h-0 overflow-y-auto">
            {alerts.length === 0 && (
              <div className="px-4 py-4 text-[13px] text-meta">Необработанных алертов нет.</div>
            )}
            {alerts.map((a) => (
              <div key={a.id} className="h-11 border-b border-line px-4 flex items-center gap-2.5 hover:bg-surface">
                <StatusDot level={SEV_DOT[a.severity] ?? 'ok'} />
                <span className="mono text-[12.5px] font-medium w-12 shrink-0">{a.cow_id ? `#${a.cow_id}` : '—'}</span>
                <span className="text-[12.5px] flex-1 min-w-0 truncate">{a.title}</span>
                <span className="mono text-[11px] text-meta shrink-0">{fmtClockSec(a.created_at)}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    mlApi.ack(a.id!).then(() => setAlerts((prev) => prev.filter((x) => x.id !== a.id))).catch(() => {})
                  }}
                  className="h-6 px-1.5 text-[11px] font-medium rounded border border-line hover:bg-white shrink-0"
                >
                  В работу
                </button>
              </div>
            ))}
          </div>
          <div className="shrink-0 border-t border-line p-2.5">
            <button
              onClick={() => setTab('agent')}
              className="h-8 px-3 text-[12.5px] font-medium rounded-md bg-forest text-white w-full"
            >
              Сформировать отчёт за 7 дней →
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="shrink-0 border-b border-line bg-surface p-2 flex gap-1.5 flex-wrap">
            {quickByContext.map((q) => (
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

          <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto">
            {entries.length === 0 && (
              <div className="px-4 py-4 text-[13px] text-meta">
                Спросите про любую корову или всё стадо — агент сам найдёт данные.
              </div>
            )}
            {entries.map((e, i) => <EntryView key={i} e={e} onOpenCowByTag={onOpenCowByTag} />)}
            {loading && (
              <div className="px-4 py-2.5 border-b border-line text-[12px] text-meta">
                Агент собирает данные (стадо · история · регламенты)…
              </div>
            )}
          </div>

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
              placeholder={ui.cowId ? `Запрос по ${cowTag ?? '#' + ui.cowId} или по стаду…` : 'Вопрос по стаду…'}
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
              {loading ? 'Сбор…' : 'Отправить'}
            </button>
          </div>
        </>
      )}
    </aside>
  )
}
