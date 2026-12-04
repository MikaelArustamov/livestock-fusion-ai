import { useState } from 'react'
import { Video, VideoOff, Wrench, RefreshCcw } from 'lucide-react'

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
    <div>
      <h1 className="text-[28px] font-bold tracking-tight">Камера</h1>

      <div className="grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-4 mt-5 items-start">
        <div className="bg-white border border-line rounded-2xl p-5">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-[18px] font-bold">Камера коровника · виртуальные зоны прохода</h2>
            <button
              onClick={toggleStream}
              className={
                'font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center gap-2 ' +
                (streamUp ? 'bg-white border border-line text-forest hover:border-forest' : 'bg-forest-btn text-white')
              }
            >
              {streamUp ? <VideoOff size={15} /> : <Video size={15} />}
              {streamUp ? 'Симулировать потерю потока' : 'Восстановить поток'}
            </button>
          </div>

          {/* Схема зон */}
          <div className={'relative mt-4 rounded-2xl overflow-hidden bg-forest-deep h-72 ' + (!streamUp && 'opacity-40')}>
            {streamUp ? (
              <div className="absolute inset-0 flex">
                <div className="flex-1 border-r-2 border-dashed border-white/30 relative bg-gradient-to-br from-forest to-forest-deep">
                  <span className="absolute top-3 left-3 bg-accent text-forest text-[12px] font-bold px-2.5 py-1 rounded-lg">
                    Zone A
                  </span>
                  <span className="absolute bottom-3 left-3 text-white/50 text-[12px]">вход в помещение</span>
                </div>
                <div className="flex-1 relative bg-gradient-to-bl from-forest to-forest-deep">
                  <span className="absolute top-3 right-3 bg-accent text-forest text-[12px] font-bold px-2.5 py-1 rounded-lg">
                    Zone B
                  </span>
                  <span className="absolute bottom-3 right-3 text-white/50 text-[12px]">выход на выгул</span>
                </div>
              </div>
            ) : (
              <div className="absolute inset-0 flex flex-col items-center justify-center text-white/70 gap-2">
                <VideoOff size={30} />
                <p className="text-[14px] font-medium">Видеопоток потерян</p>
              </div>
            )}
          </div>

          <div className="mt-3 flex flex-col gap-1">
            {log.map((l, i) => (
              <div key={i} className={'text-[12.5px] ' + (i === 0 ? 'text-ink font-medium' : 'text-muted')}>
                {l}
              </div>
            ))}
          </div>
        </div>

        {/* Карточка пайплайна дообучения */}
        <div className="bg-white border border-line rounded-2xl p-5">
          <h2 className="text-[18px] font-bold flex items-center gap-2">
            <Wrench size={17} /> Дообучение модели
          </h2>
          <ol className="mt-3 text-[13px] text-muted flex flex-col gap-2.5 list-decimal pl-4">
            <li>Базовая модель <code className="text-forest">yolov8n.pt</code></li>
            <li>10–15 коротких роликов фермы: разные смены, свет, пустые кадры, пересечения животных</li>
            <li>Разметка рамками коров; для проходов — время и направление</li>
            <li>Запуск: <code className="text-forest break-all">python cv-worker/train.py --data dataset/data.yaml</code></li>
            <li>Сравнение до/после на контрольной смене: <code className="text-forest break-all">cv-worker/evaluate.py</code> → mAP50, Precision, Recall, точность проходов</li>
          </ol>
          <div className="mt-4 flex items-center gap-2 text-[12.5px] text-muted bg-cream rounded-xl px-3 py-2.5">
            <RefreshCcw size={14} className="shrink-0" />
            Пайплайн воспроизводим: seed=42, deterministic
          </div>
        </div>
      </div>
    </div>
  )
}
