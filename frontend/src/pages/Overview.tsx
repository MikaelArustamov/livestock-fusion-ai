import { useEffect, useMemo, useState } from 'react'
import { HeartPulse, Stethoscope, Milk, ArrowRight, Activity } from 'lucide-react'
import { api, groupsApi, type Dashboard, type GroupShort } from '../api'
import { fmtClock, stripMd } from '../utils'
import type { PageId } from '../components/Shell'
import { TopBar, SevTag } from '../components/Shell'
import { mlApi, type Alert } from '../mlApi'
import { useMl } from '../mlProvider'
import { useUi } from '../ui'

/** Причина простыми словами для фермера. */
function plainReason(a: Alert): string {
  switch (a.anomaly_type) {
    case 'tachycardia_stress_estrus': return 'Учащённый пульс — стресс или охота'
    case 'hyperthermia': return 'Повышенная температура тела'
    case 'rumination_drop': return 'Слабая жвачка — проверить кормление'
    case 'device_offline_stale': return 'Датчик давно не передаёт данные'
    case 'sensor_fusion_zone_stall': return 'Долго стоит на месте — камера и датчик'
    default: return stripMd(a.title)
  }
}

function metricText(a: Alert): string {
  if (a.anomaly_type === 'device_offline_stale') return 'нет пакетов'
  if (a.anomaly_type === 'sensor_fusion_zone_stall') return 'CV + датчик'
  const m = a.raw_metrics ?? {}
  if (m.hr_mean != null) return `${m.hr_mean} bpm ↑`
  if (m.temp_latest != null) return `${m.temp_latest} °C ↑`
  if (m.rumination_mean != null) return `${m.rumination_mean} мин/ч ↓`
  return ''
}

function plural(n: number, forms: [string, string, string]): string {
  const m = n % 10
  const h = n % 100
  if (m === 1 && h !== 11) return forms[0]
  if (m >= 2 && m <= 4 && (h < 10 || h >= 20)) return forms[1]
  return forms[2]
}

function BigCard({ icon, title, value, hint, tone }: {
  icon: React.ReactNode; title: string; value: string; hint: string; tone: 'green' | 'red' | 'amber'
}) {
  const iconColor = tone === 'red' ? 'text-crit' : tone === 'amber' ? 'text-warn' : 'text-brand'
  return (
    <div className="card p-6 flex items-start gap-4">
      <span className="icon-circle">{icon && <span className={iconColor}>{icon}</span>}</span>
      <div className="min-w-0">
        <div className="text-[14px] text-sub">{title}</div>
        <div className="text-[24px] font-semibold tracking-tight leading-8 mt-0.5 tabular">{value}</div>
        <div className="text-[13px] text-meta mt-1">{hint}</div>
      </div>
    </div>
  )
}

