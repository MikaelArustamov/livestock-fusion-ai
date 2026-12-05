import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { ArrowRight, X } from 'lucide-react'
import { mlApi, subscribeAlerts, type Alert, type PipelineStatus } from './mlApi'

interface MlContextValue {
  status: PipelineStatus | null
  refreshStatus: () => void
  alertsVersion: number
  bumpAlerts: () => void
}

const MlContext = createContext<MlContextValue>({
  status: null,
  refreshStatus: () => {},
  alertsVersion: 0,
  bumpAlerts: () => {},
})

export const useMl = () => useContext(MlContext)

const SEV_STRIPE: Record<string, string> = {
  critical: 'bg-crit',
  high: 'bg-crit',
  medium: 'bg-warn',
  low: 'bg-line',
}

interface Toast {
  key: number
  alert: Alert
}

function metricText(alert: Alert): string {
  const m = alert.raw_metrics ?? {}
  if (m.hr_mean != null) return `${m.hr_mean} bpm ↑`
  if (m.temp_latest != null) return `${m.temp_latest} °C ↑`
  if (m.rumination_mean != null) return `${m.rumination_mean} мин/ч ↓`
  return alert.anomaly_type
}

/** Глобальные SSE-уведомления: единственный элемент с тенью, левая полоска 3px severity. */
export function MlProvider({ children, onOpenCow }: { children: React.ReactNode; onOpenCow?: (cowId: number) => void }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const [status, setStatus] = useState<PipelineStatus | null>(null)
  const [alertsVersion, setAlertsVersion] = useState(0)
  const keyRef = useRef(0)

  const refreshStatus = useCallback(() => {
    mlApi.pipelineStatus().then(setStatus).catch(() => {})
  }, [])

  const bumpAlerts = useCallback(() => setAlertsVersion((v) => v + 1), [])

  useEffect(() => {
    refreshStatus()
    const t = setInterval(refreshStatus, 10000)
    const close = subscribeAlerts((alert) => {
      keyRef.current += 1
      const key = keyRef.current
      setToasts((prev) => [{ key, alert }, ...prev].slice(0, 3))
      bumpAlerts()
      refreshStatus()
      setTimeout(() => setToasts((prev) => prev.filter((x) => x.key !== key)), 9000)
    })
    return () => {
      clearInterval(t)
      close()
    }
  }, [refreshStatus, bumpAlerts])

  const dismiss = (key: number) => setToasts((prev) => prev.filter((t) => t.key !== key))

  return (
    <MlContext.Provider value={{ status, refreshStatus, alertsVersion, bumpAlerts }}>
      {children}
      <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 w-[340px] max-w-[calc(100vw-2rem)]">
        {toasts.map(({ key, alert }) => (
          <div
            key={key}
            className="bg-white border border-line rounded-md overflow-hidden shadow-[0_4px_12px_rgba(0,0,0,0.08)] flex animate-[toastIn_180ms_ease]"
            style={{ animation: 'toastIn 180ms ease' }}
          >
            <span className={`w-[3px] shrink-0 ${SEV_STRIPE[alert.severity] ?? 'bg-line'}`} />
            <div className="flex-1 min-w-0 p-3">
              <div className="flex items-center gap-2">
                <span className="mono text-[12px] font-medium">
                  {alert.cow_id ? `#${alert.cow_id}` : '—'}
                </span>
                <span className="mono text-[12px] text-sub">{metricText(alert)}</span>
                <button onClick={() => dismiss(key)} className="ml-auto text-meta hover:text-ink">
                  <X size={13} strokeWidth={1.6} />
                </button>
              </div>
              <p className="text-[13px] leading-5 mt-0.5 truncate">{alert.title}</p>
              {alert.cow_id && onOpenCow && (
                <button
                  onClick={() => {
                    onOpenCow(alert.cow_id!)
                    dismiss(key)
                  }}
                  className="mt-1.5 h-7 px-2 text-[12px] font-medium rounded-md border border-line inline-flex items-center gap-1 hover:bg-surface"
                >
                  Открыть <ArrowRight size={12} strokeWidth={1.6} />
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </MlContext.Provider>
  )
}
