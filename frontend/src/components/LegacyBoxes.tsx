import { useEffect, useRef } from 'react'
import type { VideoDetail } from '../api'
import { fmtTime } from '../utils'

/** Легаси-оверлей bbox для роликов, проанализированных базовым пайплайном (без frontier-телеметрии). */
export function LegacyBoxes({ current, videoRef }: {
  current: VideoDetail
  videoRef: React.RefObject<HTMLVideoElement | null>
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  useEffect(() => {
    let raf = 0
    const draw = () => {
      raf = requestAnimationFrame(draw)
      const canvas = canvasRef.current
      const video = videoRef.current
      if (!canvas || !video || !video.videoWidth) return
      const wrap = canvas.parentElement
      if (!wrap) return
      const cssW = wrap.clientWidth
      const cssH = wrap.clientHeight
      const dpr = window.devicePixelRatio || 1
      if (canvas.width !== Math.round(cssW * dpr)) canvas.width = Math.round(cssW * dpr)
      if (canvas.height !== Math.round(cssH * dpr)) canvas.height = Math.round(cssH * dpr)
      const ctx = canvas.getContext('2d')!
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, cssW, cssH)

      const t = video.currentTime
      const sx = cssW / (video.videoWidth || 1)
      const sy = cssH / (video.videoHeight || 1)
      for (const ev of current.events) {
        if (t < ev.first_seen_sec - 0.3 || t > ev.last_seen_sec + 0.3) continue
        let best = null as (typeof ev.frames)[number] | null
        for (const f of ev.frames) {
          if (best === null || Math.abs(f.t - t) < Math.abs(best.t - t)) best = f
        }
        if (!best || Math.abs(best.t - t) > 0.35) continue
        for (const [x1n, y1n, x2n, y2n] of best.boxes) {
          const x = x1n * sx, y = y1n * sy, w = (x2n - x1n) * sx, h = (y2n - y1n) * sy
          ctx.strokeStyle = '#16A34A'
          ctx.lineWidth = 1.75
          ctx.strokeRect(x, y, w, h)
          ctx.fillStyle = 'rgba(22, 163, 74, 0.08)'
          ctx.fillRect(x, y, w, h)
          ctx.font = '600 11px "JetBrains Mono", ui-monospace, monospace'
          const tw = ctx.measureText(ev.local_label).width
          ctx.fillStyle = '#16A34A'
          ctx.fillRect(x, y > 22 ? y - 20 : y, tw + 12, 18)
          ctx.fillStyle = '#FFFFFF'
          ctx.fillText(ev.local_label, x + 6, y > 22 ? y - 7 : y + 13)
        }
      }
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [current, videoRef])

  return <canvas ref={canvasRef} className="absolute inset-0 w-full h-full pointer-events-none" />
}


