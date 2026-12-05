import { useState } from 'react'
import { Video, VideoOff, Wrench, RefreshCcw } from 'lucide-react'
import { TopBar, StatusDot } from '../components/Shell'

/** Экран «Камера»: две виртуальные зоны, симуляция потери потока, карточка дообучения. */
export function CameraPage() {
  const [streamUp, setStreamUp] = useState(true)
  const [log, setLog] = useState<string[]>(['Поток активен · 25 FPS · H.264'])

  const toggleStream = () => {
    if (streamUp) {
      setStreamUp(false)
      setLog((l) => ['Потеря видеопотока — камеры нет, событие stream_status', ...l].slice(0, 6))
    } else {
      setStreamUp(true)
      setLog((l) => ['Поток восстановлен — запись продолжена', ...l].slice(0, 6))
    }
  }

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Камера" subtitle="Виртуальные зоны прохода — источник CV-событий для карточек животных" />
      <div className="flex-1 min-h-0 flex overflow-y-auto">
        <div className="flex-1 min-w-0 border-r border-line">
          <div className="h-8 bg-surface border-b border-line flex items-center justify-between px-4">
            <span className="label">Камера коровника · виртуальные зоны прохода</span>
            <button
              onClick={toggleStream}
              className="h-7 px-2 text-[12px] font-medium rounded-md border border-line hover:bg-surface inline-flex items-center gap-1.5"
            >
              {streamUp ? <VideoOff size={13} strokeWidth={1.6} /> : <Video size={13} strokeWidth={1.6} />}
              {streamUp ? 'Симулировать потерю потока' : 'Восстановить поток'}
            </button>
          </div>

          <div className={'relative h-72 border-b border-line flex ' + (!streamUp ? 'opacity-40' : '')}>
            {streamUp ? (
              <>
                <div className="flex-1 border-r-2 border-dashed border-line relative">
                  <span className="absolute top-3 left-3 text-[11px] font-semibold px-2 py-0.5 rounded border border-line bg-surface text-ink">
                    Zone A
                  </span>
                  <span className="absolute bottom-3 left-3 text-[12px] text-meta">вход в помещение</span>
                </div>
                <div className="flex-1 relative">
                  <span className="absolute top-3 right-3 text-[11px] font-semibold px-2 py-0.5 rounded border border-line bg-surface text-ink">
                    Zone B
                  </span>
                  <span className="absolute bottom-3 right-3 text-[12px] text-meta">выход на выгул</span>
                </div>
              </>
            ) : (
              <div className="absolute inset-0 flex items-center justify-center gap-2 text-sub">
                <VideoOff size={15} strokeWidth={1.6} />
                <span className="text-[13px] font-medium">Видеопоток потерян</span>
              </div>
            )}
          </div>

          <div className="px-4 py-3 flex flex-col gap-1">
            <span className="label mb-1">Журнал потока</span>
            {log.map((l, i) => (
              <div key={i} className="flex items-center gap-2 text-[12.5px]">
                <StatusDot level={i === 0 && streamUp ? 'ok' : 'warn'} />
                <span className={i === 0 ? 'text-ink' : 'text-meta'}>{l}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="w-[340px] shrink-0 border-l border-line">
          <div className="h-8 bg-surface border-b border-line flex items-center px-4">
            <span className="label">Дообучение модели</span>
          </div>
          <ol className="px-4 py-3 text-[13px] text-sub flex flex-col gap-2.5 list-decimal pl-7">
            <li>Базовая модель <code className="mono text-[12px] text-ink">yolov8n.pt</code></li>
            <li>10–15 коротких роликов фермы: разные смены, освещение, пустые кадры, пересечения животных</li>
            <li>Разметка рамками; для проходов — время и направление</li>
            <li>Запуск: <code className="mono text-[12px] text-ink">cv-worker/train.py --data dataset/data.yaml</code></li>
            <li>Сравнение до/после на контрольной смене: <code className="mono text-[12px] text-ink">evaluate.py</code> → mAP50, Precision, Recall, точность проходов</li>
          </ol>
          <div className="mx-4 mb-4 flex items-center gap-2 text-[12px] text-sub border border-line rounded-md px-2.5 py-2">
            <RefreshCcw size={13} strokeWidth={1.6} className="shrink-0" />
            Пайплайн воспроизводим: seed=42, deterministic
          </div>
          <div className="mx-4 flex items-center gap-2 text-[12px] text-meta border-t border-line pt-3">
            <Wrench size={13} strokeWidth={1.6} className="shrink-0" />
            Инференс: автоматический выбор ускорителя
          </div>
        </div>
      </div>
    </div>
  )
}
