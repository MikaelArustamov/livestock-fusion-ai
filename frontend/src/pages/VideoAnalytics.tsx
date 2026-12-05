import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Eye, EyeOff, Film, Layers3, RefreshCw, TrendingUp, Trash2, Upload } from 'lucide-react'
import { api, type Video, type VideoDetail } from '../api'
import { cvApi, type Telemetry } from '../cvApi'
import { fmtTime } from '../utils'
import { CanvasHUD, type Layers } from '../components/CanvasHUD'
import { LegacyBoxes } from '../components/LegacyBoxes'
import { BtnOutline, BtnPrimary, TopBar } from '../components/Shell'

const STAGES = ['Загрузка', 'Анализ', 'Готово']

const LAYER_CHIPS: { key: keyof Layers; label: string }[] = [
  { key: 'masks', label: 'Маски' },
  { key: 'skeleton', label: 'Скелет' },
  { key: 'trails', label: 'Траектории' },
  { key: 'heatmap', label: 'Теплокарта' },
  { key: 'labels', label: 'Подписи' },
]

const DEFAULT_LAYERS: Layers = { masks: true, skeleton: true, trails: false, heatmap: false, labels: true }

export function VideoAnalysisPage() {
  const [videos, setVideos] = useState<Video[]>([])
  const [current, setCurrent] = useState<VideoDetail | null>(null)
  const [telemetry, setTelemetry] = useState<Telemetry | null>(null)
  const [layers, setLayers] = useState<Layers>(DEFAULT_LAYERS)
  const [selected, setSelected] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activeEvent, setActiveEvent] = useState<number | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)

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
    setSelected(null)
    setTelemetry(null)
    setCurrent(await loadCurrent(id))
  }, [loadCurrent])

  useEffect(() => {
    ;(async () => {
      const list = await loadList()
      if (list.length > 0) setCurrent(await loadCurrent(list[0].id))
    })()
  }, [loadList, loadCurrent])

  // Телеметрия frontier-пайплайна
  useEffect(() => {
    if (!current || current.status !== 'done') {
      setTelemetry(null)
      return
    }
    cvApi.telemetry(current.id).then(setTelemetry).catch(() => setTelemetry(null))
  }, [current])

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
    setTelemetry(null)
    const list = await loadList()
    if (list.length > 0) setCurrent(await loadCurrent(list[0].id))
  }

  const seekTo = (ts: number) => {
    if (videoRef.current) videoRef.current.currentTime = ts
  }

  const perf = telemetry?.perf_metrics
  const session = telemetry?.session_summary
  const spark = session?.activity_sparkline ?? []
  const sparkMax = Math.max(1, ...spark)

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Видеоаналитика">
        <select
          className="h-8 px-2 rounded-md bg-surface border border-line text-[13px] outline-none focus:border-meta max-w-44 truncate"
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
        <BtnPrimary className="whitespace-nowrap" onClick={() => fileRef.current?.click()} disabled={busy}>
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

      {/* Конвейер + статус frontier-модели */}
      <div className="h-9 shrink-0 border-b border-line bg-surface flex items-center px-4 gap-4">
        <span className="label">Конвейер</span>
        <div className="flex items-center gap-2">
          {STAGES.map((label, i) => {
            const stage = current?.status === 'done' ? 2 : current?.status === 'analyzing' ? 1 : current?.status === 'uploading' ? 0 : -1
            return (
              <div key={label} className="flex items-center gap-2">
                <span className={'w-[18px] h-[18px] rounded-full flex items-center justify-center text-[10px] font-semibold mono ' + (stage >= i ? 'bg-forest text-white' : 'border border-line text-meta')}>
                  {i + 1}
                </span>
                <span className={'text-[12.5px] ' + (stage >= i ? 'text-ink font-medium' : 'text-meta')}>{label}</span>
                {i < 2 && <span className="w-6 h-px bg-line mx-1" />}
              </div>
            )
          })}
        </div>
        {telemetry && (
          <span className="mono text-[11px] text-meta ml-auto tabular hidden lg:inline">
            {telemetry.video_meta.model}
          </span>
        )}
        {statusPill(current)}
      </div>

      {error && (
        <div className="px-4 py-2 border-b border-line bg-[#FEF2F2] text-crit text-[13px] flex items-center gap-2">
          <AlertTriangle size={14} strokeWidth={1.6} /> {error}
        </div>
      )}

      {!current ? (
        <div className="flex-1 flex items-center justify-center text-[13px] text-meta">
          Загрузите MP4-ролик с коровами, чтобы запустить frontier-анализ
        </div>
      ) : (
        <div className="flex-1 min-h-0 flex flex-col xl:flex-row">
          {/* Плеер + телеметрия */}
          <div className="flex-1 min-w-0 flex flex-col overflow-y-auto">
            <div className="px-4 pt-3 pb-2 flex items-center justify-between flex-wrap gap-2">
              <div>
                <span className="text-[13px] font-medium">{current.original_name}</span>
                <span className="mono text-[12px] text-meta ml-2 tabular">
                  {fmtTime(current.duration_sec)} · {current.width}×{current.height}
                </span>
              </div>
              {perf && (
                <div className="mono text-[11px] text-sub tabular flex items-center gap-3 flex-wrap">
                  <span>Кадры/сек: <b className="text-ink">{perf.processing_fps}</b></span>
                  <span>Инференс: <b className="text-ink">{perf.inference_ms} мс</b></span>
                  <span>Avg Conf: <b className="text-ink">{Math.round(perf.avg_conf * 100)}%</b></span>
                  <span>В кадре: <b className="text-ink">{maxTracks(telemetry)}</b></span>
                  <span className="hidden xl:inline">YOLO11s-seg + RTMPose/скелет + Re-ID</span>
                </div>
              )}
            </div>

            <div className="px-4 relative">
              <div className="relative rounded-md overflow-hidden border border-line bg-forest-deep">
                <video
                  ref={videoRef}
                  src={`/api/uploads/${current.filename}`}
                  className="w-full block bg-black"
                  playsInline
                  muted
                  autoPlay
                  loop
                />
                {telemetry ? (
                  <CanvasHUD
                    videoRef={videoRef}
                    telemetry={telemetry}
                    layers={layers}
                    selected={selected}
                    onSelect={setSelected}
                  />
                ) : legacyBoxes(current, videoRef)}
              </div>
            </div>

            {/* Тумблеры слоёв */}
            <div className="px-4 py-2.5 flex items-center gap-1.5 flex-wrap">
              <Layers3 size={14} strokeWidth={1.6} className="text-meta mr-1" />
              {telemetry ? (
                LAYER_CHIPS.map(({ key, label }) => (
                  <button
                    key={key}
                    onClick={() => setLayers((prev) => ({ ...prev, [key]: !prev[key] }))}
                    className={'h-7 px-2 text-[12px] font-medium rounded-md border ' + (layers[key] ? 'bg-active text-ink border-line' : 'text-sub border-line hover:text-ink')}
                  >
                    {label}
                  </button>
                ))
              ) : (
                <span className="text-[12px] text-meta">
                  {current.status === 'done'
                    ? 'Frontier-анализ (маски, скелет, Re-ID) не запускался для этого ролика — нажмите «Анализировать»'
                    : 'Слои появятся после анализа'}
                </span>
              )}
              <span className="ml-auto mono text-[11px] text-meta tabular">
                {fmtTime(videoRef.current?.currentTime ?? 0)} / {fmtTime(current.duration_sec)}
              </span>
            </div>

            {current.status === 'done' && !current.found_any && !telemetry && (
              <div className="mx-4 mb-3 border border-line rounded-md px-4 py-3 flex items-center gap-2">
                <Film size={15} strokeWidth={1.6} className="text-meta" />
                <span className="text-[13px]">За весь ролик коровы не обнаружены.</span>
              </div>
            )}

            {current.status === 'error' && (
              <div className="mx-4 mb-3 border border-[#FECACA] bg-[#FEF2F2] rounded-md px-4 py-3">
                <div className="flex items-center gap-2 text-crit text-[13px] font-medium">
                  <AlertTriangle size={14} strokeWidth={1.6} /> Не удалось проанализировать ролик
                </div>
                <p className="text-[12.5px] text-crit/80 mt-1">{current.error_message}</p>
                <BtnOutline onClick={onAnalyze} className="mt-2">
                  <span className="inline-flex items-center gap-1.5"><RefreshCw size={13} strokeWidth={1.6} /> Повторить</span>
                </BtnOutline>
              </div>
            )}
          </div>

          {/* Правая колонка: События + Аналитика сессии */}
          <div className="w-full xl:w-[340px] shrink-0 border-t xl:border-t-0 xl:border-l border-line flex flex-col min-h-0 overflow-y-auto">
            <div className="h-8 shrink-0 bg-surface border-b border-line flex items-center px-4">
              <span className="label">События ({telemetry ? telemetry.events.length : current.events.length})</span>
            </div>
            <div>
              {(telemetry ? telemetry.events : legacyEvents(current)).map((ev, i) => (
                <button
                  key={i}
                  onClick={() => {
                    setActiveEvent(i)
                    seekTo(ev.ts)
                  }}
                  className={'w-full px-4 py-2 border-b border-line text-left hover:bg-surface ' + (activeEvent === i ? 'bg-surface' : '')}
                >
                  <div className="flex items-center gap-2">
                    <span className="mono text-[12px] font-medium tabular">{fmtTime(ev.ts)}</span>
                    <span className="mono text-[12.5px]">{ev.cow_id}</span>
                    <span className={'ml-auto text-[10.5px] font-medium px-1.5 py-[1px] rounded border ' + evSeverityStyle(ev.severity)}>
                      {ev.severity === 'critical' ? 'Аномалия движения' : 'Детекция, трекинг'}
                    </span>
                  </div>
                  <div className="mono text-[11.5px] text-sub tabular mt-0.5 flex gap-3">
                    <span>акт {ev.activity_pct}%</span>
                    <span>хромота {ev.lameness_pct}%</span>
                  </div>
                </button>
              ))}
              {(telemetry ? telemetry.events.length === 0 : current.events.length === 0) && (
                <p className="px-4 py-3 text-[13px] text-meta">События появятся после анализа</p>
              )}
            </div>

            {/* Аналитика сессии */}
            <div className="mt-auto border-t border-line">
              <div className="h-8 bg-surface border-b border-line flex items-center px-4">
                <span className="label">Аналитика сессии ({session?.group_name ?? 'Группа №3'})</span>
              </div>
              <div className="px-4 py-3 grid grid-cols-2 gap-x-4 gap-y-2.5">
                <SessionMetric label="Средняя активность" value={session ? `${session.avg_activity_pct}%` : '—'} />
                <SessionMetric label="Время лежания" value={session ? `${session.avg_lying_hours} ч/сут` : '—'} />
                <SessionMetric label="Выявлено хромоты" value={session ? `${session.lameness_flagged}` : '—'} />
                <SessionMetric label="Индекс группы" value={session ? `${session.group_health_index} / 100` : '—'} />
              </div>
              {spark.length > 1 && (
                <div className="px-4 pb-3">
                  <div className="label mb-1 flex items-center gap-1">
                    <TrendingUp size={12} strokeWidth={1.6} /> Активность (спарклайн)
                  </div>
                  <svg viewBox={`0 0 ${spark.length * 20} 36`} className="w-full h-9">
                    <polyline
                      fill="none"
                      stroke="#132A22"
                      strokeWidth="1.75"
                      points={spark.map((v, i) => `${i * 20 + 4},${34 - (v / sparkMax) * 28}`).join(' ')}
                    />
                    {spark.map((v, i) => (
                      <circle key={i} cx={i * 20 + 4} cy={34 - (v / sparkMax) * 28} r="2" fill="#132A22" />
                    ))}
                  </svg>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function statusPill(current: VideoDetail | null) {
  const cls =
    current?.status === 'done'
      ? 'text-ok border-[#BBF7D0] bg-[#F0FDF4]'
      : current?.status === 'analyzing'
        ? 'text-warn border-[#FDE68A] bg-[#FFFBEB]'
        : current?.status === 'uploading'
          ? 'text-sub border-line bg-surface'
          : current?.status === 'error'
            ? 'text-crit border-[#FECACA] bg-[#FEF2F2]'
            : null
  const text =
    current?.status === 'done' ? 'Готово' :
    current?.status === 'analyzing' ? 'Анализ…' :
    current?.status === 'uploading' ? 'Загрузка…' :
    current?.status === 'error' ? 'Ошибка' : null
  if (!cls || !text) return null
  return (
    <span data-testid="status-pill" className={`text-[11px] font-medium px-2 py-[2px] rounded border ${cls}`}>{text}</span>
  )
}

function maxTracks(t: Telemetry): number {
  return Math.max(0, ...Object.values(t.frames).map((f) => f.length))
}

function evSeverityStyle(sev: string): string {
  return sev === 'critical'
    ? 'bg-[#FEF2F2] text-crit border-[#FECACA]'
    : 'bg-surface text-sub border-line'
}

function SessionMetric({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="label">{label}</div>
      <div className="text-[15px] font-semibold tabular">{value}</div>
    </div>
  )
}

function legacyEvents(current: VideoDetail) {
  return current.events.map((e) => ({
    ts: e.first_seen_sec,
    cow_id: e.local_label,
    title: e.local_label,
    activity_pct: 0,
    lameness_pct: 0,
    severity: 'normal',
  }))
}

function legacyBoxes(current: VideoDetail, videoRef: React.RefObject<HTMLVideoElement | null>) {
  return <LegacyBoxes current={current} videoRef={videoRef} />
}

