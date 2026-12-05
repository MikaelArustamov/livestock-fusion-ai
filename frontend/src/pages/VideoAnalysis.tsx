import { useCallback, useEffect, useRef, useState } from 'react'
import { Upload, RefreshCw, AlertTriangle, Film, Eye, EyeOff, Trash2 } from 'lucide-react'
import { api, type Video, type VideoDetail } from '../api'
import { fmtTime } from '../utils'
import { VideoPlayer } from '../components/VideoPlayer'
import { BtnOutline, BtnPrimary, TopBar } from '../components/Shell'

const STAGES = ['Загрузка', 'Анализ', 'Готово']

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
      return await api.video(id)
    } catch {
      return null
    }
  }, [])

  const select = useCallback(async (id: number) => {
    setActiveEvent(null)
    setCurrent(await loadCurrent(id))
  }, [loadCurrent])

  useEffect(() => {
    ;(async () => {
      const list = await loadList()
      if (list.length > 0) setCurrent(await loadCurrent(list[0].id))
    })()
  }, [loadList, loadCurrent])

  useEffect(() => {
    if (!current || (current.status !== 'analyzing' && current.status !== 'uploading')) return
    const t = setInterval(async () => {
      const d = await loadCurrent(current.id)
      if (d) {
        setCurrent(d)
        if (d.status === 'done' || d.status === 'error') loadList()
      }
    }, 1500)
    return () => clearInterval(t)
  }, [current, loadCurrent, loadList])

  const onUpload = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const v = await api.uploadVideo(file)
      await loadList()
      setCurrent(await loadCurrent(v.id))
      await api.analyzeVideo(v.id)
      setCurrent(await loadCurrent(v.id))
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
      setCurrent(await loadCurrent(current.id))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Ошибка запуска анализа')
    } finally {
      setBusy(false)
    }
  }

  const onDelete = async () => {
    if (!current) return
    await api.deleteVideo(current.id).catch(() => {})
    setCurrent(null)
    const list = await loadList()
    if (list.length > 0) setCurrent(await loadCurrent(list[0].id))
  }

  const stage = current?.status === 'done' ? 2 : current?.status === 'analyzing' ? 1 : current?.status === 'uploading' ? 0 : -1
  const statusPill =
    current?.status === 'done'
      ? { text: 'Готово', cls: 'text-ok border-[#BBF7D0] bg-[#F0FDF4]' }
      : current?.status === 'analyzing'
        ? { text: 'Анализ…', cls: 'text-warn border-[#FDE68A] bg-[#FFFBEB]' }
        : current?.status === 'uploading'
          ? { text: 'Загрузка…', cls: 'text-sub border-line bg-surface' }
          : current?.status === 'error'
            ? { text: 'Ошибка', cls: 'text-crit border-[#FECACA] bg-[#FEF2F2]' }
            : null

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Видеоаналитика" subtitle="Сюда загружается MP4 — после анализа появляются рамки и события проходов">
        <select
          className="h-8 px-2 rounded-md bg-surface border border-line text-[13px] outline-none focus:border-meta max-w-48 truncate"
          value={current?.id ?? ''}
          onChange={(e) => {
            const id = Number(e.target.value)
            if (id) select(id)
          }}
        >
          {videos.length === 0 && <option value="">Нет загруженных роликов</option>}
          {videos.map((v) => (
            <option key={v.id} value={v.id}>{v.original_name}</option>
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
        <BtnPrimary onClick={() => fileRef.current?.click()} disabled={busy}>
          <span className="inline-flex items-center gap-1.5"><Upload size={14} strokeWidth={1.6} /> Загрузить видео</span>
        </BtnPrimary>
        <BtnOutline onClick={onAnalyze} disabled={busy || !current || current.status === 'analyzing'}>
          <span className="inline-flex items-center gap-1.5">
            <RefreshCw size={14} strokeWidth={1.6} className={current?.status === 'analyzing' ? 'animate-spin' : ''} />
            Анализировать
          </span>
        </BtnOutline>
        {current && (
          <button
            title="Удалить ролик и результат"
            onClick={onDelete}
            className="h-8 w-8 rounded-md border border-line text-meta hover:text-crit hover:border-crit inline-flex items-center justify-center"
          >
            <Trash2 size={14} strokeWidth={1.6} />
          </button>
        )}
      </TopBar>

      {/* Трекер этапов */}
      <div className="h-9 shrink-0 border-b border-line bg-surface flex items-center px-4 gap-4">
        <span className="label">Конвейер обработки</span>
        <div className="flex items-center gap-2">
          {STAGES.map((label, i) => (
            <div key={label} className="flex items-center gap-2">
              <span
                className={
                  'w-4.5 h-4.5 w-[18px] h-[18px] rounded-full flex items-center justify-center text-[10px] font-semibold mono ' +
                  (stage >= i ? 'bg-forest text-white' : 'border border-line text-meta')
                }
              >
                {i + 1}
              </span>
              <span className={'text-[12.5px] ' + (stage >= i ? 'text-ink font-medium' : 'text-meta')}>{label}</span>
              {i < 2 && <span className="w-6 h-px bg-line mx-1" />}
            </div>
          ))}
        </div>
        {statusPill && (
          <span data-testid="status-pill" className={`ml-auto text-[11px] font-medium px-2 py-[2px] rounded border ${statusPill.cls}`}>
            {statusPill.text}
          </span>
        )}
      </div>

      {error && (
        <div className="px-4 py-2 border-b border-line bg-[#FEF2F2] text-crit text-[13px] flex items-center gap-2">
          <AlertTriangle size={14} strokeWidth={1.6} /> {error}
        </div>
      )}

      {!current ? (
        <div className="flex-1 flex items-center justify-center text-[13px] text-meta">
          Загрузите MP4-ролик с коровами, чтобы запустить анализ
        </div>
      ) : (
        <div className="flex-1 min-h-0 flex">
          {/* Плеер */}
          <div className="flex-1 min-w-0 flex flex-col">
            <div className="p-4 pb-2 flex items-center justify-between">
              <div>
                <span className="text-[13px] font-medium">{current.original_name}</span>
                <span className="mono text-[12px] text-meta ml-2 tabular">
                  {fmtTime(current.duration_sec)} · {current.width}×{current.height}
                </span>
              </div>
              <span className="mono text-[11px] text-meta">Детекция: YOLOv8n + трекинг</span>
            </div>
            <div className="px-4">
              <VideoPlayer
                videoUrl={`/api/uploads/${current.filename}`}
                events={current.events}
                showBoxes={showBoxes}
                seekTo={seekTo}
              />
            </div>

            {current.status === 'done' && !current.found_any && (
              <div className="mx-4 mt-3 border border-line rounded-md px-4 py-3 flex items-center gap-2">
                <Film size={15} strokeWidth={1.6} className="text-meta" />
                <span className="text-[13px]">За весь ролик коровы не обнаружены. Кадры без коров остаются без рамок.</span>
              </div>
            )}

            {current.status === 'error' && (
              <div className="mx-4 mt-3 border border-[#FECACA] bg-[#FEF2F2] rounded-md px-4 py-3">
                <div className="flex items-center gap-2 text-crit text-[13px] font-medium">
                  <AlertTriangle size={14} strokeWidth={1.6} /> Не удалось проанализировать ролик
                </div>
                <p className="text-[12.5px] text-crit/80 mt-1">{current.error_message}</p>
                <BtnOutline onClick={onAnalyze} className="mt-2">
                  <span className="inline-flex items-center gap-1.5"><RefreshCw size={13} strokeWidth={1.6} /> Повторить</span>
                </BtnOutline>
              </div>
            )}

            <div className="mt-auto px-4 py-3 border-t border-line text-[12.5px] text-sub">
              Нажмите на событие в списке справа, чтобы перейти к этому месту видео. Пробел — пауза, стрелки — ±5 с.
            </div>
          </div>

          {/* События */}
          <div className="w-[320px] shrink-0 border-l border-line flex flex-col min-h-0">
            <div className="h-8 shrink-0 bg-surface border-b border-line flex items-center px-4">
              <span className="label">События ({current.events.length})</span>
            </div>
            <div className="flex-1 overflow-y-auto">
              {current.events.length === 0 ? (
                <p className="px-4 py-4 text-[13px] text-meta">
                  {current.status === 'done' ? 'Коровы не обнаружены' : 'События появятся после анализа'}
                </p>
              ) : (
                current.events.map((ev) => (
                  <button
                    key={ev.id}
                    onClick={() => {
                      setActiveEvent(ev.id)
                      setSeekTo({ time: ev.first_seen_sec, nonce: Date.now() })
                    }}
                    className={
                      'w-full h-11 border-b border-line px-4 flex items-center gap-2 text-left hover:bg-surface ' +
                      (activeEvent === ev.id ? 'bg-surface' : '')
                    }
                  >
                    <span className="mono text-[12px] font-medium tabular">{fmtTime(ev.first_seen_sec)}</span>
                    <span className="text-[13px]">{ev.local_label}</span>
                    {ev.zone_crossing !== 'none' && (
                      <span className="ml-auto text-[11px] text-meta">{ev.zone_crossing === 'in' ? 'вход' : 'выход'}</span>
                    )}
                  </button>
                ))
              )}
            </div>
            <button
              onClick={() => setShowBoxes(!showBoxes)}
              className="h-9 shrink-0 border-t border-line px-4 text-[12.5px] font-medium text-sub hover:text-ink hover:bg-surface flex items-center gap-1.5"
            >
              {showBoxes ? <Eye size={14} strokeWidth={1.6} /> : <EyeOff size={14} strokeWidth={1.6} />}
              {showBoxes ? 'Рамки включены' : 'Рамки скрыты'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
