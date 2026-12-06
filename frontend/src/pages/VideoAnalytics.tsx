import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Maximize2, RefreshCw, Trash2, Upload } from 'lucide-react'
import { api, type Video, type VideoDetail } from '../api'
import { cvApi, type Telemetry, type TelemetryTrack } from '../cvApi'
import { fmtTime } from '../utils'
import { CanvasHUD, type Layers } from '../components/CanvasHUD'
import { LegacyBoxes } from '../components/LegacyBoxes'
import { BtnOutline, BtnPrimary, TopBar } from '../components/Shell'
import { useUi } from '../ui'

const SEG_COLORS: Record<string, string> = {
  'Лежание': 'bg-[#E9EBE7]',
  'Стоит': 'bg-[#E9EBE7]',
  'Кормление': 'bg-[#5EC212]/25',
  'Пастьба': 'bg-[#5EC212]/25',
  'Ходьба': 'bg-[#5EC212]/25',
}

function segColor(seg: { state: string; severity: string }): string {
  if (seg.severity === 'critical') return 'bg-[#E11D48]/70'
  if (seg.severity === 'warning') return 'bg-[#D97706]/60'
  return SEG_COLORS[seg.state] ?? 'bg-[#E9EBE7]'
}

function statusPill(current: VideoDetail | null) {
  const cls =
    current?.status === 'done' ? 'text-[#3E8E0B] bg-active'
    : current?.status === 'analyzing' ? 'text-warn bg-[#FFFBEB]'
    : current?.status === 'uploading' ? 'text-sub bg-surface'
    : current?.status === 'error' ? 'text-crit bg-[#FFF1F3]'
    : null
  const text =
    current?.status === 'done' ? 'Готово'
    : current?.status === 'analyzing' ? 'Анализ…'
    : current?.status === 'uploading' ? 'Загрузка…'
    : current?.status === 'error' ? 'Ошибка' : null
  if (!cls || !text) return null
  return <span data-testid="status-pill" className={`text-[12.5px] font-medium px-3 py-1 rounded-full ${cls}`}>{text}</span>
}

/** Понятные фермеру формулировки. */
function gaitText(gait: number): string {
  return gait >= 3 ? 'Выраженная хромота'
    : gait === 2 ? 'Лёгкая хромота'
    : gait === 1 ? 'Норма'
    : 'Не оценивалась (не шла)'
}
function bcsText(bcs: number | null | undefined): string {
  if (bcs == null) return '—'
  return bcs < 3.0 ? 'Ниже нормы' : bcs > 3.8 ? 'Выше нормы' : 'В норме'
}
function rumText(cpm: number | null | undefined): string {
  if (cpm == null) return '—'
  return cpm >= 40 ? 'Активна' : 'Слабая'
}

