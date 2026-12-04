export function fmtTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export function fmtDateTime(iso: string): string {
  const d = new Date(iso + (iso.endsWith('Z') ? '' : 'Z'))
  return d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

export const QUALITY_LABELS: Record<string, string> = {
  ok: 'Норма',
  zero: 'Ноль (0)',
  missing: 'Пропуск',
  stale: 'Устаревшие данные',
  offline: 'Потеря связи',
}

export const QUALITY_STYLES: Record<string, string> = {
  ok: 'bg-green-100 text-green-800',
  zero: 'bg-orange-100 text-orange-800',
  missing: 'bg-gray-200 text-gray-600',
  stale: 'bg-amber-100 text-amber-800',
  offline: 'bg-red-100 text-red-700',
}

export const METRIC_LABELS: Record<string, string> = {
  temperature: 'Температура, °C',
  activity: 'Активность, ед',
  rumination: 'Жвачка, мин/ч',
  camera: 'Событие камеры',
}
