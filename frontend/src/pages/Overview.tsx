import { useEffect, useState } from 'react'
import { ArrowRight, Cctv, Cpu, Dog, FlaskConical, Film } from 'lucide-react'
import { api, type Dashboard } from '../api'
import { fmtDateTime } from '../utils'
import type { PageId } from '../components/Sidebar'

const EVENT_BADGES: Record<string, { text: string; cls: string }> = {
  passage_confirmed: { text: 'Проход подтверждён', cls: 'bg-green-100 text-green-800' },
  passage_unconfirmed: { text: 'Проход без метки', cls: 'bg-amber-100 text-amber-800' },
  video_analyzed: { text: 'Видео разобрано', cls: 'bg-blue-100 text-blue-800' },
  sensor_alert: { text: 'Датчик', cls: 'bg-orange-100 text-orange-800' },
  stream_status: { text: 'Поток', cls: 'bg-gray-200 text-gray-700' },
}

export function OverviewPage({ onNavigate }: { onNavigate: (p: PageId) => void }) {
  const [data, setData] = useState<Dashboard | null>(null)

  useEffect(() => {
    api.dashboard().then(setData).catch(() => {})
    const t = setInterval(() => api.dashboard().then(setData).catch(() => {}), 5000)
    return () => clearInterval(t)
  }, [])

  if (!data) return <div className="text-muted">Загрузка…</div>

  const kpis = [
    { label: 'Животных в стаде', value: data.cows_total, icon: Dog },
    { label: 'Датчики онлайн', value: `${data.devices_online} / ${data.devices_total}`, icon: Cpu },
    { label: 'Роликов разобрано', value: data.videos_analyzed, icon: Film },
    { label: 'Камера коровника', value: ' Zone A/B активны', icon: Cctv, text: true },
  ]

  return (
    <div>
      <div className="flex items-start justify-between flex-wrap gap-3">
        <h1 className="text-[28px] font-bold tracking-tight">Обзор</h1>
        <button
          onClick={() => onNavigate('video')}
          className="bg-forest-btn hover:bg-forest text-white font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center gap-2"
        >
          Анализ видео <ArrowRight size={15} />
        </button>
      </div>

      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4 mt-5">
        {kpis.map(({ label, value, icon: Icon }) => (
          <div key={label} className="bg-white border border-line rounded-2xl p-4">
            <Icon size={18} className="text-muted" />
            <div className="text-[24px] font-bold mt-2 leading-none">{value}</div>
            <div className="text-muted text-[13px] mt-1.5">{label}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-4 mt-4 items-start">
        <div className="bg-white border border-line rounded-2xl p-5">
          <h2 className="text-[18px] font-bold">Лента событий фермы</h2>
          <p className="text-muted text-[13px] mt-0.5">Включая проходы без подтверждённой визуальной метки</p>
          <ul className="mt-4 flex flex-col gap-2">
            {data.events.map((e) => {
              const badge = EVENT_BADGES[e.event_type] ?? { text: e.event_type, cls: 'bg-gray-100 text-gray-600' }
              return (
                <li key={e.id} className="flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-cream">
                  <span className={`text-[11.5px] font-semibold px-2 py-0.5 rounded-full shrink-0 ${badge.cls}`}>
                    {badge.text}
                  </span>
                  <span className="text-[13.5px] flex-1 min-w-0 truncate">
                    {e.cow ? <b>{e.cow.tag_number} · </b> : ''}
                    {e.description}
                    {e.is_test && (
                      <span className="ml-2 text-[10.5px] font-bold bg-purple-100 text-purple-700 px-1.5 py-0.5 rounded">
                        ТЕСТ
                      </span>
                    )}
                  </span>
                  <span className="text-muted text-[12px] tabular-nums shrink-0">{fmtDateTime(e.timestamp)}</span>
                </li>
              )
            })}
            {data.events.length === 0 && <li className="text-muted text-[13px]">Событий пока нет</li>}
          </ul>
        </div>

        <div className="bg-white border border-line rounded-2xl p-5">
          <h2 className="text-[18px] font-bold">Датчики</h2>
          <ul className="mt-3 flex flex-col gap-2">
            {data.devices.map((d) => (
              <li key={d.id} className="flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-cream">
                <span className={'w-2 h-2 rounded-full shrink-0 ' + (d.status === 'online' ? 'bg-accent' : 'bg-red-400')} />
                <div className="flex-1 min-w-0">
                  <div className="text-[13.5px] font-semibold">{d.device_code}</div>
                  <div className="text-muted text-[12px] truncate">
                    {d.current_cow ? `${d.current_cow.tag_number} · ${d.current_cow.name}` : 'не привязан'}
                  </div>
                </div>
                <span className="text-[12px] text-muted">{d.status === 'online' ? 'онлайн' : 'связи нет'}</span>
              </li>
            ))}
          </ul>
          <button
            onClick={() => onNavigate('devices')}
            className="mt-4 text-[13px] font-semibold text-forest flex items-center gap-1.5 hover:gap-2.5"
          >
            Все устройства <ArrowRight size={14} />
          </button>
        </div>
      </div>
    </div>
  )
}
