import { useEffect, useMemo, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { api, type Dashboard } from '../api'
import { fmtClock, stripMd } from '../utils'
import type { PageId } from '../components/Shell'
import { TopBar, StatusDot, SevTag } from '../components/Shell'
import { mlApi, type Alert } from '../mlApi'
import { useMl } from '../mlProvider'

type Filter = 'all' | 'critical' | 'unack'

const SEV_DOT: Record<string, 'ok' | 'warn' | 'crit'> = {
  critical: 'crit',
  high: 'crit',
  medium: 'warn',
  low: 'ok',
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

export function OverviewPage({ onNavigate, onOpenCow }: { onNavigate: (p: PageId) => void; onOpenCow: (id: number) => void }) {
  const [data, setData] = useState<Dashboard | null>(null)
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [filter, setFilter] = useState<Filter>('all')
  const { alertsVersion, bumpAlerts } = useMl()

  useEffect(() => {
    api.dashboard().then(setData).catch(() => {})
    const t = setInterval(() => api.dashboard().then(setData).catch(() => {}), 5000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    mlApi.alerts().then(setAlerts).catch(() => {})
  }, [alertsVersion])

  const filtered = useMemo(() => {
    if (filter === 'critical') return alerts.filter((a) => a.severity === 'critical' || a.severity === 'high')
    if (filter === 'unack') return alerts.filter((a) => !a.is_acknowledged)
    return alerts
  }, [alerts, filter])

  const needAttention = alerts.filter((a) => !a.is_acknowledged && (a.severity === 'high' || a.severity === 'critical'))
  const criticalCount = alerts.filter((a) => !a.is_acknowledged && a.severity === 'critical').length
  const healthy = data && data.cows_total > 0
    ? Math.max(0, Math.round(((data.cows_total - needAttention.length) / data.cows_total) * 1000) / 10)
    : null

  const ack = async (a: Alert) => {
    if (a.id) await mlApi.ack(a.id).catch(() => {})
    bumpAlerts()
  }

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Обзор" subtitle="Живые алерты и состояние стада — раздел только для просмотра">
        <span className="mono text-[12px] text-meta">SSE-поток активен</span>
        <span className="w-1.5 h-1.5 rounded-full bg-ok" />
      </TopBar>

      {/* KPI-полоса: h-16, border-b, divide-x */}
      <div className="h-16 shrink-0 border-b border-line grid grid-cols-4 divide-x divide-line">
        <div className="px-4 py-2.5">
          <div className="label">Всего в стаде</div>
          <div className="text-[20px] font-semibold tabular leading-6">{data?.cows_total ?? '—'}</div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">В норме</div>
          <div className="text-[20px] font-semibold tabular leading-6">
            {healthy != null ? `${healthy}%` : '—'}
          </div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Требуют осмотра</div>
          <div className="text-[20px] font-semibold tabular leading-6 flex items-center gap-2">
            {needAttention.length > 0 && <StatusDot level={criticalCount > 0 ? 'crit' : 'warn'} />}
            {needAttention.length}
            <span className="text-[12px] font-normal text-meta">
              {criticalCount > 0 ? `${criticalCount} критических` : 'критических нет'}
            </span>
          </div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Датчики (BLE + CV)</div>
          <div className="text-[20px] font-semibold tabular leading-6">
            {data ? `${data.devices_online} / ${data.devices_total}` : '—'}
            <span className="text-[12px] font-normal text-meta ml-2">онлайн</span>
          </div>
        </div>
      </div>

      {/* Очередь алертов: заголовок h-11 bg-surface */}
      <div className="h-11 shrink-0 border-b border-line bg-surface flex items-center px-4 gap-4">
        <span className="label">Очередь алертов</span>
        <div className="flex items-center gap-1">
          {([['all', 'Все'], ['critical', 'Критические'], ['unack', 'Необработанные']] as [Filter, string][]).map(
            ([id, label]) => (
              <button
                key={id}
                onClick={() => setFilter(id)}
                className={
                  'h-6 px-2 rounded text-[12px] font-medium ' +
                  (filter === id ? 'bg-active text-ink' : 'text-sub hover:text-ink')
                }
              >
                {label}
              </button>
            ),
          )}
        </div>
        <span className="ml-auto mono text-[11px] text-meta tabular">{filtered.length} записей</span>
      </div>

      {/* Строки алертов: h-12, border-b */}
      <div className="flex-1 overflow-y-auto">
        {filtered.length === 0 && (
          <div className="px-4 py-6 text-[13px] text-meta">Аномалий не зафиксировано. Стадо в пределах нормы.</div>
        )}
        {filtered.map((a) => (
          <div
            key={a.id}
            onClick={() => a.cow_id && onOpenCow(a.cow_id)}
            className="h-12 border-b border-line px-4 flex items-center gap-3 hover:bg-surface cursor-pointer"
          >
            <StatusDot level={SEV_DOT[a.severity] ?? 'ok'} />
            <span className="mono text-[13px] font-medium w-14 shrink-0">{a.cow_id ? `#${a.cow_id}` : '—'}</span>
            <SevTag severity={a.severity} />
            <span className="mono text-[12.5px] text-sub w-24 shrink-0 truncate">{metricText(a)}</span>
            <span className="text-[13px] text-ink flex-1 min-w-0 truncate">{stripMd(a.title)}</span>
            <span className="mono text-[12px] text-meta shrink-0">{fmtClock(a.created_at)}</span>
            {!a.is_acknowledged && a.id != null && (
              <button
                onClick={(e) => {
                  e.stopPropagation()
                  ack(a)
                }}
                className="h-7 px-2 text-[12px] font-medium rounded-md border border-line hover:bg-surface shrink-0"
              >
                В работу
              </button>
            )}
            <ArrowRight size={13} strokeWidth={1.6} className="text-meta shrink-0" />
          </div>
        ))}
      </div>

      <div className="h-9 shrink-0 border-t border-line px-4 flex items-center">
        <button
          onClick={() => onNavigate('video')}
          className="h-7 px-2 text-[12px] font-medium rounded-md text-sub hover:bg-surface hover:text-ink inline-flex items-center gap-1"
        >
          Видеоаналитика <ArrowRight size={12} strokeWidth={1.6} />
        </button>
      </div>
    </div>
  )
}