export function VideoAnalysisPage() {
  const [videos, setVideos] = useState<Video[]>([])
  const [current, setCurrent] = useState<VideoDetail | null>(null)
  const [telemetry, setTelemetry] = useState<Telemetry | null>(null)
  const [layers, setLayers] = useState<Layers>({ masks: true, spine: true, roi: false, trails: false, depth: false, bev: false, labels: true })
  const [captionsOn, setCaptionsOn] = useState(true)
  const [selected, setSelected] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const [isFs, setIsFs] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const ui = useUi()
  const farmer = ui.viewMode === 'farmer'

  // Адаптивная раскладка по реальной ширине области (панель агента съедает ~380px):
  // широкая — две колонки, узкая — плеер на всю ширину, события и итоги рядом снизу
  const layoutRef = useRef<HTMLDivElement>(null)
  const [isWide, setIsWide] = useState(true)
  useEffect(() => {
    const el = layoutRef.current
    if (!el) return
    const update = () => setIsWide(el.clientWidth >= 1150)
    update()
    const ro = new ResizeObserver(update)
    ro.observe(el)
    return () => ro.disconnect()
    // контейнер появляется только после выбора видео — перевешиваемся на смену ролика
  }, [current?.id])

  const loadList = useCallback(async () => {
    const list = await api.videos()
    setVideos(list)
    return list
  }, [])

  const loadCurrent = useCallback(async (id: number) => {
    try { return await api.video(id) } catch { return null }
  }, [])

  const select = useCallback(async (id: number) => {
    setSelected(null)
    setTelemetry(null)
    setCurrent(await loadCurrent(id))
  }, [loadCurrent])

  // Русские названия видео
  const VIDEO_LABELS: Record<string, string> = {
    '01_barn_feeding.mp4': 'Коровник · Кормовой стол',
    '02_closeup_cows.mp4': 'Крупный план · Детекция и Re-ID',
    '03_feed_bunk_top.mp4': 'Загон · Кормушка сверху',
    '04_rotary_parlor.mp4': 'Коровник · Кормораздатчик',
    '05_rotary_parlor.mp4': 'Доильный зал · Карусель',
  }
  const videoLabel = (v: Video) => VIDEO_LABELS[v.original_name] ?? v.original_name

  useEffect(() => {
    ;(async () => {
      const list = await loadList()
      if (list.length > 0) setCurrent(await loadCurrent(list[0].id))
    })()
  }, [loadList, loadCurrent])

  // Телеметрия (устойчивый поллинг)
  useEffect(() => {
    if (!current || current.status !== 'done') { setTelemetry(null); return }
    let stop = false
    const fetchT = () => {
      if (stop) return
      cvApi.telemetry(current.id)
        .then((t) => { if (!stop) setTelemetry(t) })
        .catch(() => {})
    }
    fetchT()
    const iv = setInterval(fetchT, 5000)
    return () => { stop = true; clearInterval(iv) }
  }, [current])

  // Контекст видео для агента (время обновляем с шагом ~1с)
  useEffect(() => {
    if (!current) { ui.setVideoCtx?.(null); return }
    const push = () => {
      ui.setVideoCtx?.({
        videoId: current.id,
        title: VIDEO_LABELS[current.original_name] ?? current.original_name,
        timeSec: videoRef.current?.currentTime ?? 0,
        selectedTag: selected,
      })
    }
    push()
    const t = setInterval(push, 1500)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current?.id, selected])

  // Перемотка из глобального агента
  useEffect(() => {
    if (ui.seekReq && videoRef.current) {
      videoRef.current.currentTime = ui.seekReq.sec
      videoRef.current.play().catch(() => {})
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ui.seekReq?.nonce])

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

  // Fullscreen
  useEffect(() => {
    const h = () => setIsFs(!!document.fullscreenElement)
    document.addEventListener('fullscreenchange', h)
    return () => document.removeEventListener('fullscreenchange', h)
  }, [])

  const toggleFullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
    else containerRef.current?.requestFullscreen().catch(() => {})
  }

  // Тикер-субтитры по live_captions (только «Тех. CV»)
  const caption = useMemo(() => {
    if (farmer || !telemetry?.live_captions?.length) return null
    const t = videoRef.current?.currentTime ?? 0
    return telemetry.live_captions.find((c) => c.start <= t && t <= c.end) ?? null
  }, [telemetry, currentTime, farmer])

  const perf = telemetry?.perf_metrics
  const tracks = telemetry?.behavior_tracks ?? []
  const events = telemetry?.events ?? []
  const duration = current?.duration_sec || 1

  const selectedTrack = useMemo(() => {
    if (!selected || !telemetry) return null
    const keys = Object.keys(telemetry.frames).map(Number).sort((a, b) => a - b)
    for (let i = keys.length - 1; i >= 0; i--) {
      const tr = telemetry.frames[String(keys[i])].find((x) => x.cow_id === selected)
      if (tr) return tr
    }
    return null
  }, [telemetry, selected])

  // Сводка ролика 2×2 — только то, что можно честно сказать по видео
  const summary = useMemo(() => {
    if (!telemetry) return null
    const bt = telemetry.behavior_tracks ?? []
    const assessed = new Set<string>()
    let actSum = 0
    let actN = 0
    for (const f of Object.values(telemetry.frames ?? {})) {
      for (const tr of f) {
        if (tr.gait_score >= 1) assessed.add(tr.cow_id)
        actSum += tr.activity_pct ?? 0
        actN += 1
      }
    }
    const flagged = new Set(
      (telemetry.events ?? []).filter((e) => e.severity === 'critical' || e.severity === 'warning').map((e) => e.cow_id),
    ).size
    const actAvg = actN ? actSum / actN : 0
    return {
      cows: bt.length,
      assessed: assessed.size,
      flagged,
      activity: actAvg < 20 ? 'Спокойная' : actAvg < 50 ? 'Умеренная' : 'Высокая',
    }
  }, [telemetry])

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
    setCurrentTime(ts)
  }

  const timelineBlock = telemetry && tracks.length > 0 && (
    <div className={'card overflow-hidden ' + (isWide ? 'flex-1 min-h-0 flex flex-col' : 'shrink-0')}>
      <div className="px-6 pt-4 pb-3 shrink-0">
        <h3 className="text-[17px] font-semibold">Активность коров за ролик</h3>
      </div>
      <div className="relative pb-2">
        {tracks.map((b) => (
          <div key={b.cow_id} className="flex items-center h-7 px-6 gap-3">
            <span className="mono text-[12px] w-14 shrink-0 text-sub">{b.cow_id}</span>
            <div className="relative flex-1 h-5 bg-surface rounded-full overflow-hidden">
              {b.segments.map((seg, i) => (
                <button
                  key={i}
                  title={`${seg.label} · ${fmtTime(seg.start)}–${fmtTime(seg.end)}`}
                  onClick={() => { seekTo(seg.start); setSelected(b.cow_id) }}
                  className={'absolute top-0 h-full ' + segColor(seg)}
                  style={{ left: `${(seg.start / duration) * 100}%`, width: `${Math.max(0.5, ((seg.end - seg.start) / duration) * 100)}%` }}
                />
              ))}
            </div>
          </div>
        ))}
        <div
          className="absolute top-0 bottom-0 w-[2px] bg-ink pointer-events-none"
          style={{ left: `calc(1.5rem + 3.5rem + 0.75rem + (100% - 1.5rem - 3.5rem - 0.75rem - 1.5rem) * ${Math.min(1, currentTime / duration)})` }}
        />
      </div>
      <div className="px-6 pb-4 pt-1 flex items-center gap-4 text-[12.5px] text-sub flex-wrap">
        <span className="inline-flex items-center gap-1.5"><span className="w-3.5 h-2.5 rounded-full bg-[#5EC212]/25" /> Активность / кормление</span>
        <span className="inline-flex items-center gap-1.5"><span className="w-3.5 h-2.5 rounded-full bg-[#D97706]/60" /> Лёгкая хромота</span>
        <span className="inline-flex items-center gap-1.5"><span className="w-3.5 h-2.5 rounded-full bg-[#E11D48]/70" /> Выраженная хромота</span>
        <span className="inline-flex items-center gap-1.5"><span className="w-3.5 h-2.5 rounded-full bg-[#E9EBE7]" /> Стоит / отдых</span>
      </div>
    </div>
  )

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Видеоаналитика">
        <select
          className="h-10 px-4 rounded-full bg-white border border-line text-[14px] outline-none focus:border-brand max-w-56 truncate"
          value={current?.id ?? ''}
          onChange={(e) => { const id = Number(e.target.value); if (id) select(id) }}
        >
          {videos.length === 0 && <option value="">Нет загруженных роликов</option>}
          {videos.map((v) => <option key={v.id} value={v.id}>{videoLabel(v)}</option>)}
        </select>
        <input
          ref={fileRef}
          type="file"
          accept="video/mp4,.mp4"
          className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) onUpload(f); e.target.value = '' }}
        />
        <BtnOutline className="whitespace-nowrap" onClick={() => fileRef.current?.click()} disabled={busy}>
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap"><Upload size={15} strokeWidth={1.8} /> Загрузить видео</span>
        </BtnOutline>
        <BtnPrimary onClick={onAnalyze} disabled={busy || !current || current.status === 'analyzing'}>
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            <RefreshCw size={15} strokeWidth={1.8} className={current?.status === 'analyzing' ? 'animate-spin' : ''} /> Анализировать
          </span>
        </BtnPrimary>
        {current && (
          <button title="Удалить" onClick={onDelete} className="h-10 w-10 rounded-full border border-line text-meta hover:text-crit hover:border-crit inline-flex items-center justify-center shrink-0">
            <Trash2 size={15} strokeWidth={1.8} />
          </button>
        )}
      </TopBar>

      {error && (
        <div className="px-6 py-3 border-b border-line bg-[#FFF1F3] text-crit text-[14px] flex items-center gap-2">
          <AlertTriangle size={15} strokeWidth={1.8} /> {error}
        </div>
      )}

      {!current ? (
        <div className="flex-1 flex items-center justify-center">
          <div className="card p-8 text-center max-w-sm">
            <div className="text-[17px] font-semibold">Загрузите видео с коровами</div>
            <p className="text-[14px] text-sub leading-relaxed mt-2">
              MP4-ролик с камеры фермы — система сама найдёт коров и расскажет, кто из них требует внимания.
            </p>
            <BtnPrimary className="mt-5" onClick={() => fileRef.current?.click()}>Загрузить видео</BtnPrimary>
          </div>
        </div>
      ) : (
        <div ref={layoutRef} className="flex-1 min-h-0 flex flex-col p-5 overflow-y-auto">
          <div className={isWide ? 'flex gap-5 flex-1 min-h-0' : 'flex flex-col gap-5'}>
          {/* Левая колонка: плеер + инспектор + таймлайн */}
          <div className="flex-1 min-w-0 flex flex-col gap-4">
            {/* Панель над плеером */}
            <div className="flex items-center justify-between flex-wrap gap-3">
              <div className="flex items-center gap-3 flex-wrap">
                <span className="text-[17px] font-semibold">{videoLabel(current)}</span>
                <span className="text-[13px] text-meta tabular">{fmtTime(current.duration_sec)} · {current.width}×{current.height}</span>
                {statusPill(current)}
              </div>
              <div className="flex items-center gap-1.5 flex-wrap">
                {!farmer && telemetry && ([
                  ['masks', 'Маски'], ['spine', 'Хребет'], ['roi', 'ROI-зоны'],
                  ['trails', 'Траектории'], ['depth', '3D-Глубина'], ['bev', 'BEV-радар'],
                ] as [keyof Layers, string][]).map(([key, label]) => (
                  <button
                    key={key}
                    onClick={() => setLayers((p) => ({ ...p, [key]: !p[key] }))}
                    className={'h-8 px-3 text-[12.5px] font-medium rounded-full border ' +
                      (layers[key] ? 'bg-active text-ink border-[#D8EDBF]' : 'text-sub border-line bg-white hover:text-ink')}
                  >
                    {label}
                  </button>
                ))}
                {!farmer && telemetry && (
                  <button
                    onClick={() => setCaptionsOn(!captionsOn)}
                    className={'h-8 px-3 text-[12.5px] font-medium rounded-full border ' + (captionsOn ? 'bg-active text-ink border-[#D8EDBF]' : 'text-sub border-line bg-white')}
                  >
                    Титры HUD
                  </button>
                )}
                {!farmer && perf && telemetry && (
                  <details className="relative group">
                    <summary className="h-8 px-3 text-[12.5px] font-medium rounded-full border border-line bg-white text-sub hover:text-ink inline-flex items-center gap-1.5 cursor-pointer list-none mono tabular">
                      Оптика {telemetry.camera_health?.exposure ?? '—'} ▾
                    </summary>
                    <div className="absolute right-0 mt-1.5 card p-3.5 z-20 w-64 text-[13px] flex flex-col gap-1.5">
                      <div className="flex justify-between"><span className="text-meta">Инференс</span><b className="mono tabular">{perf.inference_ms} мс</b></div>
                      <div className="flex justify-between"><span className="text-meta">Кадры/сек</span><b className="mono tabular">{perf.processing_fps}</b></div>
                      <div className="flex justify-between"><span className="text-meta">Avg Conf</span><b className="mono tabular">{Math.round(perf.avg_conf * 100)}%</b></div>
                      <div className="flex justify-between"><span className="text-meta">Резкость</span><b className="mono tabular">{telemetry.camera_health?.sharpness_score ?? '—'}/100</b></div>
                      <div className="flex justify-between"><span className="text-meta">Экспозиция</span><b>{telemetry.camera_health?.exposure ?? '—'}</b></div>
                      <div className="flex justify-between"><span className="text-meta">Оптика</span><b>{telemetry.camera_health?.lens_status ?? '—'}</b></div>
                    </div>
                  </details>
                )}
                <button
                  onClick={toggleFullscreen}
                  title="Полный экран"
                  className="h-10 w-10 rounded-full border border-line bg-white text-sub hover:text-ink inline-flex items-center justify-center"
                >
                  <Maximize2 size={15} strokeWidth={1.8} />
                </button>
              </div>
            </div>

            {/* Плеер */}
            <div className="relative" ref={containerRef}>
              <div className="relative rounded-2xl overflow-hidden border border-line bg-ink shadow-[0_2px_12px_rgba(20,23,21,0.03)]">
                <video
                  ref={videoRef}
                  src={`/api/uploads/${current.filename}`}
                  className="w-full block bg-black"
                  playsInline muted autoPlay loop
                  onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
                />
                {telemetry ? (
                  <CanvasHUD
                    videoRef={videoRef}
                    telemetry={telemetry}
                    layers={farmer
                      ? { masks: false, spine: false, roi: false, trails: false, depth: false, bev: false, labels: true }
                      : { ...layers, labels: layers.labels || isFs }}
                    selected={selected}
                    onSelect={setSelected}
                    fullscreen={isFs}
                    farmer={farmer}
                  />
                ) : <LegacyBoxes current={current} videoRef={videoRef} />}

                {/* Тикер-субтитры (только «Тех. CV») */}
                {caption && (isFs || captionsOn) && (
                  <div className="absolute bottom-12 left-1/2 -translate-x-1/2 max-w-[90%]">
                    <div className="bg-black/70 backdrop-blur-md rounded-full px-4 py-2 text-[13px] text-white flex items-center gap-2 whitespace-nowrap overflow-hidden">
                      <span className={'inline-block w-1.5 h-1.5 rounded-full shrink-0 ' + (caption.severity === 'critical' ? 'bg-crit' : caption.severity === 'warning' ? 'bg-warn' : 'bg-ok')} />
                      <span className="mono text-white/60">{fmtTime(caption.start)}</span>
                      <span>{caption.text}</span>
                    </div>
                  </div>
                )}

                {/* Мини-сводка в Fullscreen (только «Тех. CV») */}
                {isFs && telemetry && !farmer && (
                  <div className="absolute top-3 right-3 bg-black/70 backdrop-blur-md rounded-full px-4 py-2 text-[12px] text-white mono tabular flex gap-3">
                    <span>В кадре: <b>{maxTracks(telemetry)}</b></span>
                    <span>Хромота: <b>{telemetry.session_summary?.lameness_flagged ?? 0}</b></span>
                    <span>Ср. BCS: <b>{avgBcs(telemetry)}</b></span>
                  </div>
                )}

                {/* Панель управления в Fullscreen */}
                {isFs && (
                  <div className="absolute bottom-0 inset-x-0 bg-gradient-to-t from-black/80 to-transparent px-5 pb-4 pt-10 flex items-center gap-4">
                    <button onClick={() => { const v = videoRef.current; if (v) v.paused ? v.play().catch(() => {}) : v.pause() }} className="text-white text-[14px] font-medium">
                      {videoRef.current?.paused ? 'Play' : 'Pause'}
                    </button>
                    <div className="flex-1 h-1.5 bg-white/25 rounded-full overflow-hidden">
                      <div className="h-full bg-brand" style={{ width: `${((videoRef.current?.currentTime ?? 0) / (current.duration_sec || 1)) * 100}%` }} />
                    </div>
                    <span className="text-white/80 text-[13px] mono tabular">{fmtTime(videoRef.current?.currentTime ?? 0)}</span>
                    <button onClick={toggleFullscreen} className="text-white text-[13px] border border-white/30 rounded-full px-3 py-1.5">Выход</button>
                  </div>
                )}
              </div>
            </div>

            {/* Карточка выбранной коровы — 1 строка */}
            {selected && selectedTrack && (
              <div className="card px-5 py-3.5 flex items-center gap-4 text-[14px] overflow-x-auto whitespace-nowrap">
                <span className="font-semibold">Корова {selected}</span>
                <span className="text-line">|</span>
                <span>Походка: <b>{gaitText(selectedTrack.gait_score)}</b></span>
                <span className="text-line">|</span>
                <span>Упитанность: <b>{bcsText(selectedTrack.bcs)}</b></span>
                <span className="text-line">|</span>
                <span>Жвачка: <b>{rumText(selectedTrack.rumination_cpm)}</b></span>
                {!farmer && (
                  <>
                    <span className="text-line">|</span>
                    <span className="mono text-[12.5px] text-sub">
                      Re-ID {selectedTrack.reid_conf != null ? `${Math.round(selectedTrack.reid_conf * 100)}%` : '—'}
                      {' · '}спина +{selectedTrack.back_arch_deg}°
                      {' · '}зона {(selectedTrack as TelemetryTrack).zone ?? '—'}
                    </span>
                  </>
                )}
                <button
                  onClick={() => ui.openCowByTag(selected)}
                  className="ml-auto h-9 px-4 text-[13px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover shrink-0"
                >
                  Открыть карточку →
                </button>
              </div>
            )}

            {/* Таймлайн поведения (в широкой раскладке — в левой колонке) */}
            {isWide && timelineBlock}
          </div>

          {/* Правая колонка: события + сводка */}
          <div className={isWide
            ? 'w-[360px] shrink-0 flex flex-col gap-5 min-h-0'
            : 'grid grid-cols-1 lg:grid-cols-2 gap-5 items-start'}>
            <div className={'card overflow-hidden ' + (isWide ? 'flex-1 min-h-0 flex flex-col' : '')}>
              <div className="px-6 pt-5 pb-3 shrink-0">
                <h3 className="text-[17px] font-semibold">Что заметила камера</h3>
                <p className="text-[13px] text-meta mt-0.5">Нажмите на событие — видео перемотается</p>
              </div>
              <div className={'flex flex-col overflow-y-auto ' + (isWide ? 'flex-1 min-h-0' : 'max-h-[380px]')}>
                {events.length === 0 && (
                  <p className="px-6 pb-5 text-[14px] text-sub">События появятся после анализа.</p>
                )}
                {events.map((ev, i) => (
                  <button
                    key={i}
                    onClick={() => { seekTo(ev.ts); setSelected(ev.cow_id) }}
                    className={'px-6 py-3.5 border-t border-line text-left hover:bg-surface ' + (selected === ev.cow_id ? 'bg-surface' : '')}
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="mono text-[13px] font-medium tabular text-sub">{fmtTime(ev.ts)}</span>
                      <span className="text-[14px] font-semibold">{ev.cow_id}</span>
                      <span className={'ml-auto text-[11.5px] font-medium px-2.5 py-[2px] rounded-full ' + (
                        ev.severity === 'critical' ? 'bg-[#FFF1F3] text-crit'
                        : ev.severity === 'warning' ? 'bg-[#FFFBEB] text-warn'
                        : 'bg-active text-[#3E8E0B]')}>
                        {ev.severity === 'critical' ? 'Осмотреть' : ev.severity === 'warning' ? 'Внимание' : 'Норма'}
                      </span>
                    </div>
                    <div className="text-[13.5px] text-sub leading-relaxed mt-1">
                      {ev.severity === 'critical'
                        ? 'Похоже на хромоту при ходьбе — стоит осмотреть'
                        : ev.severity === 'warning'
                        ? 'Походка при ходьбе слегка отличается'
                        : `Смена активности: ${ev.behavior ?? 'движение'}`}
                    </div>
                    {!farmer && (
                      <div className="mono text-[12px] text-meta tabular mt-1 flex gap-3">
                        <span>акт {ev.activity_pct}%</span>
                        <span>хромота {ev.lameness_pct}%</span>
                      </div>
                    )}
                  </button>
                ))}
              </div>
            </div>

            <div className="card overflow-hidden">
              <div className="px-6 pt-5 pb-3">
                <h3 className="text-[17px] font-semibold">Итоги ролика</h3>
              </div>
              <div className="grid grid-cols-2 gap-px bg-line border-t border-line">
                <div className="bg-white px-6 py-4">
                  <div className="text-[13px] text-sub">Коров в кадре</div>
                  <div className="text-[20px] font-semibold tabular mt-0.5">{summary?.cows ?? '—'}</div>
                </div>
                <div className="bg-white px-6 py-4">
                  <div className="text-[13px] text-sub">Требуют осмотра</div>
                  <div className="text-[20px] font-semibold tabular mt-0.5">{summary ? summary.flagged : '—'}</div>
                </div>
                <div className="bg-white px-6 py-4">
                  <div className="text-[13px] text-sub">Оценена походка</div>
                  <div className="text-[20px] font-semibold tabular mt-0.5">
                    {summary ? `${summary.assessed} из ${summary.cows}` : '—'}
                  </div>
                </div>
                <div className="bg-white px-6 py-4">
                  <div className="text-[13px] text-sub">Активность стада</div>
                  <div className="text-[20px] font-semibold mt-0.5">{summary?.activity ?? '—'}</div>
                </div>
              </div>
            </div>
          </div>

          {/* В узкой раскладке таймлайн — после событий и итогов */}
          {!isWide && timelineBlock}
          </div>
        </div>
      )}
    </div>
  )
}

function maxTracks(t: Telemetry): number {
  return Math.max(0, ...Object.values(t.frames).map((f) => f.length))
}

function avgBcs(t: Telemetry): number {
  const vals: number[] = []
  for (const f of Object.values(t.frames)) {
    for (const tr of f) {
      if (tr.bcs != null) vals.push(tr.bcs)
    }
  }
  return vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : 0
}
