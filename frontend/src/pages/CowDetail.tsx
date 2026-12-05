import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ChevronLeft, HeartPulse } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, type CowDetail } from '../api'
import { fmtClockSec, fmtDateTime, parseTs, QUALITY_LABELS, QUALITY_STYLES, healthScore } from '../utils'
import { TopBar, StatusDot } from '../components/Shell'

export function CowDetailPage({ cowId, onBack }: { cowId: number; onBack: () => void }) {
  const [detail, setDetail] = useState<CowDetail | null>(null)
  const [range, setRange] = useState<300 | 900>(300)
  const [hrSeries, setHrSeries] = useState<{ ts: number; bpm: number }[]>([])
  const timer = useRef<ReturnType<typeof setInterval> | null>(null)

  const load = useCallback(() => {
    api.cow(cowId).then(setDetail).catch(() => {})
  }, [cowId])

  useEffect(() => {
    load()
  }, [load, cowId])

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

  const hrWindowed = useMemo(() => {
    const cutoff = Date.now() - range * 1000
    const windowed = hrSeries.filter((p) => p.ts >= cutoff)
    return windowed.length >= 2 ? windowed : hrSeries.slice(-40)
  }, [hrSeries, range])

  const currentHr = hrSeries.length > 0 ? hrSeries[hrSeries.length - 1].bpm : null
  const hrAlarm = currentHr !== null && currentHr > 105
  const unack = useMemo(() => {}, [])
  void unack
  const score = useMemo(() => {
    // Индекс здоровья: считается по данным коровы (потери молока и статусы метрик)
    if (!detail) return 100
    const temp = detail.timeline.find((p) => p.metric_type === 'temperature')?.value ?? 38.6
    let s = 100
    if (currentHr != null && currentHr > 105) s -= 25
    else if (currentHr != null && currentHr > 95) s -= 12
    if (temp >= 39.5) s -= 30
    else if (temp >= 39.3) s -= 12
    return Math.max(0, Math.min(100, Math.round(s)))
  }, [detail, currentHr])

  const latest = detail?.timeline.filter((p) => p.metric_type === 'temperature' || p.metric_type === 'activity' || p.metric_type === 'rumination') ?? []
  const temp = latest.find((p) => p.metric_type === 'temperature')
  const activity = latest.find((p) => p.metric_type === 'activity')
  const cameraLine = detail?.timeline.find((p) => p.camera_event)
  void cameraLine

  return (
    <div className="flex flex-col h-full">
      <TopBar title="">
        <div className="flex items-center gap-2.5 flex-1 min-w-0">
          <button onClick={onBack} className="h-8 px-2 rounded-md hover:bg-surface inline-flex items-center gap-1 text-[13px] text-sub hover:text-ink">
            <ArrowLeft size={14} strokeWidth={1.6} /> Стадо
          </button>
          <ChevronLeft size={13} strokeWidth={1.6} className="text-meta -ml-1 rotate-180" />
          <span className="mono text-[14px] font-medium">{detail?.tag_number ?? `#${cowId}`}</span>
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

      <div className="flex-1 min-h-0 flex flex-col overflow-y-auto md:overflow-visible">
        {/* График пульса */}
        <div className="border-b border-line px-4 pt-3 pb-1">
          <div className="flex items-center justify-between mb-1">
            <span className="label">Биометрия пульса (BLE · LIVE)</span>
            <div className="flex gap-1">
              {([300, 900] as const).map((r) => (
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
            <div className="text-[13px] font-medium">Проходов нет</div>
          </div>
        </div>

        {/* Лента событий */}
        <div className="flex-1 min-h-0">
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

        <div className="mt-auto px-4 py-3 border-t border-line flex items-center gap-2 text-[12.5px] text-sub">
          <HeartPulse size={14} strokeWidth={1.6} className="text-ok" />
          Отчёты и вопросы по этой корове — в панели ИИ-Ветеринар справа
        </div>
      </div>
    </div>
  )
}
