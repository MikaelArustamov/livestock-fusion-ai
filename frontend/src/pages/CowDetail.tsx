import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronLeft } from 'lucide-react'
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceArea, ReferenceLine, ReferenceDot, ResponsiveContainer,
} from 'recharts'
import { api, type CowDetail } from '../api'
import { fmtClockSec, fmtDateTime, parseTs, stripMd, healthScore, QUALITY_LABELS, QUALITY_STYLES } from '../utils'
import { BtnOutline, SevTag, TopBar } from '../components/Shell'
import { mlApi, type Alert } from '../mlApi'
import { AgentPanel } from '../components/AgentPanel'
import { useMl } from '../mlProvider'

type Range = 300 | 900 // 5м / 15м

export function CowDetailPage({ cowId, onBack }: { cowId: number; onBack: () => void }) {
  const [detail, setDetail] = useState<CowDetail | null>(null)
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [range, setRange] = useState<Range>(300)
  const [hrSeries, setHrSeries] = useState<{ ts: number; bpm: number }[]>([])
  const [checked, setChecked] = useState<Set<number>>(new Set())
  const [chat, setChat] = useState<{ role: 'user' | 'assistant'; text: string; actions?: string[]; source?: string; mode?: string }[]>([])
  const [chatBusy, setChatBusy] = useState(false)
  const [question, setQuestion] = useState('')
  const timer = useRef<ReturnType<typeof setInterval> | null>(null)
  const { alertsVersion } = useMl()
  const [panelTab, setPanelTab] = useState<'alerts' | 'agent'>('alerts')

  const load = useCallback(() => {
    api.cow(cowId).then(setDetail).catch(() => {})
  }, [cowId])

  useEffect(() => {
    load()
    mlApi.alerts({ cow_id: cowId }).then(setAlerts).catch(() => {})
  }, [load, cowId, alertsVersion])

  // Живой пульс: опрос 1.7 с
  useEffect(() => {
    const poll = () => {
      api.cow(cowId).then((d) => {
        setDetail(d)
        setHrSeries(
          d.timeline
            .filter((p) => p.metric_type === 'heart_rate' && p.value !== null)
            .slice(-60)
            .map((p) => ({ ts: parseTs(p.timestamp).getTime(), bpm: p.value as number })),
        )
      }).catch(() => {})
    }
    poll()
    timer.current = setInterval(poll, 1700)
    return () => {
      if (timer.current) clearInterval(timer.current)
    }
  }, [cowId])

  const activeAlert = useMemo(
    () => alerts.find((a) => !a.is_acknowledged) ?? alerts[0] ?? null,
    [alerts],
  )

  const hrWindowed = useMemo(() => {
    const cutoff = Date.now() - range * 1000
    const windowed = hrSeries.filter((p) => p.ts >= cutoff)
    // если в окне меньше 2 точек (давно не было пакетов) — показываем всю доступную историю
    return windowed.length >= 2 ? windowed : hrSeries.slice(-40)
  }, [hrSeries, range])

  const currentHr = hrSeries.length > 0 ? hrSeries[hrSeries.length - 1].bpm : null
  const hrAlarm = currentHr !== null && currentHr > 105
  const score = healthScore(alerts.filter((a) => !a.is_acknowledged))
  const latest = detail?.timeline.filter((p) => p.metric_type === 'temperature' || p.metric_type === 'activity' || p.metric_type === 'rumination') ?? []

  const temp = latest.find((p) => p.metric_type === 'temperature')
  const activity = latest.find((p) => p.metric_type === 'activity')
  const cvEvent = detail?.confirmed_passages[0]
  const cameraLine = detail?.timeline.find((p) => p.camera_event)

  const ask = async (q: string) => {
    const text = q.trim()
    if (!text || chatBusy) return
    setChatBusy(true)
    setChat((prev) => [...prev, { role: 'user', text }])
    try {
      const history = chat.slice(-4).map((m) => ({ role: m.role, content: m.text }))
      const res = await mlApi.ask(cowId, text, history)
      setChat((prev) => [
        ...prev,
        { role: 'assistant', text: stripMd(res.summary), actions: res.recommended_actions.map(stripMd), source: res.protocol_source, mode: res.llm_mode },
      ])
    } finally {
      setChatBusy(false)
    }
  }

  const toggle = (i: number) => {
    setChecked((prev) => {
      const next = new Set(prev)
      if (next.has(i)) next.delete(i)
      else next.add(i)
      return next
    })
  }

  return (
    <div className="flex flex-col h-full">
      <TopBar title="">
        <div className="flex items-center gap-2.5 flex-1 min-w-0">
          <button onClick={onBack} className="h-8 px-2 rounded-md hover:bg-surface inline-flex items-center gap-1 text-[13px] text-sub hover:text-ink">
            <ArrowLeft size={14} strokeWidth={1.6} /> Стадо
          </button>
          <ChevronLeft size={13} strokeWidth={1.6} className="text-meta -ml-1 rotate-180" />
          <span className="mono text-[14px] font-medium">{detail?.tag_number ?? `#${cowId}`}</span>
          {activeAlert && <SevTag severity={activeAlert.severity} />}
          <span className="text-[13px] text-sub">{detail?.name}</span>
          <span className="ml-auto flex items-center gap-4">
            <span className="text-[13px] text-sub">
              Здоровье <b className="mono text-ink tabular">{score}/100</b>
            </span>
            <span className="flex items-center gap-1.5 text-[13px] text-sub">
              Пульс
              <span className={'w-1.5 h-1.5 rounded-full bg-ok ' + (currentHr ? 'animate-[pulseDot_1.2s_infinite]' : '')} />
              <b className={'mono tabular ' + (hrAlarm ? 'text-crit' : 'text-ink')}>
                LIVE {currentHr ?? '—'} bpm
              </b>
            </span>
          </span>
        </div>
      </TopBar>

      <div className="flex-1 min-h-0 flex">
        {/* Левая часть */}
        <div className="flex-1 min-w-0 flex flex-col">
          {/* График пульса */}
          <div className="border-b border-line px-4 pt-3 pb-1">
            <div className="flex items-center justify-between mb-1">
              <span className="label">Биометрия пульса (BLE · LIVE)</span>
              <div className="flex gap-1">
                {([300, 900] as Range[]).map((r) => (
                  <button
                    key={r}
                    onClick={() => setRange(r)}
                    className={'h-6 px-2 rounded text-[12px] font-medium mono ' + (range === r ? 'bg-active text-ink' : 'text-sub hover:text-ink')}
                  >
                    {r / 60}м
                  </button>
                ))}
              </div>
            </div>
            <div className="h-52">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={hrWindowed} margin={{ top: 8, right: 28, left: -14, bottom: 0 }}>
                  <CartesianGrid stroke="#F0F0ED" vertical={false} />
                  <XAxis
                    dataKey="ts"
                    type="number"
                    scale="time"
                    domain={['dataMin', 'dataMax']}
                    tickFormatter={(v) => new Date(v).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                    tick={{ fontSize: 11, fill: '#8C938E' }}
                    axisLine={{ stroke: '#E6E6E3' }}
                    tickLine={false}
                  />
                  <YAxis
                    domain={[40, 'dataMax + 15']}
                    tick={{ fontSize: 11, fill: '#8C938E' }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(v) => String(v)}
                  />
                  <Tooltip
                    labelFormatter={(v) => new Date(Number(v)).toLocaleTimeString('ru-RU')}
                    contentStyle={{ background: '#fff', border: '1px solid #E6E6E3', borderRadius: 6, fontSize: 12 }}
                    formatter={(v) => [`${v} bpm`, 'Пульс']}
                  />
                  <ReferenceArea y1={50} y2={90} fill="#16A34A" fillOpacity={0.06} />
                  <ReferenceLine y={105} stroke="#DC2626" strokeDasharray="3 3" />
                  <Line type="monotone" dataKey="bpm" stroke="#132A22" strokeWidth={1.75} dot={false} isAnimationActive={false} />
                  {hrWindowed.length > 0 && (() => {
                    const last = hrWindowed[hrWindowed.length - 1]
                    return (
                      <ReferenceDot
                        x={last.ts} y={last.bpm} r={4}
                        fill={last.bpm > 105 ? '#DC2626' : '#16A34A'}
                        stroke="#fff" strokeWidth={1.5}
                      />
                    )
                  })()}
                </LineChart>
              </ResponsiveContainer>
            </div>
            <div className="flex items-center gap-4 pb-1.5 mono text-[11px] text-meta">
              <span>Норма 50–90</span>
              <span className="text-crit">Порог 105</span>
              <span>Сейчас: {currentHr ?? '—'} bpm</span>
            </div>
          </div>

          {/* Три метрики */}
          <div className="grid grid-cols-3 divide-x divide-line border-b border-line shrink-0">
            <div className="px-4 py-2.5">
              <div className="label">Температура</div>
              <div className="text-[16px] font-semibold tabular">
                {temp?.value ?? '—'} <span className="text-[12px] font-normal text-meta">°C</span>
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="label">Активность</div>
              <div className="text-[16px] font-semibold tabular">
                {activity?.value ?? '—'} <span className="text-[12px] font-normal text-meta">ед</span>
              </div>
            </div>
            <div className="px-4 py-2.5">
              <div className="label">Камера (CV)</div>
              <div className="text-[13px] font-medium">
                {cameraLine?.camera_event ?? (cvEvent ? cvEvent.description : 'Проходов нет')}
              </div>
            </div>
          </div>

          {/* Лента событий */}
          <div className="flex-1 min-h-0 overflow-y-auto">
            <div className="h-8 bg-surface border-b border-line flex items-center px-4">
              <span className="label">Лента событий (CV + телеметрия)</span>
            </div>
            <table className="w-full">
              <tbody>
                {[...latest].reverse().slice(0, 30).map((p, i) => (
                  <tr key={i} className="h-9 border-b border-line hover:bg-surface">
                    <td className="mono text-[12px] text-meta px-4 w-24">{fmtClockSec(p.timestamp)}</td>
                    <td className="px-4 w-16">
                      <span className="text-[11px] font-medium text-sub border border-line rounded px-1.5 py-[1px]">
                        {p.source === 'camera' ? 'CV' : 'BLE'}
                      </span>
                    </td>
                    <td className="mono text-[12px] px-4">{p.metric_type}</td>
                    <td className="mono text-[12.5px] px-4">{p.value ?? '—'} {p.unit}</td>
                    <td className="px-4 text-right">
                      <span className={`text-[11px] px-1.5 py-[1px] rounded border ${QUALITY_STYLES[p.quality_status] ?? ''}`}>
                        {QUALITY_LABELS[p.quality_status]}
                      </span>
                      {p.is_test && (
                        <span className="ml-1.5 text-[11px] px-1.5 py-[1px] rounded border border-line text-meta">ТЕСТ</span>
                      )}
                    </td>
                  </tr>
                ))}
                {latest.length === 0 && (
                  <tr><td className="px-4 py-6 text-[13px] text-meta">Событий пока нет</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Правая панель: ИИ-ветеринар */}
        <div className="w-full md:w-[380px] shrink-0 border-t md:border-t-0 md:border-l border-line flex flex-col min-h-0">
          <div className="h-11 shrink-0 border-b border-line flex items-center justify-between px-4">
            <span className="label">ИИ-Ветеринар</span>
            <div className="flex items-center rounded-md border border-line p-0.5 gap-0.5">
              <button
                onClick={() => setPanelTab('alerts')}
                className={'h-7 px-2 rounded text-[12px] font-medium inline-flex items-center gap-1.5 ' +
                  (panelTab === 'alerts' ? 'bg-active text-ink' : 'text-sub hover:text-ink')}
              >
                Алерты
                {alerts.some((a) => !a.is_acknowledged) && <span className="w-1.5 h-1.5 rounded-full bg-crit" />}
              </button>
              <button
                onClick={() => setPanelTab('agent')}
                className={'h-7 px-2 rounded text-[12px] font-medium ' +
                  (panelTab === 'agent' ? 'bg-active text-ink' : 'text-sub hover:text-ink')}
              >
                Агент · Отчёты
              </button>
            </div>
          </div>

          <div className={'flex-1 min-h-0 ' + (panelTab === 'alerts' ? 'overflow-y-auto px-4 py-3 flex flex-col gap-4' : 'hidden')}>
            {activeAlert && (
              <>
                <div>
                  <div className="flex items-center gap-2">
                    <SevTag severity={activeAlert.severity} />
                    <span className="mono text-[12px] text-meta">{fmtDateTime(activeAlert.created_at)}</span>
                  </div>
                  <h3 className="text-[14px] font-medium mt-1.5">{activeAlert.title}</h3>
                </div>

                <div>
                  <div className="label mb-1">Причина</div>
                  <p className="text-[13px] leading-5 text-sub">{stripMd(activeAlert.probable_cause || activeAlert.summary)}</p>
                </div>

                <div>
                  <div className="label mb-1">План действий</div>
                  <ul className="flex flex-col gap-1.5">
                    {activeAlert.recommended_actions.map((act, i) => (
                      <li key={i}>
                        <button onClick={() => toggle(i)} className="flex items-start gap-2 text-left w-full group">
                          <span
                            className={
                              'mt-[2px] w-3.5 h-3.5 rounded-[3px] border shrink-0 flex items-center justify-center text-[9px] ' +
                              (checked.has(i) ? 'bg-forest border-forest text-white' : 'border-line group-hover:border-meta')
                            }
                          >
                            {checked.has(i) ? '✓' : ''}
                          </span>
                          <span className={'text-[13px] leading-5 ' + (checked.has(i) ? 'text-meta line-through' : 'text-ink')}>
                            {act}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>

                <div className="mono text-[11px] text-meta bg-surface border border-line rounded-md px-2 py-1 self-start">
                  {activeAlert.protocol_source}
                </div>

                <details className="border-t border-line pt-2">
                  <summary className="text-[12px] text-sub cursor-pointer hover:text-ink select-none">
                    Технические детали ML
                  </summary>
                  <table className="mt-2 w-full text-[12px]">
                    <tbody>
                      {Object.entries(activeAlert.raw_metrics ?? {}).filter(([k]) => !k.startsWith('_')).map(([k, v]) => (
                        <tr key={k} className="border-b border-line-soft last:border-0">
                          <td className="mono py-1 text-meta">{k}</td>
                          <td className="mono py-1 text-right tabular">{String(v)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              </>
            )}

            {panelTab === 'alerts' && (
            <div className="border-t border-line pt-3">
              <button
                onClick={() => {
                  setPanelTab('agent')
                  ask('Сформируй отчёт по корове за неделю')
                }}
                className="h-8 px-3 text-[12.5px] font-medium rounded-md bg-forest text-white w-full"
              >
                Сформировать отчёт за 7 дней →
              </button>
            </div>
            )}
            {chat.length > 0 && (
              <div className="flex flex-col gap-2.5 border-t border-line pt-3">
                <span className="label">Диалог с ассистентом</span>
                {chat.map((m, i) =>
                  m.role === 'user' ? (
                    <div key={i} className="flex justify-end">
                      <span className="text-[12.5px] text-sub bg-surface border border-line rounded-md px-2.5 py-1.5 max-w-[85%]">
                        {m.text}
                      </span>
                    </div>
                  ) : (
                    <div key={i} className="border-l-2 border-line pl-3 py-0.5">
                      <p className="text-[13px] leading-5">{m.text}</p>
                      {m.actions && m.actions.length > 0 && (
                        <ul className="mt-1.5 list-decimal pl-4 text-[12.5px] text-sub flex flex-col gap-0.5">
                          {m.actions.map((act, j) => <li key={j}>{act}</li>)}
                        </ul>
                      )}
                      {m.source && (
                        <div className="mono text-[10.5px] text-meta mt-1">
                          {m.source}{m.mode === 'groq_rag' ? ' · Groq RAG' : ' · Qdrant'}
                        </div>
                      )}
                    </div>
                  ),
                )}
                {chatBusy && (
                  <div className="text-[12px] text-meta">Ассистент формирует ответ…</div>
                )}
              </div>
            )}
          </div>

          {panelTab === 'agent' && (
            <AgentPanel cowId={cowId} tag={detail?.tag_number ?? `#${cowId}`} />
          )}

          {/* Закреплённый инпут + чипы (вкладка Алерты) */}
          {panelTab === 'alerts' && (
          <div className="shrink-0 border-t border-line p-3 flex flex-col gap-2">
            <div className="flex gap-1.5 flex-wrap">
              {['Оцени текущий риск', 'Почему вырос пульс?', 'План действий'].map((q) => (
                <button
                  key={q}
                  onClick={() => ask(q)}
                  disabled={chatBusy}
                  className="h-7 px-2 text-[12px] font-medium rounded-md border border-line text-sub hover:bg-surface hover:text-ink disabled:opacity-40"
                >
                  {q}
                </button>
              ))}
            </div>
            <div className="flex gap-2">
              <input
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    ask(question)
                    setQuestion('')
                  }
                }}
                placeholder="Спросить ассистента…"
                className="h-8 flex-1 px-2.5 rounded-md bg-surface border border-line text-[13px] outline-none focus:border-meta placeholder:text-meta"
              />
              <button
                onClick={() => {
                  ask(question)
                  setQuestion('')
                }}
                disabled={chatBusy || !question.trim()}
                className="h-8 px-3 text-[13px] font-medium rounded-md bg-forest text-white hover:opacity-90 disabled:opacity-40"
              >
                ↵
              </button>
            </div>
          </div>
          )}
        </div>
      </div>
    </div>
  )
}
