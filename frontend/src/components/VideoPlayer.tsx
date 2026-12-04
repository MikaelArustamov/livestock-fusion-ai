import { useCallback, useEffect, useRef, useState } from 'react'
import { Play, Pause } from 'lucide-react'
import type { DetectionEvent } from '../api'
import { fmtTime } from '../utils'

interface Props {
  videoUrl: string
  events: DetectionEvent[]
  showBoxes: boolean
  seekTo: { time: number; nonce: number } | null
}

/** Кастомный плеер: canvas-рамки по currentTime, перемотка мышью/тачем/клавиатурой. */
export function VideoPlayer({ videoUrl, events, showBoxes, seekTo }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)
  const barRef = useRef<HTMLDivElement>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [dragging, setDragging] = useState(false)

  // Рамки: ближайший снапшот по времени
  const boxesAt = useCallback(
    (t: number) => {
      const out: { label: string; box: [number, number, number, number] }[] = []
      for (const ev of events) {
        if (t < ev.first_seen_sec - 0.3 || t > ev.last_seen_sec + 0.3) continue
        let best = null as (typeof ev.frames)[number] | null
        for (const f of ev.frames) {
          if (best === null || Math.abs(f.t - t) < Math.abs(best.t - t)) best = f
        }
        if (best && Math.abs(best.t - t) <= 0.35) {
          for (const box of best.boxes) out.push({ label: ev.local_label, box })
        }
      }
      return out
    },
    [events],
  )

  // Отрисовка рамок в rAF
  useEffect(() => {
    let raf = 0
    const draw = () => {
      const video = videoRef.current
      const canvas = canvasRef.current
      const wrap = wrapRef.current
      if (video && canvas && wrap) {
        if (canvas.width !== wrap.clientWidth || canvas.height !== wrap.clientHeight) {
          canvas.width = wrap.clientWidth
          canvas.height = wrap.clientHeight
        }
        const ctx = canvas.getContext('2d')
        ctx?.clearRect(0, 0, canvas.width, canvas.height)
        if (showBoxes) {
          const W = canvas.width
          const H = canvas.height
          for (const b of boxesAt(video.currentTime)) {
            const x = (b.box[0] / 100) * W
            const y = (b.box[1] / 100) * H
            const w = ((b.box[2] - b.box[0]) / 100) * W
            const h = ((b.box[3] - b.box[1]) / 100) * H
            ctx!.strokeStyle = '#16A34A'
            ctx!.lineWidth = 2.5
            ctx!.strokeRect(x, y, w, h)
            ctx!.fillStyle = 'rgba(22,163,74,0.08)'
            ctx!.fillRect(x, y, w, h)
            ctx!.font = '600 12px Inter, sans-serif'
            const tw = ctx!.measureText(b.label).width
            const ly = y > 24 ? y - 22 : y + 4
            ctx!.fillStyle = '#16A34A'
            ctx!.fillRect(x, ly, tw + 14, 20)
            ctx!.fillStyle = '#FFFFFF'
            ctx!.fillText(b.label, x + 7, ly + 14)
          }
        }
      }
      raf = requestAnimationFrame(draw)
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [boxesAt, showBoxes])

  // Перемотка по клику на событие
  useEffect(() => {
    if (!seekTo || !videoRef.current) return
    videoRef.current.currentTime = seekTo.time
    setTime(seekTo.time)
    videoRef.current.play().catch(() => {})
  }, [seekTo])

  // Клавиатура: пробел и стрелки
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const video = videoRef.current
      if (!video) return
      const tag = (e.target as HTMLElement)?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA') return
      if (e.code === 'Space') {
        e.preventDefault()
        video.paused ? video.play().catch(() => {}) : video.pause()
      } else if (e.code === 'ArrowRight') {
        video.currentTime = Math.min(video.duration || 0, video.currentTime + 5)
      } else if (e.code === 'ArrowLeft') {
        video.currentTime = Math.max(0, video.currentTime - 5)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  const seekFromClientX = (clientX: number) => {
    const video = videoRef.current
    const bar = barRef.current
    if (!video || !bar || !video.duration) return
    const rect = bar.getBoundingClientRect()
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
    video.currentTime = ratio * video.duration
    setTime(video.currentTime)
  }

  // Тач-свайп по видео — перемотка
  const touchX = useRef(0)
  const onTouchStart = (e: React.TouchEvent) => {
    touchX.current = e.touches[0].clientX
  }
  const onTouchMove = (e: React.TouchEvent) => {
    const video = videoRef.current
    if (!video || !video.duration) return
    const dx = e.touches[0].clientX - touchX.current
    if (Math.abs(dx) < 12) return
    touchX.current = e.touches[0].clientX
    video.currentTime = Math.min(video.duration, Math.max(0, video.currentTime + dx / 12))
    setTime(video.currentTime)
  }

  const progress = duration > 0 ? (time / duration) * 100 : 0

  return (
    <div className="relative rounded-2xl overflow-hidden bg-forest-deep" ref={wrapRef}>
      <video
        ref={videoRef}
        src={videoUrl}
        className="w-full block bg-black"
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration)}
        onTimeUpdate={(e) => !dragging && setTime(e.currentTarget.currentTime)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTouchStart={onTouchStart}
        onTouchMove={onTouchMove}
        playsInline
        muted
        autoPlay
      />
      <canvas ref={canvasRef} className="absolute inset-0 w-full h-full pointer-events-none" />

      {/* Нижняя панель */}
      <div className="absolute bottom-0 inset-x-0 bg-gradient-to-t from-black/80 to-transparent px-4 pb-3 pt-8 flex items-center gap-3">
        <button
          onClick={() => {
            const v = videoRef.current
            if (!v) return
            v.paused ? v.play().catch(() => {}) : v.pause()
          }}
          className="text-white hover:text-ok flex items-center gap-2 text-[13px] font-medium shrink-0"
        >
          {playing ? <Pause size={18} /> : <Play size={18} />}
          <span className="hidden sm:inline">{playing ? 'Пауза' : 'Воспроизвести'}</span>
        </button>
        <div
          ref={barRef}
          className="relative flex-1 h-6 flex items-center cursor-pointer group"
          onMouseDown={(e) => {
            setDragging(true)
            seekFromClientX(e.clientX)
            const move = (ev: MouseEvent) => seekFromClientX(ev.clientX)
            const up = () => {
              setDragging(false)
              window.removeEventListener('mousemove', move)
              window.removeEventListener('mouseup', up)
            }
            window.addEventListener('mousemove', move)
            window.addEventListener('mouseup', up)
          }}
          onTouchStart={(e) => {
            setDragging(true)
            seekFromClientX(e.touches[0].clientX)
          }}
          onTouchMove={(e) => seekFromClientX(e.touches[0].clientX)}
          onTouchEnd={() => setDragging(false)}
        >
          <div className="w-full h-1.5 rounded-full bg-white/25 overflow-hidden">
            <div className="h-full bg-ok rounded-full" style={{ width: `${progress}%` }} />
          </div>
          <div
            className="absolute w-3.5 h-3.5 rounded-full bg-ok shadow -translate-x-1/2 group-hover:scale-125"
            style={{ left: `${progress}%` }}
          />
        </div>
        <div className="text-white/90 text-[13px] tabular-nums shrink-0">
          {fmtTime(time)} <span className="text-white/50">/ {fmtTime(duration)}</span>
        </div>
      </div>
    </div>
  )
}
