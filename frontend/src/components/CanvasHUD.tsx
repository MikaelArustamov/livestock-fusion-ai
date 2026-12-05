import { useEffect, useRef } from 'react'
import type { TelemetryTrack, Telemetry } from '../cvApi'

export interface Layers {
  masks: boolean
  skeleton: boolean
  trails: boolean
  heatmap: boolean
  labels: boolean
}

interface Props {
  videoRef: React.RefObject<HTMLVideoElement | null>
  telemetry: Telemetry
  layers: Layers
  selected: number | null
  onSelect: (trackId: number | null) => void
}

const SKELETON_LINKS: [number, number][] = [
  [0, 1], [1, 2], [2, 3],       // нос-холка-спина-круп (хребет)
  [3, 4], [3, 5], [3, 6], [3, 7], // круп → копыта
]

const MASK_FILL: Record<string, string> = {
  normal: 'rgba(22, 163, 74, 0.18)',
  warning: 'rgba(217, 119, 6, 0.24)',
  critical: 'rgba(220, 38, 38, 0.28)',
}
const MASK_STROKE: Record<string, string> = {
  normal: '#16A34A',
  warning: '#D97706',
  critical: '#DC2626',
}
// Цвет хребта по изгибу: 0 = зелёный, 1 = янтарный, 2+ = красный
function spineColor(arch: number): string {
  if (arch < 1) return '#16A34A'
  if (arch < 2) return '#D97706'
  return '#DC2626'
}

