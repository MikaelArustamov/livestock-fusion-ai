import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Search, Send, HeartPulse, Sparkles } from 'lucide-react'
import { api, type Cow, type CowDetail } from '../api'
import { fmtDateTime, METRIC_LABELS, QUALITY_LABELS, QUALITY_STYLES } from '../utils'
import { mlApi, type Alert, type AskResult } from '../mlApi'
import { useMl } from '../mlProvider'

export function AnimalsPage({ initialCowId }: { initialCowId?: number | null }) {
  const [search, setSearch] = useState('')
  const [cows, setCows] = useState<Cow[]>([])
  const [selected, setSelected] = useState<CowDetail | null>(null)

  const select = useCallback(async (id: number) => {
    setSelected(null)
    const detail = await api.cow(id).catch(() => null)
    setSelected(detail)
  }, [])

  useEffect(() => {
    const t = setTimeout(() => api.cows(search).then(setCows).catch(() => {}), 250)
    return () => clearTimeout(t)
  }, [search])

  useEffect(() => {
    if (initialCowId) {
      select(initialCowId)
      return
    }
    if (cows.length > 0 && !selected) select(cows[0].id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cows, initialCowId])

  return (
    <div>
      <h1 className="text-[28px] font-bold tracking-tight">Животные</h1>
      <div className="relative mt-4 max-w-md">
        <Search size={16} className="absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" />
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Поиск по номеру, например #1042"
          className="w-full bg-white border border-line rounded-xl pl-10 pr-4 py-2.5 text-[14px] outline-none focus:border-forest"
        />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[minmax(340px,480px)_1fr] gap-4 mt-4 items-start">
        <div className="bg-white border border-line rounded-2xl overflow-hidden">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="text-left text-muted border-b border-line">
                <th className="font-medium px-4 py-3">Номер</th>
                <th className="font-medium px-4 py-3">Кличка</th>
                <th className="font-medium px-4 py-3 hidden sm:table-cell">Группа</th>
              </tr>
            </thead>
            <tbody>
              {cows.map((c) => (
                <tr
                  key={c.id}
                  onClick={() => select(c.id)}
                  className={
                    'cursor-pointer border-b border-line/60 last:border-0 ' +
                    (selected?.id === c.id ? 'bg-accent-soft/25' : 'hover:bg-cream')
                  }
                >
                  <td className="px-4 py-3 font-semibold">{c.tag_number}</td>
                  <td className="px-4 py-3">{c.name}</td>
                  <td className="px-4 py-3 text-muted hidden sm:table-cell">{c.group_name}</td>
                </tr>
              ))}
              {cows.length === 0 && (
                <tr>
                  <td colSpan={3} className="px-4 py-6 text-center text-muted">
                    Ничего не найдено
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Карточка коровы: плавное раскрытие */}
        <div
          key={selected?.id}
          className="bg-white border border-line rounded-2xl p-5 animate-[cardIn_220ms_ease]"
          style={{ animation: 'cardIn 220ms ease' }}
        >
          {!selected ? (
            <p className="text-muted">Выберите животное в таблице</p>
          ) : (
            <CowCard detail={selected} />
          )}
        </div>
      </div>
    </div>
  )
}

function CowCard({ detail }: { detail: CowDetail }) {
  const { alertsVersion } = useMl()
  const [aiAlerts, setAiAlerts] = useState<Alert[]>([])
  const [chat, setChat] = useState<AskResult[]>([])
  const [chatBusy, setChatBusy] = useState(false)
  const [hrSeries, setHrSeries] = useState<{ ts: number; bpm: number }[]>([])
  const hrTimer = useRef<ReturnType<typeof setInterval> | null>(null)

  const loadAiAlerts = useCallback(() => {
    mlApi.alerts({ cow_id: detail.id }).then((a) => setAiAlerts(a.slice(0, 3))).catch(() => {})
  }, [detail.id])

  useEffect(() => {
    loadAiAlerts()
  }, [loadAiAlerts, alertsVersion])

  // Живой пульс: опрос каждые 1.7 сек
  useEffect(() => {
    const load = () => {
      api.cow(detail.id).then((d) => {
        const hr = d.timeline
          .filter((p) => p.metric_type === 'heart_rate' && p.value !== null)
          .slice(-20)
          .map((p) => ({ ts: new Date(p.timestamp + 'Z').getTime(), bpm: p.value as number }))
        setHrSeries(hr)
      }).catch(() => {})
    }
    load()
    hrTimer.current = setInterval(load, 1700)
    return () => {
      if (hrTimer.current) clearInterval(hrTimer.current)
    }
  }, [detail.id])

  const ask = async (question: string) => {
    if (!question.trim() || chatBusy) return
    setChatBusy(true)
    try {
      const res = await mlApi.ask(detail.id, question)
      setChat((prev) => [res, ...prev].slice(0, 4))
    } finally {
      setChatBusy(false)
    }
  }

  // Единый график: температура по времени; события камеры — референс-точки
  const chartData = useMemo(() => {
    return detail.timeline
      .filter((p) => p.metric_type === 'temperature' && p.value !== null)
      .map((p) => ({
        ts: new Date(p.timestamp + 'Z').getTime(),
        label: fmtDateTime(p.timestamp),
        temp: p.value,
        test: p.is_test,
        quality: p.quality_status,
      }))
  }, [detail])

  const testDots = chartData.filter((d) => d.test)

  const tempSeries = detail.timeline.filter((p) => p.metric_type === 'temperature').slice(-40)
  const others = detail.timeline.filter((p) => p.metric_type !== 'temperature').slice(-24)
  const currentHr = hrSeries.length > 0 ? hrSeries[hrSeries.length - 1].bpm : null
  const hrHigh = currentHr !== null && currentHr > 100

  return (
    <div>
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-[22px] font-bold leading-tight">
            {detail.tag_number} <span className="text-muted font-medium">· {detail.name}</span>
          </h2>
          <p className="text-muted text-[13px] mt-0.5">Группа: {detail.group_name || '—'}</p>
        </div>
        <div className="text-right text-[13px]">
          {detail.current_device ? (
            <>
              <div className="font-semibold">{detail.current_device.device_code}</div>
              <div className="text-muted">текущий датчик · {detail.current_device.status === 'online' ? 'онлайн' : 'связи нет'}</div>
            </>
          ) : (
            <span className="text-muted">датчик не привязан</span>
          )}
        </div>
      </div>

      {/* Живой пульс Coospo H6 */}
      <div className="mt-5 bg-forest text-white rounded-2xl p-5">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h3 className="text-[15px] font-bold flex items-center gap-2">
            <HeartPulse size={17} className="text-accent" /> Пульс в реальном времени · Coospo H6
          </h3>
          <div className="flex items-center gap-2">
            <span className={'w-2.5 h-2.5 rounded-full ' + (currentHr ? 'bg-accent' : 'bg-white/30')} style={{ animation: currentHr ? 'pulseDot 1.2s infinite' : undefined }} />
            <span className="text-[12px] text-white/70">живой поток · обновление 1.7 с</span>
          </div>
        </div>
        <div className="flex items-end gap-4 mt-2 flex-wrap">
          <div className="text-[52px] font-bold leading-none tabular-nums" style={{ color: hrHigh ? '#FCA5A5' : '#A3E635' }}>
            {currentHr ?? '—'}
            <span className="text-[16px] font-medium text-white/60 ml-2">уд/мин</span>
          </div>
          {currentHr !== null && (
            <span className={'text-[12px] font-semibold px-2.5 py-1 rounded-full mb-2 ' + (hrHigh ? 'bg-red-400/20 text-red-200' : 'bg-white/10 text-white/80')}>
              {hrHigh ? 'выше нормы (> 100)' : 'норма 55–80'}
            </span>
          )}
        </div>
        <div className="h-28 mt-3">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={hrSeries} margin={{ top: 4, right: 4, left: -22, bottom: 0 }}>
              <CartesianGrid stroke="#ffffff18" strokeDasharray="3 3" vertical={false} />
              <XAxis
                dataKey="ts"
                type="number"
                scale="time"
                domain={['dataMin', 'dataMax']}
                tickFormatter={(v) => new Date(v).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
                tick={{ fontSize: 10, fill: '#ffffff88' }}
              />
              <YAxis domain={['dataMin - 5', 'dataMax + 5']} tick={{ fontSize: 10, fill: '#ffffff88' }} />
              <Tooltip
                labelFormatter={(v) => new Date(Number(v)).toLocaleTimeString('ru-RU')}
                contentStyle={{ background: '#132A22', border: '1px solid #ffffff30', borderRadius: 10, color: '#fff', fontSize: 12 }}
                formatter={(v) => [`${v} уд/мин`, 'Пульс']}
              />
              <Line type="monotone" dataKey="bpm" stroke="#A3E635" strokeWidth={2.5} dot={{ r: 3, fill: '#A3E635' }} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Рекомендации ИИ-ветеринара */}
      <h3 className="text-[15px] font-bold mt-5 flex items-center gap-2">
        <Sparkles size={15} className="text-forest" /> Рекомендации ИИ-ветеринара
      </h3>
      {aiAlerts.length === 0 ? (
        <p className="text-muted text-[13px] mt-1">Аномалий по этой корове не зафиксировано.</p>
      ) : (
        <div className="mt-2 flex flex-col gap-2">
          {aiAlerts.map((a) => (
            <div key={a.id} className="border border-line rounded-xl p-3.5">
              <div className="flex items-center gap-2 flex-wrap">
                <span className={'text-[10.5px] font-bold px-2 py-0.5 rounded-full uppercase ' + (SEV_BADGE[a.severity] ?? 'bg-gray-200')}>
                  {a.severity}
                </span>
                <b className="text-[13.5px]">{a.title}</b>
                <span className="text-[11px] font-semibold text-forest bg-accent-soft/40 px-2 py-0.5 rounded-full">
                  {a.llm_mode === 'groq_rag' ? 'Groq RAG' : 'Qdrant Offline'}
                </span>
                <span className="text-[11px] text-muted ml-auto">протокол: {a.protocol_source}</span>
              </div>
              <p className="text-[13px] mt-1.5">{a.summary}</p>
              <ol className="mt-2 list-decimal pl-5 text-[12.5px] text-muted flex flex-col gap-0.5">
                {a.recommended_actions.map((act, i) => <li key={i}>{act}</li>)}
              </ol>
            </div>
          ))}
        </div>
      )}

      {/* Чат «Спросить ИИ-ветеринара» */}
      <h3 className="text-[15px] font-bold mt-5">Спросить ИИ-ветеринара</h3>
      <div className="flex gap-2 mt-2 flex-wrap">
        {['Оцени текущий риск', 'Почему вырос пульс?', 'План действий зоотехника'].map((q) => (
          <button
            key={q}
            onClick={() => ask(q)}
            disabled={chatBusy}
            className="text-[12.5px] font-semibold text-forest border border-line rounded-full px-3.5 py-1.5 hover:border-forest disabled:opacity-50"
          >
            {q}
          </button>
        ))}
      </div>
      <AskInput onAsk={ask} busy={chatBusy} />
      {chat.map((c, i) => (
        <div key={i} className="mt-2.5 border border-line rounded-xl p-3.5 bg-cream/60">
          <div className="flex items-center gap-2 flex-wrap">
            <b className="text-[13px]">{c.title}</b>
            <span className="text-[11px] font-semibold text-forest bg-accent-soft/40 px-2 py-0.5 rounded-full">
              {c.llm_mode === 'groq_rag' ? 'Groq RAG' : 'Qdrant Offline'}
            </span>
            <span className="text-[11px] text-muted">протокол: {c.protocol_source}</span>
          </div>
          <p className="text-[13px] mt-1">{c.summary}</p>
          <ol className="mt-1.5 list-decimal pl-5 text-[12.5px] text-muted flex flex-col gap-0.5">
            {c.recommended_actions.map((act, j) => <li key={j}>{act}</li>)}
          </ol>
        </div>
      ))}

      {/* Подтверждённые проходы */}
      <h3 className="text-[15px] font-bold mt-5">Подтверждённые проходы</h3>
      {detail.confirmed_passages.length === 0 ? (
        <p className="text-muted text-[13px] mt-1">
          Пока нет проходов с подтверждённой визуальной меткой (неподтверждённые остаются в общей ленте фермы)
        </p>
      ) : (
        <ul className="mt-2 flex flex-col gap-1.5">
          {detail.confirmed_passages.map((p, i) => (
            <li key={i} className="text-[13.5px] px-3 py-2 bg-green-50 rounded-lg">
              {fmtDateTime(p.timestamp)} — {p.description}
            </li>
          ))}
        </ul>
      )}

      {/* Единый график показаний + события камеры */}
      <h3 className="text-[15px] font-bold mt-5">Показания датчиков и события камеры</h3>
      <div className="h-56 mt-2">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData.slice(-60)} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
            <CartesianGrid stroke="#e4e8e1" strokeDasharray="3 3" vertical={false} />
            <XAxis
              dataKey="ts"
              type="number"
              scale="time"
              domain={['dataMin', 'dataMax']}
              tickFormatter={(v) => new Date(v).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}
              tick={{ fontSize: 11, fill: '#5d6b62' }}
            />
            <YAxis domain={[37.5, 40]} tick={{ fontSize: 11, fill: '#5d6b62' }} />
            <Tooltip
              labelFormatter={(v) => new Date(Number(v)).toLocaleString('ru-RU')}
              formatter={(v) => [`${v} °C`, 'Температура']}
            />
            <Line type="monotone" dataKey="temp" stroke="#163329" strokeWidth={2} dot={false} />
            {testDots.map((d, i) => (
              <ReferenceDot key={i} x={d.ts} y={d.temp as number} r={5} fill="#a855f7" stroke="white" strokeWidth={1.5} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="text-[12px] text-muted mt-1">Фиолетовые точки — тестовые показания (ТЕСТ)</p>

      {/* Последние показания со статусами */}
      <h3 className="text-[15px] font-bold mt-5">Последние показания</h3>
      <div className="mt-2 flex flex-col gap-1.5">
        {[...tempSeries].reverse().slice(0, 4).map((p, i) => (
          <div key={`t${i}`} className="flex items-center gap-2 text-[13px] px-3 py-2 bg-cream rounded-lg flex-wrap">
            <span className="tabular-nums text-muted w-32 shrink-0">{fmtDateTime(p.timestamp)}</span>
            <b>Температура: {p.value ?? '—'} °C</b>
            <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${QUALITY_STYLES[p.quality_status]}`}>
              {QUALITY_LABELS[p.quality_status]}
            </span>
            {p.is_test && <TestBadge />}
          </div>
        ))}
        {others.filter((p) => p.quality_status !== 'ok').slice(0, 4).map((p, i) => (
          <div key={`o${i}`} className="flex items-center gap-2 text-[13px] px-3 py-2 bg-cream rounded-lg flex-wrap">
            <span className="tabular-nums text-muted w-32 shrink-0">{fmtDateTime(p.timestamp)}</span>
            <b>{METRIC_LABELS[p.metric_type] ?? p.metric_type}: {p.value ?? '—'}</b>
            <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${QUALITY_STYLES[p.quality_status]}`}>
              {QUALITY_LABELS[p.quality_status]}
            </span>
            {p.is_test && <TestBadge />}
          </div>
        ))}
      </div>
    </div>
  )
}

function TestBadge() {
  return (
    <span className="text-[10.5px] font-bold bg-purple-100 text-purple-700 px-1.5 py-0.5 rounded">ТЕСТ</span>
  )
}

const SEV_BADGE: Record<string, string> = {
  low: 'bg-gray-200 text-gray-700',
  medium: 'bg-yellow-100 text-yellow-800',
  high: 'bg-orange-100 text-orange-800',
  critical: 'bg-red-100 text-red-700',
}

function AskInput({ onAsk, busy }: { onAsk: (q: string) => void; busy: boolean }) {
  const [value, setValue] = useState('')
  return (
    <div className="flex gap-2 mt-2">
      <input
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            onAsk(value)
            setValue('')
          }
        }}
        placeholder="Свободный вопрос ИИ-ветеринару…"
        className="flex-1 bg-white border border-line rounded-xl px-3.5 py-2.5 text-[13.5px] outline-none focus:border-forest"
      />
      <button
        onClick={() => {
          onAsk(value)
          setValue('')
        }}
        disabled={busy || !value.trim()}
        className="bg-forest-btn hover:bg-forest text-white font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center gap-1.5 disabled:opacity-50"
      >
        <Send size={14} /> Спросить
      </button>
    </div>
  )
}
