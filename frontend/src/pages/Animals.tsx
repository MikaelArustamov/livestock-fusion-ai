import { useEffect, useMemo, useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Search } from 'lucide-react'
import { api, type Cow, type CowDetail } from '../api'
import { fmtDateTime, METRIC_LABELS, QUALITY_LABELS, QUALITY_STYLES } from '../utils'

export function AnimalsPage() {
  const [search, setSearch] = useState('')
  const [cows, setCows] = useState<Cow[]>([])
  const [selected, setSelected] = useState<CowDetail | null>(null)

  useEffect(() => {
    const t = setTimeout(() => api.cows(search).then(setCows).catch(() => {}), 250)
    return () => clearTimeout(t)
  }, [search])

  useEffect(() => {
    if (cows.length > 0 && !selected) select(cows[0].id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cows])

  const select = async (id: number) => {
    setSelected(null)
    const detail = await api.cow(id).catch(() => null)
    setSelected(detail)
  }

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