export function OverviewPage({ onNavigate, onOpenCow }: { onNavigate: (p: PageId) => void; onOpenCow: (id: number) => void }) {
  const [data, setData] = useState<Dashboard | null>(null)
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [groups, setGroups] = useState<GroupShort[]>([])
  const { alertsVersion, bumpAlerts } = useMl()
  const { viewMode } = useUi()

  useEffect(() => {
    api.dashboard().then(setData).catch(() => {})
    const t = setInterval(() => api.dashboard().then(setData).catch(() => {}), 5000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    mlApi.alerts().then(setAlerts).catch(() => {})
  }, [alertsVersion])

  useEffect(() => {
    groupsApi.list().then(setGroups).catch(() => {})
  }, [])

  // Одна строка на корову: самый свежий необработанный алерт
  const needAttention = useMemo(() => {
    const seen = new Map<number, Alert>()
    for (const a of alerts) {
      if (a.is_acknowledged || !a.cow_id) continue
      if (!seen.has(a.cow_id)) seen.set(a.cow_id, a)
    }
    return [...seen.values()].sort((a, b) => {
      const rank = (s: string) => (s === 'critical' || s === 'high' ? 0 : s === 'medium' ? 1 : 2)
      return rank(a.severity) - rank(b.severity)
    })
  }, [alerts])

  const criticalCount = needAttention.filter((a) => a.severity === 'critical' || a.severity === 'high').length
  const healthyCount = data ? Math.max(0, data.cows_total - needAttention.length) : null

  const milk = useMemo(() => {
    if (!groups.length) return null
    const plan = groups.reduce((s, g) => s + g.weekly_plan_liters, 0)
    const actual = groups.reduce((s, g) => s + g.weekly_actual_liters, 0)
    return { plan, actual, pct: plan > 0 ? Math.round((actual / plan) * 100) : 0 }
  }, [groups])

  const ack = async (a: Alert) => {
    if (a.id) await mlApi.ack(a.id).catch(() => {})
    bumpAlerts()
  }

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Обзор фермы" subtitle="Состояние стада простыми словами" />

      <div className="flex-1 min-h-0 overflow-y-auto">
        <div className="p-6 flex flex-col gap-5 max-w-[1200px]">
          {/* 3 крупные карточки */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
            <BigCard
              icon={<HeartPulse size={20} strokeWidth={1.8} />}
              title="Здоровье стада"
              tone="green"
              value={data && healthyCount != null ? `${healthyCount} из ${data.cows_total}` : '—'}
              hint="голов в норме"
            />
            <BigCard
              icon={<Stethoscope size={20} strokeWidth={1.8} />}
              title="Требуют осмотра"
              tone={criticalCount > 0 ? 'red' : needAttention.length > 0 ? 'amber' : 'green'}
              value={`${needAttention.length} ${plural(needAttention.length, ['корова', 'коровы', 'коров'])}`}
              hint={criticalCount > 0 ? `${criticalCount} — срочно сегодня` : 'срочных случаев нет'}
            />
            <BigCard
              icon={<Milk size={20} strokeWidth={1.8} />}
              title="Надой за неделю"
              tone={milk && milk.pct < 90 ? 'amber' : 'green'}
              value={milk ? `${milk.actual.toLocaleString('ru-RU')} л` : '—'}
              hint={milk ? `${milk.pct}% от плана · по ${groups.length} группам` : 'сводка по группам'}
            />
          </div>

          {/* Кого осмотреть в первую очередь */}
          <div className="card overflow-hidden">
            <div className="px-6 pt-5 pb-4 flex items-center justify-between">
              <h2 className="text-[17px] font-semibold">Кого осмотреть в первую очередь</h2>
              <span className="text-[13px] text-meta">{needAttention.length} в очереди</span>
            </div>
            {needAttention.length === 0 && (
              <div className="px-6 pb-6 text-[14px] text-sub">
                Все коровы в порядке — срочных осмотров не требуется.
              </div>
            )}
            <div className="flex flex-col">
              {needAttention.slice(0, 8).map((a) => {
                const sev = a.severity === 'critical' || a.severity === 'high' ? 'crit' : a.severity === 'medium' ? 'warn' : 'ok'
                return (
                  <div key={a.id} className="px-6 py-4 border-t border-line flex items-center gap-4 flex-wrap">
                    <span className="icon-circle">
                      <Activity size={20} strokeWidth={1.8}
                        className={sev === 'crit' ? 'text-crit' : sev === 'warn' ? 'text-warn' : 'text-brand'} />
                    </span>
                    <div className="min-w-[180px] flex-1">
                      <div className="flex items-center gap-2.5 flex-wrap">
                        <span className="text-[15px] font-semibold">Корова #{a.cow_id}</span>
                        {viewMode === 'tech' && <SevTag severity={a.severity} />}
                        {viewMode === 'tech' && metricText(a) && (
                          <span className="mono text-[12px] text-meta">{metricText(a)}</span>
                        )}
                      </div>
                      <div className="text-[14px] text-sub leading-relaxed mt-0.5">{plainReason(a)}</div>
                    </div>
                    <span className="text-[12.5px] text-meta shrink-0 hidden sm:block">{fmtClock(a.created_at)}</span>
                    {a.id != null && !a.is_acknowledged && (
                      <button
                        onClick={() => ack(a)}
                        className="h-9 px-4 text-[13px] font-medium rounded-full border border-line hover:bg-surface shrink-0"
                      >
                        В работу
                      </button>
                    )}
                    {a.cow_id && (
                      <button
                        onClick={() => onOpenCow(a.cow_id!)}
                        className="h-9 px-5 text-[13px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover inline-flex items-center gap-1.5 shrink-0"
                      >
                        Открыть <ArrowRight size={14} strokeWidth={1.8} />
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
          </div>

          {/* Надой по группам */}
          {groups.length > 0 && (
            <div className="card overflow-hidden">
              <div className="px-6 pt-5 pb-4">
                <h2 className="text-[17px] font-semibold">Надой по группам</h2>
              </div>
              <div className="flex flex-col">
                {groups.map((g) => (
                  <button
                    key={g.id}
                    onClick={() => onNavigate('groups')}
                    className="px-6 py-3.5 border-t border-line flex items-center gap-4 text-left hover:bg-surface"
                  >
                    <span className="text-[14.5px] font-medium flex-1 min-w-0 truncate">{g.name}</span>
                    <span className="text-[13.5px] text-sub tabular shrink-0">
                      {g.weekly_actual_liters.toLocaleString('ru-RU')} из {g.weekly_plan_liters.toLocaleString('ru-RU')} л
                    </span>
                    <span className={
                      'text-[12px] font-medium px-2.5 py-[3px] rounded-full shrink-0 ' +
                      (g.status === 'critical' ? 'bg-[#FFF1F3] text-crit'
                        : g.status === 'warning' ? 'bg-[#FFFBEB] text-warn'
                        : 'bg-active text-[#3E8E0B]')
                    }>
                      {g.status === 'critical' ? 'Недобор' : g.status === 'warning' ? 'Внимание' : 'В норме'}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
