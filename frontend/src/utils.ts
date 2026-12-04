/** Парсит ISO-дату и с Z, и с +00:00, и наивную. */
export function parseTs(iso: string): Date {
  if (iso.endsWith('Z') || /[+-]\d{2}:?\d{2}$/.test(iso)) return new Date(iso)
  return new Date(iso + 'Z')
}

/** Убирает служебную markdown-разметку (**, ##, `) из текстов протоколов. */
export function stripMd(text: string): string {
  return text.replace(/\*\*([^*]+)\*\*/g, '$1').replace(/^#{1,3}\s+/gm, '').replace(/`/g, '')
}

export function fmtTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export function fmtClock(iso: string): string {
  const d = new Date(iso + (iso.endsWith('Z') ? '' : 'Z'))
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
}

export function fmtClockSec(iso: string): string {
  const d = new Date(iso + (iso.endsWith('Z') ? '' : 'Z'))
  return d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

export function fmtDateTime(iso: string): string {
  const d = new Date(iso + (iso.endsWith('Z') ? '' : 'Z'))
  return d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

/** Промышленные наименования оборудования (без потребительских брендов). */
export function deviceLabel(code: string, model = ''): string {
  if (code.startsWith('COOSPO')) return 'BLE-HR-01'
  if (model.toLowerCase().includes('virtual')) return 'Мультисенсор (вирт.)'
  return code
}

export const QUALITY_LABELS: Record<string, string> = {
  ok: 'Норма',
  zero: 'Ноль',
  missing: 'Пропуск',
  stale: 'Устарело',
  offline: 'Нет связи',
}

export const METRIC_LABELS: Record<string, string> = {
  temperature: 'Температура',
  activity: 'Активность',
  rumination: 'Жвачка',
  heart_rate: 'Пульс',
  camera: 'Камера',
}

/** Эвристический индекс здоровья (0–100) по активным аномалиям. */
export function healthScore(alerts: { severity: string }[]): number {
  let score = 100
  for (const a of alerts) {
    if (a.severity === 'critical') score -= 30
    else if (a.severity === 'high') score -= 18
    else if (a.severity === 'medium') score -= 8
    else score -= 3
  }
  return Math.max(0, Math.min(100, score))
}

export const QUALITY_STYLES: Record<string, string> = {
  ok: 'bg-[#F0FDF4] text-ok border-[#BBF7D0]',
  zero: 'bg-[#FFFBEB] text-warn border-[#FDE68A]',
  missing: 'bg-surface text-meta border-line',
  stale: 'bg-[#FFFBEB] text-warn border-[#FDE68A]',
  offline: 'bg-[#FEF2F2] text-crit border-[#FECACA]',
}