export function CanvasHUD({ videoRef, telemetry, layers, selected, onSelect }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const heatmapCanvas = useRef<HTMLCanvasElement | null>(null)

  // Кэш теплокарты
  useEffect(() => {
    const grid = telemetry.heatmap_grid
    if (!grid?.length) {
      heatmapCanvas.current = null
      return
    }
    const rows = grid.length
    const cols = grid[0].length
    const c = document.createElement('canvas')
    c.width = cols * 8
    c.height = rows * 8
    const ctx = c.getContext('2d')!
    const maxVal = Math.max(1, ...grid.flat())
    ctx.clearRect(0, 0, c.width, c.height)
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        const v = grid[y][x] / maxVal
        if (v < 0.05) continue
        const g = ctx.createRadialGradient(
          x * 8 + 4, y * 8 + 4, 1, x * 8 + 4, y * 8 + 4, 26,
        )
        g.addColorStop(0, `rgba(220, 38, 38, ${0.35 * v})`)
        g.addColorStop(1, 'rgba(220, 38, 38, 0)')
        ctx.fillStyle = g
        ctx.fillRect(x * 8 - 20, y * 8 - 20, 48, 48)
      }
    }
    heatmapCanvas.current = c
  }, [telemetry])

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
      if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
        canvas.width = Math.round(cssW * dpr)
        canvas.height = Math.round(cssH * dpr)
      }
      const ctx = canvas.getContext('2d')!
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
      ctx.clearRect(0, 0, cssW, cssH)

      const t = video.currentTime
      const fps = telemetry.video_meta.fps || 30
      const idx = Math.floor(t * fps)
      const keys = Object.keys(telemetry.frames).map(Number).sort((a, b) => a - b)
      if (!keys.length) return
      let fKey = keys[0]
      for (const k of keys) {
        if (k <= idx) fKey = k
        else break
      }
      const tracks: TelemetryTrack[] = telemetry.frames[String(fKey)] ?? []
      if (!tracks.length && !layers.heatmap) return

      const sx = cssW / (telemetry.video_meta.width || 1)
      const sy = cssH / (video.videoHeight || telemetry.video_meta.height || 1)

      // Слои по порядку
      if (layers.heatmap && heatmapCanvas.current) {
        ctx.save()
        ctx.globalAlpha = 0.75
        ctx.drawImage(heatmapCanvas.current, 0, 0, cssW, cssH)
        ctx.restore()
      }

      for (const tr of tracks) {
        const [x1, y1, x2, y2] = tr.bbox
        const px1 = x1 * sx
        const py1 = y1 * sy
        const px2 = x2 * sx
        const py2 = y2 * sy
        const isSel = selected === tr.track_id

        if (layers.masks && tr.mask_poly.length > 2) {
          ctx.beginPath()
          ctx.moveTo(tr.mask_poly[0][0] * sx, tr.mask_poly[0][1] * sy)
          for (const [px, py] of tr.mask_poly.slice(1)) ctx.lineTo(px * sx, py * sy)
          ctx.closePath()
          ctx.fillStyle = MASK_FILL[tr.status] ?? MASK_FILL.normal
          ctx.fill()
          ctx.lineWidth = 1.5
          ctx.strokeStyle = isSel ? '#111312' : (MASK_STROKE[tr.status] ?? MASK_STROKE.normal)
          ctx.stroke()
        }

        if (layers.skeleton && tr.keypoints.length >= 8) {
          const kp = tr.keypoints
          ctx.lineWidth = 1.5
          for (const [a, b] of SKELETON_LINKS) {
            if (a >= kp.length || b >= kp.length) continue
            ctx.beginPath()
            ctx.moveTo(kp[a][0] * sx, kp[a][1] * sy)
            ctx.lineTo(kp[b][0] * sx, kp[b][1] * sy)
            ctx.strokeStyle = [0, 1, 2].includes(a) && [0, 1, 2].includes(b)
              ? spineColor(tr.back_arch ?? 0)
              : 'rgba(17, 19, 18, 0.55)'
            ctx.stroke()
          }
          for (const [kx, ky, kc] of kp) {
            ctx.beginPath()
            ctx.arc(kx * sx, ky * sy, isSel ? 3 : 2.2, 0, Math.PI * 2)
            ctx.fillStyle = `rgba(17, 19, 18, ${0.35 + (kc ?? 0.9) * 0.5})`
            ctx.fill()
          }
        }

        if (layers.trails && tr.trail.length > 1) {
          ctx.beginPath()
          ctx.moveTo(tr.trail[0][0] * sx, tr.trail[0][1] * sy)
          for (const [tx, ty] of tr.trail.slice(1)) ctx.lineTo(tx * sx, ty * sy)
          ctx.lineTo(px1 + (px2 - px1) / 2, py1 + (py2 - py1) / 2)
          ctx.strokeStyle = isSel ? 'rgba(17, 19, 18, 0.8)' : 'rgba(17, 19, 18, 0.35)'
          ctx.lineWidth = isSel ? 2 : 1.25
          ctx.stroke()
        }

        if (layers.labels) {
          // Тактические уголки bbox
          const len = Math.min(12, (px2 - px1) / 3)
          ctx.strokeStyle = isSel ? '#111312' : (MASK_STROKE[tr.status] ?? MASK_STROKE.normal)
          ctx.lineWidth = isSel ? 2.5 : 1.75
          ctx.beginPath()
          ctx.moveTo(px1, py1 + len); ctx.lineTo(px1, py1); ctx.lineTo(px1 + len, py1)
          ctx.moveTo(px2 - len, py1); ctx.lineTo(px2, py1); ctx.lineTo(px2, py1 + len)
          ctx.moveTo(px2, py2 - len); ctx.lineTo(px2, py2); ctx.lineTo(px2 - len, py2)
          ctx.moveTo(px1 + len, py2); ctx.lineTo(px1, py2); ctx.lineTo(px1, py2 - len)
          ctx.stroke()

          // HUD-плашка
          const lines = [
            `${tr.cow_id} · Re-ID ${Math.round((tr.reid_conf ?? 0) * 100)}%`,
            `${tr.behavior} ${Math.round((tr.behavior_conf ?? 0.9) * 100)}%`,
            `Хромота ${tr.lameness_pct}%`,
          ]
          ctx.font = '11px "JetBrains Mono", ui-monospace, monospace'
          const tw = Math.max(...lines.map((l) => ctx.measureText(l).width))
          const ph = lines.length * 14 + 10
          const plateY = py1 - ph - 6 < 0 ? py2 + 6 : py1 - ph - 6
          ctx.fillStyle = 'rgba(17, 19, 18, 0.82)'
          ctx.beginPath()
          ctx.roundRect(px1, plateY, tw + 16, ph, 4)
          ctx.fill()
          ctx.fillStyle = '#FFFFFF'
          lines.forEach((l, i) => {
            ctx.fillText(l, px1 + 8, plateY + 15 + i * 14)
          })
        }
      }
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [videoRef, telemetry, layers, selected])

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video) return
    const rect = canvas.getBoundingClientRect()
    const vx = (e.clientX - rect.left) * (telemetry.video_meta.width / rect.width)
    const vy = (e.clientY - rect.top) * (telemetry.video_meta.height / rect.height)
    const t = video.currentTime
    const idx = Math.floor(t * (telemetry.video_meta.fps || 30))
    const keys = Object.keys(telemetry.frames).map(Number).sort((a, b) => a - b)
    let fKey = keys[0]
    for (const k of keys) {
      if (k <= idx) fKey = k
      else break
    }
    const tracks: TelemetryTrack[] = telemetry.frames[String(fKey)] ?? []
    for (const tr of tracks) {
      const [x1, y1, x2, y2] = tr.bbox
      if (vx >= x1 && vx <= x2 && vy >= y1 && vy <= y2) {
        onSelect(selected === tr.track_id ? null : tr.track_id)
        return
      }
    }
    onSelect(null)
  }

  return (
    <canvas
      ref={canvasRef}
      onClick={handleClick}
      className="absolute inset-0 w-full h-full cursor-crosshair"
    />
  )
}
