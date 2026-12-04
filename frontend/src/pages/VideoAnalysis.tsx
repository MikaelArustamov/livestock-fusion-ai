import { useCallback, useEffect, useRef, useState } from 'react'
import { Upload, RefreshCw, Eye, EyeOff, AlertTriangle, Film, Trash2 } from 'lucide-react'
import { api, type Video, type VideoDetail } from '../api'
import { fmtTime } from '../utils'
import { VideoPlayer } from '../components/VideoPlayer'

export function VideoAnalysisPage() {
  const [videos, setVideos] = useState<Video[]>([])
  const [current, setCurrent] = useState<VideoDetail | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showBoxes, setShowBoxes] = useState(true)
  const [seekTo, setSeekTo] = useState<{ time: number; nonce: number } | null>(null)
  const [activeEvent, setActiveEvent] = useState<number | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const loadList = useCallback(async () => {
    const list = await api.videos()
    setVideos(list)
    return list
  }, [])

  const loadCurrent = useCallback(async (id: number) => {
    try {
      const detail = await api.video(id)
      setCurrent(detail)
      return detail
    } catch {
      return null
    }
  }, [])

  // Первичная загрузка: выбрать последний ролик (после F5 результат остаётся на экране)
  useEffect(() => {
    ;(async () => {
      const list = await loadList()
      if (list.length > 0) await loadCurrent(list[0].id)
    })()
  }, [loadList, loadCurrent])

  // Опрос статусов analyzing/uploading
  useEffect(() => {
    if (!current || (current.status !== 'analyzing' && current.status !== 'uploading')) return
    const t = setInterval(async () => {
      const d = await loadCurrent(current.id)
      if (d && (d.status === 'done' || d.status === 'error')) loadList()
    }, 1500)
    return () => clearInterval(t)
  }, [current, loadCurrent, loadList])

  const onUpload = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const v = await api.uploadVideo(file)
      await loadList()
      await loadCurrent(v.id)
      // Автозапуск анализа сразу после загрузки
      await api.analyzeVideo(v.id)
      await loadCurrent(v.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка загрузки')
    } finally {
      setBusy(false)
    }
  }

  const onAnalyze = async () => {
    if (!current) return
    setBusy(true)
    setError(null)
    try {
      await api.analyzeVideo(current.id)
      await loadCurrent(current.id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка запуска анализа')
    } finally {
      setBusy(false)
    }
  }

  const stage = current?.status === 'done' ? 2 : current?.status === 'analyzing' ? 1 : current?.status === 'uploading' ? 0 : -1
  const statusPill =
    current?.status === 'done'
      ? { text: 'Готово', cls: 'bg-accent-soft/50 text-forest' }
      : current?.status === 'analyzing'
        ? { text: 'Анализ…', cls: 'bg-amber-100 text-amber-800' }
        : current?.status === 'uploading'
          ? { text: 'Загрузка…', cls: 'bg-blue-100 text-blue-800' }
          : current?.status === 'error'
            ? { text: 'Ошибка', cls: 'bg-red-100 text-red-700' }
            : null

  return (
    <div>
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-[28px] font-bold tracking-tight">Анализ видео</h1>
          {current && (
            <p className="text-muted mt-1">
              {current.original_name} <span className="mx-1">·</span> {fmtTime(current.duration_sec)}
            </p>
          )}
        </div>
        <div className="flex items-center gap-2">
          <select
            className="bg-white border border-line rounded-xl px-3 py-2.5 text-[13px] max-w-52 truncate"
            value={current?.id ?? ''}
            onChange={async (e) => {
              const id = Number(e.target.value)
              if (id) {
                setActiveEvent(null)
                await loadCurrent(id)
              }
            }}
          >
            {videos.length === 0 && <option value="">Нет загруженных роликов</option>}
            {videos.map((v) => (
              <option key={v.id} value={v.id}>
                {v.original_name}
              </option>
            ))}
          </select>
          <input
            ref={fileRef}
            type="file"
            accept="video/mp4,.mp4"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) onUpload(f)
              e.target.value = ''
            }}
          />
          <button
            onClick={() => fileRef.current?.click()}
            disabled={busy}
            className="bg-forest-btn hover:bg-forest text-white font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center gap-2 disabled:opacity-60"
          >
            <Upload size={16} /> Загрузить видео
          </button>
          <button
            onClick={onAnalyze}
            disabled={busy || !current || current.status === 'analyzing'}
            className="bg-white border border-line hover:border-forest text-forest font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center gap-2 disabled:opacity-50"
          >
            <RefreshCw size={16} className={current?.status === 'analyzing' ? 'animate-spin' : ''} /> Анализировать
          </button>
          {current && (
            <button
              title="Удалить ролик и результат"
              onClick={async () => {
                if (busy) return
                await api.deleteVideo(current.id).catch(() => {})
                setCurrent(null)
                const list = await loadList()
                if (list.length > 0) await loadCurrent(list[0].id)
              }}
              className="bg-white border border-line hover:border-red-400 hover:text-red-600 text-muted px-3 py-2.5 rounded-xl"
            >
              <Trash2 size={16} />
            </button>
          )}
        </div>
      </div>

      {/* Трекер этапов */}
      <div className="flex items-center gap-2 mt-5 text-[13px]">
        {['Загрузка', 'Анализ', 'Готово'].map((label, i) => (
          <div key={label} className="flex items-center gap-2">
            <span
              className={
                'w-6 h-6 rounded-full flex items-center justify-center text-[12px] font-bold ' +
                (stage >= i ? 'bg-accent text-forest' : 'bg-white border border-line text-muted')
              }
            >
              {i + 1}
            </span>
            <span className={stage >= i ? 'text-ink font-semibold' : 'text-muted'}>{label}</span>
            {i < 2 && <span className="w-8 h-px bg-line mx-1" />}
          </div>
        ))}
      </div>

      {error && (
        <div className="mt-4 bg-red-50 border border-red-200 text-red-700 rounded-xl px-4 py-3 flex items-center gap-2">
          <AlertTriangle size={16} /> {error}
        </div>
      )}

      {!current ? (
        <div className="mt-6 bg-white border border-line rounded-2xl p-10 text-center text-muted">
          Загрузите MP4-ролик с коровами, чтобы запустить анализ
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-[1fr_320px] gap-4 mt-5 items-start">
          <div>
            <VideoPlayer
              videoUrl={`/api/uploads/${current.filename}`}
              events={current.events}
              showBoxes={showBoxes}
              seekTo={seekTo}
            />

            {current.status === 'done' && !current.found_any && (
              <div className="mt-4 bg-white border border-line rounded-2xl p-8 text-center">
                <Film size={28} className="mx-auto text-muted mb-2" />
                <p className="font-semibold text-ink">За весь ролик коровы не обнаружены</p>
                <p className="text-muted text-[13px] mt-1">Кадры без коров остаются без рамок — это нормальный результат.</p>
              </div>
            )}

            {current.status === 'error' && (
              <div className="mt-4 bg-red-50 border border-red-200 rounded-2xl p-6 text-center">
                <AlertTriangle size={28} className="mx-auto text-red-500 mb-2" />
                <p className="font-semibold text-red-700">Не удалось проанализировать ролик</p>
                <p className="text-red-600/80 text-[13px] mt-1">{current.error_message}</p>
                <button
                  onClick={onAnalyze}
                  className="mt-4 bg-forest-btn text-white font-semibold px-4 py-2.5 rounded-xl text-[13px] inline-flex items-center gap-2"
                >
                  <RefreshCw size={15} /> Повторить
                </button>
              </div>
            )}

            <div className="mt-4 bg-accent-soft/30 border border-accent-soft text-forest rounded-xl px-4 py-3 text-[13.5px] font-medium">
              Нажмите на событие, чтобы перейти к этому месту в видео
            </div>
          </div>

          {/* Правая карточка */}
          <div className="bg-white border border-line rounded-2xl p-5 flex flex-col min-h-80">
            {statusPill && (
              <span data-testid="status-pill" className={`self-start text-[12.5px] font-semibold px-3 py-1 rounded-full ${statusPill.cls}`}>
                {statusPill.text}
              </span>
            )}
            <h2 className="text-[18px] font-bold mt-3">События</h2>
            <div className="mt-2 flex-1">
              {current.events.length === 0 ? (
                <p className="text-muted text-[13px] py-4">
                  {current.status === 'done' ? 'Коровы не обнаружены' : 'События появятся после анализа'}
                </p>
              ) : (
                <ul className="flex flex-col">
                  {current.events.map((ev) => (
                    <li key={ev.id}>
                      <button
                        onClick={() => {
                          setActiveEvent(ev.id)
                          setSeekTo({ time: ev.first_seen_sec, nonce: Date.now() })
                        }}
                        className={
                          'w-full text-left px-3 py-2.5 rounded-xl text-[14px] flex gap-2 items-baseline ' +
                          (activeEvent === ev.id ? 'bg-accent-soft/40' : 'hover:bg-cream')
                        }
                      >
                        <span className="tabular-nums font-semibold text-[13px]">{fmtTime(ev.first_seen_sec)}</span>
                        <span>{ev.local_label}</span>
                        {ev.zone_crossing !== 'none' && (
                          <span className="ml-auto text-[11px] text-muted">
                            {ev.zone_crossing === 'in' ? 'вход' : 'выход'}
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              onClick={() => setShowBoxes(!showBoxes)}
              className="mt-4 pt-4 border-t border-line text-[13.5px] font-medium text-forest flex items-center gap-2 self-start"
            >
              {showBoxes ? <Eye size={16} /> : <EyeOff size={16} />}
              {showBoxes ? 'Рамки включены' : 'Рамки скрыты'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
