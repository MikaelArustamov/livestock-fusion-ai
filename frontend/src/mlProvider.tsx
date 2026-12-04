import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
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

const SEV_STYLE: Record<string, { toast: string; badge: string; icon: string }> = {
  low: { toast: 'border-l-gray-400', badge: 'bg-gray-200 text-gray-700', icon: '🟢' },
  medium: { toast: 'border-l-yellow-400', badge: 'bg-yellow-100 text-yellow-800', icon: '🟡' },
  high: { toast: 'border-l-orange-500', badge: 'bg-orange-100 text-orange-800', icon: '🟠' },
  critical: { toast: 'border-l-red-500', badge: 'bg-red-100 text-red-700', icon: '🔴' },
}

interface Toast {
  key: number
  alert: Alert
}

/** Глобальный провайдер: SSE-подписка + тосты в правом верхнем углу + статус пайплайна. */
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
      setToasts((prev) => [{ key, alert }, ...prev].slice(0, 4))
      bumpAlerts()
      refreshStatus()
      // авто-скрытие через 9 сек, чтобы тосты не перекрывали интерфейс
      setTimeout(() => setToasts((prev) => prev.filter((t) => t.key !== key)), 9000)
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
      {/* Тосты */}
      <div className="fixed top-4 right-4 z-50 flex flex-col gap-2.5 w-[380px] max-w-[calc(100vw-2rem)]">
        {toasts.map(({ key, alert }) => {
          const style = SEV_STYLE[alert.severity] ?? SEV_STYLE.medium
          return (
            <div
              key={key}
              className={`bg-white rounded-2xl shadow-lg border border-line border-l-4 ${style.toast} p-4 animate-[toastIn_220ms_ease]`}
              style={{ animation: 'toastIn 220ms ease' }}
            >
              <div className="flex items-start gap-2.5">
                <span className="text-lg leading-none mt-0.5">{style.icon}</span>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className={`text-[10.5px] font-bold px-2 py-0.5 rounded-full uppercase ${style.badge}`}>
                      {alert.severity}
                    </span>
                    <span className="text-[13px] font-bold text-ink truncate">{alert.title}</span>
                  </div>
                  <p className="text-[12.5px] text-muted mt-1 line-clamp-2">{alert.summary}</p>
                  <div className="flex items-center gap-2 mt-2.5">
                    {alert.cow_id && onOpenCow && (
                      <button
                        onClick={() => {
                          onOpenCow(alert.cow_id!)
                          dismiss(key)
                        }}
                        className="bg-forest-btn hover:bg-forest text-white text-[12px] font-semibold px-3 py-1.5 rounded-lg"
                      >
                        Открыть карточку
                      </button>
                    )}
                    <button
                      onClick={() => {
                        if (alert.id) mlApi.ack(alert.id).then(bumpAlerts).catch(() => {})
                        dismiss(key)
                      }}
                      className="text-[12px] font-semibold text-forest border border-line rounded-lg px-3 py-1.5 hover:border-forest"
                    >
                      Взято в работу
                    </button>
                  </div>
                </div>
                <button onClick={() => dismiss(key)} className="text-muted hover:text-ink shrink-0">
                  <X size={15} />
                </button>
              </div>
            </div>
          )
        })}
      </div>
    </MlContext.Provider>
  )
}

/** Компактная статус-строка ML-пайплайна (для Обзора). */
export function PipelineStatusBar() {
  const { status } = useMl()
  if (!status) return null
  return (
    <div className="bg-white border border-line rounded-xl px-4 py-2.5 flex items-center gap-3 text-[12.5px] text-muted flex-wrap">
      <span className="inline-flex items-center gap-1.5">
        <span className={'w-2 h-2 rounded-full ' + (status.event_bus_mode === 'redis' ? 'bg-accent' : 'bg-yellow-400')} />
        Шина: <b className="text-ink">{status.event_bus_mode === 'redis' ? 'Redis Streams' : 'SQLite (fallback)'}</b>
      </span>
      <span className="text-line">·</span>
      <span>Qdrant: <b className="text-ink">{status.qdrant_docs_count} чанков</b></span>
      <span className="text-line">·</span>
      <span>LLM: <b className="text-ink">{status.llm_configured ? status.llm_model : 'офлайн (Qdrant)'}</b></span>
      <span className="text-line">·</span>
      <span>Активных алертов: <b className="text-ink">{status.active_alerts_count}</b></span>
      {status.demo_mode && (
        <span className="ml-auto text-[10.5px] font-bold bg-accent-soft/50 text-forest px-2 py-0.5 rounded-full">
          ДЕМО-РЕЖИМ
        </span>
      )}
    </div>
  )
}
