import { useEffect, useMemo, useRef } from 'react'
import type { Telemetry, TelemetryTrack } from '../cvApi'

export interface Layers {
  masks: boolean
  spine: boolean
  roi: boolean
  trails: boolean
  depth: boolean
  bev: boolean
  labels: boolean
}

interface Props {
  videoRef: React.RefObject<HTMLVideoElement | null>
  telemetry: Telemetry
  layers: Layers
  selected: string | null
  onSelect: (tag: string | null) => void
  fullscreen: boolean
  /** Режим «Фермер»: чистый контур + номер и понятный статус, без ML-слоёв. */
  farmer?: boolean
}

const SEV_FILL: Record<string, string> = {
  critical: 'rgba(220, 38, 38, 0.28)',
  warning: 'rgba(217, 119, 6, 0.20)',
  normal: 'rgba(22, 163, 74, 0.14)',
}
const SEV_STROKE: Record<string, string> = {
  critical: '#DC2626',
  warning: '#D97706',
  normal: '#16A34A',
}

function spineColor(gait: number): string {
  return gait >= 3 ? '#DC2626' : gait === 2 ? '#D97706' : '#16A34A'
}

/** Сквозной Canvas HUD v3 — Progressive Disclosure. */
export function CanvasHUD({ videoRef, telemetry, layers, selected, onSelect, fullscreen, farmer = false }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const bevRef = useRef<HTMLCanvasElement | null>(null)
  const depthCanvas = useRef<HTMLCanvasElement | null>(null)
  const camW = telemetry.video_meta.width || 1
  const camH = telemetry.video_meta.height || 1

  // Отсортированные ключи кадров + интерполяция между ними (плавное движение рамок)
  const frameKeys = useMemo(
    () => Object.keys(telemetry.frames).map(Number).sort((a, b) => a - b),
    [telemetry],
  )
  const getTracksAt = (idx: number): TelemetryTrack[] => {
    if (!frameKeys.length) return []
    let k1 = frameKeys[0]
    let k2: number | null = null
    for (const k of frameKeys) {
      if (k <= idx) k1 = k
      else { k2 = k; break }
    }
    const base = telemetry.frames[String(k1)] ?? []
    if (k2 === null || k2 === k1) return base
    const next = telemetry.frames[String(k2)] ?? []
    const byId = new Map(next.map((t) => [t.track_id, t]))
    const a = Math.min(1, Math.max(0, (idx - k1) / (k2 - k1)))
    const lerp = (u: number, v: number) => u + (v - u) * a
    return base.map((tr) => {
      const nx = byId.get(tr.track_id)
      if (!nx) return tr
      const out = { ...tr, bbox: tr.bbox.map((v, i) => lerp(v, nx.bbox[i])) }
      if (tr.mask_poly.length === nx.mask_poly.length && tr.mask_poly.length > 0) {
        out.mask_poly = tr.mask_poly.map(([px, py], i) => [lerp(px, nx.mask_poly[i][0]), lerp(py, nx.mask_poly[i][1])])
      }
      if (tr.spine_arc.length === nx.spine_arc.length && tr.spine_arc.length > 0) {
        out.spine_arc = tr.spine_arc.map(([px, py], i) => [lerp(px, nx.spine_arc[i][0]), lerp(py, nx.spine_arc[i][1])])
      }
      return out
    })
  }

  // Кэш BEV-фона (секция сверху)
  useEffect(() => {
    if (!layers.bev) return
    const c = document.createElement('canvas')
    c.width = 140
    c.height = 100
    const ctx = c.getContext('2d')!
    ctx.fillStyle = '#0E211A'
    ctx.fillRect(0, 0, 140, 100)
    ctx.strokeStyle = 'rgba(255,255,255,0.14)'
    ctx.setLineDash([3, 3])
    for (let i = 1; i < 4; i++) {
      ctx.beginPath()
      ctx.moveTo(0, (i * 100) / 4)
      ctx.lineTo(140, (i * 100) / 4)
      ctx.stroke()
    }
    ctx.setLineDash([])
    bevRef.current = c
  }, [layers.bev])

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
      if (!frameKeys.length) return
      const tracks: TelemetryTrack[] = getTracksAt(idx)

      const sx = cssW / camW
      const sy = cssH / camH

      // Режим «Фермер»: чистый контур + номер и понятный статус
      if (farmer) {
        // «живой анализ»: бегущая скан-линия + пульсирующий индикатор
        const scanX = ((t * 140) % (cssW + 240)) - 120
        const grad = ctx.createLinearGradient(scanX - 90, 0, scanX + 90, 0)
        grad.addColorStop(0, 'rgba(94, 194, 18, 0)')
        grad.addColorStop(0.5, 'rgba(94, 194, 18, 0.14)')
        grad.addColorStop(1, 'rgba(94, 194, 18, 0)')
        ctx.fillStyle = grad
        ctx.fillRect(scanX - 90, 0, 180, cssH)
        ctx.fillStyle = 'rgba(94, 194, 18, 0.45)'
        ctx.fillRect(scanX, 0, 1.5, cssH)

        const BEH: Record<string, string> = {
          'Кормление': 'Ест', 'Пастьба': 'Ест', 'Лежание': 'Лежит',
          'Стоит': 'Стоит', 'Ходьба': 'Идёт',
        }
        const pulse = 0.5 + 0.5 * Math.sin(t * 5)

        for (const tr of tracks) {
          const [x1, y1, x2, y2] = tr.bbox
          const px1 = x1 * sx, py1 = y1 * sy, px2 = x2 * sx, py2 = y2 * sy
          const isSel = selected === tr.cow_id
          const sick = tr.gait_score >= 2
          const color = sick ? '#E11D48' : '#5EC212'

          // пульсирующий ореол у проблемных — сразу видно, кого осматривать
          if (sick) {
            ctx.strokeStyle = `rgba(225, 29, 72, ${0.18 + 0.22 * pulse})`
            ctx.lineWidth = 9
            ctx.beginPath()
            ctx.roundRect(px1 - 3, py1 - 3, px2 - px1 + 6, py2 - py1 + 6, 16)
            ctx.stroke()
          }

          // мягкая заливка + контур
          ctx.fillStyle = sick ? `rgba(225, 29, 72, ${0.10 + 0.05 * pulse})` : 'rgba(94, 194, 18, 0.07)'
          ctx.beginPath()
          ctx.roundRect(px1, py1, px2 - px1, py2 - py1, 14)
          ctx.fill()
          if (isSel) {
            ctx.strokeStyle = 'rgba(255, 255, 255, 0.9)'
            ctx.lineWidth = 5.5
            ctx.stroke()
          }
          ctx.strokeStyle = color
          ctx.lineWidth = isSel ? 3 : 2.2
          ctx.stroke()

          // угловые акценты
          const cl = Math.min(16, (px2 - px1) * 0.2)
          ctx.strokeStyle = color
          ctx.lineWidth = isSel ? 4 : 3
          ctx.lineCap = 'round'
          ctx.beginPath()
          ctx.moveTo(px1, py1 + cl); ctx.lineTo(px1, py1 + 6); ctx.quadraticCurveTo(px1, py1, px1 + 6, py1); ctx.lineTo(px1 + cl, py1)
          ctx.moveTo(px2 - cl, py1); ctx.lineTo(px2 - 6, py1); ctx.quadraticCurveTo(px2, py1, px2, py1 + 6); ctx.lineTo(px2, py1 + cl)
          ctx.moveTo(px2, py2 - cl); ctx.lineTo(px2, py2 - 6); ctx.quadraticCurveTo(px2, py2, px2 - 6, py2); ctx.lineTo(px2 - cl, py2)
          ctx.moveTo(px1 + cl, py2); ctx.lineTo(px1 + 6, py2); ctx.quadraticCurveTo(px1, py2, px1, py2 - 6); ctx.lineTo(px1, py2 - cl)
          ctx.stroke()
          ctx.lineCap = 'butt'

          // чип: что можно оценить всегда (поведение), статус походки — когда оценена
          const label = sick ? tr.gait_label
            : tr.gait_score === 1 ? 'Норма'
            : (BEH[tr.behavior] ?? '')
          const chip = label
            ? `№ ${tr.cow_id.replace('#', '')} · ${label}`
            : `№ ${tr.cow_id.replace('#', '')}`
          ctx.font = '600 13px Inter, system-ui, sans-serif'
          const tw = ctx.measureText(chip).width
          const chipH = 26
          const chipY = py1 - chipH - 7 < 0 ? py1 + 7 : py1 - chipH - 7
          ctx.save()
          ctx.shadowColor = 'rgba(20, 23, 21, 0.18)'
          ctx.shadowBlur = 8
          ctx.shadowOffsetY = 2
          ctx.fillStyle = sick ? 'rgba(225, 29, 72, 0.95)' : 'rgba(255, 255, 255, 0.96)'
          ctx.beginPath()
          ctx.roundRect(px1, chipY, tw + 30, chipH, 13)
          ctx.fill()
          ctx.restore()
          ctx.beginPath()
          ctx.arc(px1 + 12, chipY + chipH / 2, 3.5, 0, Math.PI * 2)
          ctx.fillStyle = sick ? '#FFFFFF' : '#5EC212'
          ctx.fill()
          ctx.fillStyle = sick ? '#FFFFFF' : '#141715'
          ctx.fillText(chip, px1 + 21, chipY + 17.5)
        }

        // индикатор «CV-анализ активен» в углу кадра
        const badge = 'CV-АНАЛИЗ'
        ctx.font = '600 11px Inter, system-ui, sans-serif'
        const bw = ctx.measureText(badge).width
        ctx.fillStyle = 'rgba(20, 23, 21, 0.55)'
        ctx.beginPath()
        ctx.roundRect(10, 10, bw + 34, 24, 12)
        ctx.fill()
        ctx.beginPath()
        ctx.arc(24, 22, 4, 0, Math.PI * 2)
        ctx.fillStyle = `rgba(94, 194, 18, ${0.45 + 0.55 * pulse})`
        ctx.fill()
        ctx.fillStyle = '#FFFFFF'
        ctx.fillText(badge, 34, 26)
        return
      }

      // ROI-зоны
      if (layers.roi) {
        const bands: [string, number, number][] = [
          ['Кормовой стол', 0, 0.34],
          ['Проход', 0.34, 0.66],
          ['Зона отдыха', 0.66, 1],
        ]
        for (const [name, a, b] of bands) {
          ctx.fillStyle = 'rgba(249, 249, 248, 0.06)'
          ctx.fillRect(0, a * cssH, cssW, (b - a) * cssH)
          ctx.fillStyle = 'rgba(255,255,255,0.45)'
          ctx.font = '10px "JetBrains Mono", ui-monospace'
          ctx.fillText(name, 8, (a + (b - a) / 2) * cssH + 3)
        }
        ctx.strokeStyle = 'rgba(255,255,255,0.18)'
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(0, 0.34 * cssH); ctx.lineTo(cssW, 0.34 * cssH)
        ctx.moveTo(0, 0.66 * cssH); ctx.lineTo(cssW, 0.66 * cssH)
        ctx.stroke()
      }

      // 3D-глубина: мягкий синий градиент снизу (дальше = светлее)
      if (layers.depth) {
        const g = ctx.createLinearGradient(0, cssH * 0.4, 0, cssH)
        g.addColorStop(0, 'rgba(59, 130, 246, 0.06)')
        g.addColorStop(1, 'rgba(59, 130, 246, 0.02)')
        ctx.fillStyle = g
        ctx.fillRect(0, cssH * 0.4, cssW, cssH * 0.6)
      }

      // Коровы
      for (const tr of tracks) {
        const [x1, y1, x2, y2] = tr.bbox
        const px1 = x1 * sx, py1 = y1 * sy, px2 = x2 * sx, py2 = y2 * sy
        const isSel = selected === tr.cow_id
        const problem = tr.gait_score >= 2 || tr.isolated
        const dimmed = selected !== null && !isSel

        // Маска
        if (layers.masks && tr.mask_poly.length > 2) {
          ctx.beginPath()
          ctx.moveTo(tr.mask_poly[0][0] * sx, tr.mask_poly[0][1] * sy)
          for (const [px, py] of tr.mask_poly.slice(1)) ctx.lineTo(px * sx, py * sy)
          ctx.closePath()
          if (problem) {
            ctx.fillStyle = SEV_FILL[tr.status] ?? SEV_FILL.normal
            ctx.fill()
            ctx.strokeStyle = isSel ? '#111312' : (SEV_STROKE[tr.status] ?? SEV_STROKE.normal)
            ctx.lineWidth = isSel ? 2 : 1.2
            ctx.stroke()
          } else if (!dimmed) {
            ctx.strokeStyle = 'rgba(22, 163, 74, 0.75)'
            ctx.lineWidth = 1.2
            ctx.stroke()
          } else {
            ctx.strokeStyle = 'rgba(22, 163, 74, 0.25)'
            ctx.lineWidth = 1
            ctx.stroke()
          }
        }

        // Проблемная: дуга хребта + копыта + бейдж
        if (problem && !dimmed && layers.spine && tr.spine_arc.length >= 3) {
          ctx.beginPath()
          ctx.moveTo(tr.spine_arc[0][0] * sx, tr.spine_arc[0][1] * sy)
          for (const [px, py] of tr.spine_arc.slice(1)) ctx.lineTo(px * sx, py * sy)
          ctx.strokeStyle = spineColor(tr.gait_score)
          ctx.lineWidth = 2.5
          ctx.stroke()
          for (const [hx, hy] of tr.hooves) {
            ctx.beginPath()
            ctx.arc(hx * sx, hy * sy, 2.5, 0, Math.PI * 2)
            ctx.fillStyle = '#DC2626'
            ctx.fill()
          }
          ctx.font = '11px "JetBrains Mono", ui-monospace'
          ctx.fillStyle = '#DC2626'
          ctx.fillText(`${tr.gait_label}`, px1, py2 + 13)
        }

        // Траектории выбранной
        if (layers.trails && (isSel || selected === null) && tr.trail.length > 1) {
          ctx.beginPath()
          ctx.moveTo(tr.trail[0][0] * sx, tr.trail[0][1] * sy)
          for (const [tx, ty] of tr.trail.slice(1)) ctx.lineTo(tx * sx, ty * sy)
          ctx.strokeStyle = isSel ? 'rgba(17, 19, 18, 0.75)' : 'rgba(17, 19, 18, 0.28)'
          ctx.lineWidth = isSel ? 2 : 1.2
          ctx.stroke()
        }

        // Чип ID
        const chip = problem ? `${tr.cow_id} · ${tr.gait_label}` : tr.cow_id
        ctx.font = '11px "JetBrains Mono", ui-monospace'
        const tw = ctx.measureText(chip).width
        const chipH = 18
        const chipY = py1 - chipH - 4 < 0 ? py1 + 4 : py1 - chipH - 4
        ctx.fillStyle = problem ? 'rgba(220, 38, 38, 0.85)' : 'rgba(17, 19, 18, 0.6)'
        ctx.beginPath()
        ctx.roundRect(px1, chipY, tw + 12, chipH, 4)
        ctx.fill()
        ctx.fillStyle = problem ? '#FFFFFF' : '#F0FDF4'
        ctx.fillText(chip, px1 + 6, chipY + 13)

        // Выделенная: угловые маркеры
        if (isSel) {
          const len = 12
          ctx.strokeStyle = '#132A22'
          ctx.lineWidth = 2
          ctx.beginPath()
          ctx.moveTo(px1, py1 + len); ctx.lineTo(px1, py1); ctx.lineTo(px1 + len, py1)
          ctx.moveTo(px2 - len, py1); ctx.lineTo(px2, py1); ctx.lineTo(px2, py1 + len)
          ctx.moveTo(px2, py2 - len); ctx.lineTo(px2, py2); ctx.lineTo(px2 - len, py2)
          ctx.moveTo(px1 + len, py2); ctx.lineTo(px1, py2); ctx.lineTo(px1, py2 - len)
          ctx.stroke()
        }
      }

      // BEV-радар
      if (layers.bev && bevRef.current) {
        const rw = 140, rh = 100
        ctx.save()
        ctx.globalAlpha = 0.9
        ctx.drawImage(bevRef.current, 8, cssH - rh - 8, rw, rh)
        ctx.fillStyle = '#A3E635'
        for (const tr of tracks) {
          if (!tr.bev_xy) continue
          const bx = 8 + (tr.bev_xy[0] || 0) * (rw - 12) + 6
          const by = 100 + 8 - (tr.bev_xy[1] || 0) * (rh - 12) + 6 - 12
          ctx.beginPath()
          ctx.arc(bx, by, 3, 0, Math.PI * 2)
          ctx.fill()
        }
        ctx.restore()
      }
    }
    raf = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(raf)
  }, [videoRef, telemetry, layers, selected, fullscreen, camW, camH, frameKeys])

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video) return
    const rect = canvas.getBoundingClientRect()
    const vx = (e.clientX - rect.left) * (camW / rect.width)
    const vy = (e.clientY - rect.top) * (camH / rect.height)
    const idx = Math.floor(video.currentTime * (telemetry.video_meta.fps || 30))
    for (const tr of getTracksAt(idx)) {
      const [x1, y1, x2, y2] = tr.bbox
      if (vx >= x1 && vx <= x2 && vy >= y1 && vy <= y2) {
        onSelect(selected === tr.cow_id ? null : tr.cow_id)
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
