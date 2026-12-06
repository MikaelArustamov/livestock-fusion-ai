import { useEffect, useMemo, useRef, useState } from 'react'
import { Copy, MessageSquareText, PanelRightClose, Trash2 } from 'lucide-react'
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
  /** Результат отправки SMS-отчёта ветеринару. */
  sms?: { status: string; text: string; phone: string | null }
}

/** Разбивает текст на части, делая #ID коров кликабельными. */
function Linkify({ text }: { text: string }) {
  const { openCowByTag } = useUi()
  const parts = text.split(/(#\d{1,3})/g)
  return (
    <>
      {parts.map((part, i) =>
        /^#\d{1,3}$/.test(part) ? (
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
        if (t.startsWith('## ')) return <div key={i} className="label mt-1.5">{t.slice(3)}</div>
        if (/^[-*] /.test(t)) {
          return (
            <div key={i} className="text-[14px] leading-relaxed pl-3 flex gap-1.5">
              <span className="text-meta">·</span>
              <span><Linkify text={clean.slice(2)} /></span>
            </div>
          )
        }
        if (/^\d+\.\s/.test(t)) {
          return <div key={i} className="text-[14px] leading-relaxed pl-3"><Linkify text={clean} /></div>
        }
        return <p key={i} className="text-[14px] leading-relaxed"><Linkify text={clean} /></p>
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
      <div className="px-4 py-1.5 flex justify-end">
        <div className="max-w-[85%] bg-surface rounded-2xl rounded-br-md px-4 py-2.5">
          <p className="text-[14px] leading-relaxed">{e.text}</p>
        </div>
      </div>
    )
  }
  const r = e.reply
  return (
    <div className="px-4 py-1.5">
      <div className="max-w-[96%] card rounded-2xl rounded-bl-md px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="text-[12px] font-medium text-brand">ИИ-Ветеринар</span>
          <span className="text-[11.5px] text-meta">{fmtClockSec(e.ts)}</span>
          {r && (
            <span className="text-[11px] font-medium px-2 py-[1px] rounded-full bg-surface text-sub ml-auto">
              {r.engine === 'groq_agent' ? 'ИИ · онлайн' : 'Офлайн-режим'}
            </span>
          )}
        </div>
        {r ? (
          <>
            <div className="mt-1.5"><Md text={r.reply_markdown} /></div>
            {r.report_card && <ReportCardView card={r.report_card} />}
            {r.tools_used.length > 0 && (
              <div className="mono text-[11.5px] text-meta mt-2.5">
                Инструменты: {r.tools_used.map((t) => TOOL_LABELS[t] ?? t).join(' · ')}
              </div>
            )}
            {r.sources.length > 0 && (
              <div className="mt-2 flex gap-1.5 flex-wrap">
                {r.sources.map((s) => (
                  <span key={s} className="mono text-[11px] text-meta bg-surface rounded-full px-2.5 py-[2px]">{s}</span>
                ))}
              </div>
            )}
          </>
        ) : (
          <p className="text-[14px] leading-relaxed mt-1"><Linkify text={e.text} /></p>
        )}
        {e.sms && (
          <div className="mt-2 border border-line rounded-2xl overflow-hidden">
            <div className="px-3.5 py-2 bg-surface text-[12px] font-medium text-sub">
              {e.sms.status === 'sent'
                ? `Отправлено по SMS${e.sms.phone ? ` → ${e.sms.phone}` : ''}`
                : 'SMS-шлюз не настроен — готовый текст отчёта:'}
            </div>
            <p className="px-3.5 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap">{e.sms.text}</p>
            <div className="px-3.5 pb-3 flex gap-2">
              <button
                onClick={() => navigator.clipboard.writeText(e.sms!.text).catch(() => {})}
                className="h-8 px-3.5 text-[12.5px] font-medium rounded-full border border-line hover:bg-surface inline-flex items-center gap-1.5"
              >
                <Copy size={12} strokeWidth={1.6} /> Копировать
              </button>
              {e.sms.status !== 'sent' && (
                <a
                  href={`sms:${e.sms.phone ?? ''}${/iPhone|Android/.test(navigator.userAgent) ? '&' : '?'}body=${encodeURIComponent(e.sms.text)}`}
                  className="h-8 px-3.5 text-[12.5px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover inline-flex items-center gap-1.5"
                >
                  Открыть в SMS
                </a>
              )}
            </div>
          </div>
        )}
      </div>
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

  // Дедупликация алертов: одна строка на корову+тип, со счётчиком повторов
  const groupedAlerts = useMemo(() => {
    const map = new Map<string, { alert: Alert; ids: number[] }>()
    for (const a of alerts) {
      const key = `${a.cow_id ?? '—'}|${a.anomaly_type}|${a.title.slice(0, 28)}`
      const g = map.get(key)
      if (g) g.ids.push(a.id!)
      else map.set(key, { alert: a, ids: [a.id!] })
    }
    return [...map.values()]
  }, [alerts])

  // SMS-отчёт ветеринару по больной корове
  const [smsBusy, setSmsBusy] = useState(false)
  const sendVetSms = async () => {
    const target = ui.cowId ?? alerts.find((a) => a.cow_id)?.cow_id ?? null
    if (!target) {
      setEntries((prev) => [...prev, {
        role: 'assistant',
        text: 'Нет коровы для отчёта: откройте карточку коровы или дождитесь алерта.',
        ts: new Date().toISOString(),
      }])
      setTab('agent')
      return
    }
    setSmsBusy(true)
    setTab('agent')
    setEntries((prev) => [...prev, {
      role: 'user', text: `Собери отчёт по корове #${target} и отправь ветеринару`, ts: new Date().toISOString(),
    }])
    try {
      const res = await agentApi.vetSms(target)
      setEntries((prev) => [...prev, {
        role: 'assistant',
        text: res.status === 'sent'
          ? 'Отчёт собран и отправлен ветеринару по SMS.'
          : res.status === 'no_phone'
          ? 'Отчёт собран. Телефон ветеринара не задан (VET_PHONE в .env) — текст ниже, можно отправить вручную.'
          : 'Отчёт собран. SMS-шлюз не настроен (SMSAERO_*/SMSC_* в .env) — отправьте текст вручную или с телефона:',
        ts: new Date().toISOString(),
        sms: { status: res.status, text: res.text, phone: res.phone },
      }])
    } catch {
      setEntries((prev) => [...prev, {
        role: 'assistant', text: 'Не удалось собрать отчёт. Повторите позже.', ts: new Date().toISOString(),
      }])
    } finally {
      setSmsBusy(false)
    }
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
    <aside className="fixed md:static inset-0 z-40 md:z-auto w-full md:w-[380px] shrink-0 border-l border-line bg-white flex flex-col">
      {/* Шапка */}
      <div className="h-16 shrink-0 border-b border-line flex items-center justify-between px-5">
        <span className="text-[15px] font-semibold">ИИ-Ветеринар</span>
        <div className="flex items-center rounded-full border border-line bg-surface p-1 gap-0.5">
          <button
            onClick={() => setTab('alerts')}
            className={'h-8 px-3.5 rounded-full text-[13px] font-medium inline-flex items-center gap-1.5 ' + (tab === 'alerts' ? 'bg-white text-ink shadow-[0_1px_4px_rgba(20,23,21,0.08)]' : 'text-sub hover:text-ink')}
          >
            Алерты
            {alerts.length > 0 && <span className="w-1.5 h-1.5 rounded-full bg-crit" />}
          </button>
          <button
            onClick={() => setTab('agent')}
            className={'h-8 px-3.5 rounded-full text-[13px] font-medium ' + (tab === 'agent' ? 'bg-white text-ink shadow-[0_1px_4px_rgba(20,23,21,0.08)]' : 'text-sub hover:text-ink')}
          >
            Агент
          </button>
          <button onClick={onClose} className="h-8 w-8 rounded-full text-meta hover:text-ink inline-flex items-center justify-center md:hidden">
            <PanelRightClose size={14} strokeWidth={1.6} />
          </button>
        </div>
      </div>

      {/* Контекстная строка */}
      <div className="shrink-0 px-5 py-2.5 text-[12.5px] text-sub truncate border-b border-line">
        Контекст: {ui.contextLabel}
      </div>

      {tab === 'alerts' ? (
        <>
          <div className="flex-1 min-h-0 overflow-y-auto">
            {groupedAlerts.length === 0 && (
              <div className="px-5 py-5 text-[14px] text-sub">Необработанных алертов нет.</div>
            )}
            {groupedAlerts.map(({ alert: a, ids }) => (
              <div key={a.id} className="py-3 border-b border-line px-5 flex items-center gap-3 hover:bg-surface">
                <StatusDot level={SEV_DOT[a.severity] ?? 'ok'} />
                <span className="mono text-[13px] font-medium w-14 shrink-0">{a.cow_id ? `#${a.cow_id}` : '—'}</span>
                <span className="text-[13.5px] flex-1 min-w-0 truncate">{a.title}</span>
                {ids.length > 1 && (
                  <span className="text-[11px] font-medium px-2 py-[1px] rounded-full bg-surface text-sub shrink-0">×{ids.length}</span>
                )}
                <span className="mono text-[11.5px] text-meta shrink-0">{fmtClockSec(a.created_at)}</span>
                <button
                  onClick={(e) => {
                    e.stopPropagation()
                    Promise.all(ids.map((id) => mlApi.ack(id).catch(() => {})))
                      .then(() => setAlerts((prev) => prev.filter((x) => !ids.includes(x.id!))))
                      .catch(() => {})
                  }}
                  className="h-8 px-3 text-[12px] font-medium rounded-full border border-line hover:bg-white shrink-0"
                >
                  В работу
                </button>
              </div>
            ))}
          </div>
          <div className="shrink-0 border-t border-line p-4">
            <button
              onClick={() => setTab('agent')}
              className="h-11 px-5 text-[14px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover w-full"
            >
              Сформировать отчёт за 7 дней →
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="shrink-0 border-b border-line px-4 py-3 flex flex-col gap-2.5">
            <div>
              <div className="text-[11.5px] font-medium text-meta mb-1.5">Быстрые вопросы</div>
              <div className="flex gap-2 flex-wrap">
                {quickByContext.map((q) => (
                  <button
                    key={q.label}
                    onClick={() => send(q.q, q.mode)}
                    disabled={loading}
                    className="h-9 px-4 text-[13px] font-medium rounded-full border border-line bg-white text-sub hover:text-ink hover:bg-surface disabled:opacity-40"
                  >
                    {q.label}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <div className="text-[11.5px] font-medium text-meta mb-1.5">Действия</div>
              <div className="flex gap-2 flex-wrap">
                <button
                  onClick={() => send('Сформируй отчёт по корове за неделю', 'weekly_report')}
                  disabled={loading || (!ui.cowId && !alerts.some((a) => a.cow_id))}
                  className="h-9 px-4 text-[13px] font-medium rounded-full border border-line bg-white text-sub hover:text-ink hover:bg-surface disabled:opacity-40"
                >
                  Отчёт за 7 дней
                </button>
                <button
                  onClick={sendVetSms}
                  disabled={smsBusy}
                  className="h-9 px-4 text-[13px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover inline-flex items-center gap-1.5 disabled:opacity-40"
                >
                  <MessageSquareText size={14} strokeWidth={1.8} />
                  {smsBusy ? 'Собираю…' : 'Отчёт ветеринару (SMS)'}
                </button>
                <button
                  onClick={clear}
                  title="Очистить контекст диалога"
                  className="h-9 w-9 ml-auto rounded-full border border-line text-meta hover:text-crit hover:border-crit inline-flex items-center justify-center"
                >
                  <Trash2 size={14} strokeWidth={1.6} />
                </button>
              </div>
            </div>
          </div>

          <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto py-2">
            {entries.length === 0 && (
              <div className="px-5 py-5 text-[14px] text-sub leading-relaxed">
                Спросите про любую корову или всё стадо — агент сам найдёт данные.
              </div>
            )}
            {entries.map((e, i) => <EntryView key={i} e={e} onOpenCowByTag={onOpenCowByTag} />)}
            {loading && (
              <div className="px-5 py-2.5 text-[13px] text-meta">
                Агент собирает данные (стадо · история · регламенты)…
              </div>
            )}
          </div>

          <div className="shrink-0 border-t border-line p-4 flex gap-2.5">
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
              className="h-11 flex-1 px-4 rounded-full bg-surface border border-line text-[14px] outline-none focus:border-brand placeholder:text-meta"
            />
            <button
              onClick={() => {
                send(input)
                setInput('')
              }}
              disabled={loading || !input.trim()}
              className="h-11 px-5 rounded-full bg-brand text-white text-[14px] font-medium hover:bg-brand-hover disabled:opacity-40"
            >
              {loading ? 'Сбор…' : 'Отправить'}
            </button>
          </div>
        </>
      )}
    </aside>
  )
}
