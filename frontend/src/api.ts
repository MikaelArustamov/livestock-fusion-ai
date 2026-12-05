// Контракты API бэкенда «СтартСтада»

export interface Cow {
  id: number
  tag_number: string
  name: string
  group_name: string
  status: string
}

export interface Device {
  id: number
  device_code: string
  model_name: string
  status: 'online' | 'offline'
  is_simulated: boolean
  current_cow: Cow | null
}

export interface TrackFrame {
  t: number
  boxes: [number, number, number, number][] // x1,y1,x2,y2 в процентах
}

export interface DetectionEvent {
  id: number
  local_label: string
  first_seen_sec: number
  last_seen_sec: number
  zone_crossing: 'none' | 'in' | 'out'
  visual_tag_confirmed: boolean
  frames: TrackFrame[]
}

export interface Video {
  id: number
  filename: string
  original_name: string
  duration_sec: number
  width: number
  height: number
  status: 'uploading' | 'analyzing' | 'done' | 'error'
  error_message: string | null
  found_any: boolean
  created_at: string
}

export interface VideoDetail extends Video {
  events: DetectionEvent[]
}

export interface DashboardEvent {
  id: number
  timestamp: string
  event_type: string
  cow: Cow | null
  description: string
  is_test: boolean
}

export interface Dashboard {
  cows_total: number
  devices_online: number
  devices_total: number
  videos_analyzed: number
  events: DashboardEvent[]
  devices: Device[]
}

export type QualityStatus = 'ok' | 'zero' | 'missing' | 'stale' | 'offline'

export interface TimelinePoint {
  timestamp: string
  metric_type: string
  value: number | null
  unit: string
  quality_status: QualityStatus
  is_test: boolean
  source: string
  camera_event: string | null
}

export interface CowDetail extends Cow {
  current_device: Device | null
  confirmed_passages: { timestamp: string; source: string; description: string; local_label: string | null }[]
  timeline: TimelinePoint[]
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = body.detail ?? detail
    } catch {
      /* ignore */
    }
    throw new Error(String(detail))
  }
  return res.json() as Promise<T>
}

export const api = {
  dashboard: () => request<Dashboard>('/api/dashboard'),
  cows: (search = '') => request<Cow[]>(`/api/cows?search=${encodeURIComponent(search)}`),
  cow: (id: number) => request<CowDetail>(`/api/cows/${id}`),
  devices: () => request<Device[]>('/api/devices'),
  assign: (deviceCode: string, cowTag: string) =>
    request<{ device: Device; unassigned_from: Cow | null; assigned_to: Cow }>(
      `/api/devices/${encodeURIComponent(deviceCode)}/assign`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cow_tag: cowTag }),
      },
    ),
  telemetrySimulate: () => request<{ created: number }>('/api/telemetry/simulate', { method: 'POST' }),
  telemetryTest: () =>
    request<{ status: string; reading_id: number | null }>('/api/telemetry/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        device_code: 'SIM-0001',
        metric_type: 'temperature',
        value: 38.9,
        unit: '°C',
        source: 'external-test',
        is_test: true,
        // Ключ стабилен в рамках сессии страницы: повторная отправка даёт duplicate_ignored
        idempotency_key: window.__telemetryTestKey ?? (window.__telemetryTestKey = `ui-test-${Date.now()}`),
      }),
    }),
  videos: () => request<Video[]>('/api/videos'),
  video: (id: number) => request<VideoDetail>(`/api/videos/${id}`),
  uploadVideo: async (file: File): Promise<Video> => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch('/api/videos/upload', { method: 'POST', body: form })
    if (!res.ok) {
      const body = await res.json().catch(() => null)
      throw new Error(String(body?.detail ?? 'Ошибка загрузки'))
    }
    return res.json()
  },
  analyzeVideo: (id: number) => request<Video>(`/api/videos/${id}/analyze`, { method: 'POST' }),
  deleteVideo: (id: number) => request<{ status: string }>(`/api/videos/${id}`, { method: 'DELETE' }),
}


// ---------- Группы и надои ----------

export interface GroupShort {
  id: number
  name: string
  cow_count: number
  weekly_plan_liters: number
  weekly_actual_liters: number
  deficit_liters: number
  deficit_pct: number
  status: 'normal' | 'warning' | 'critical'
  flagged_cows_count: number
  week_label: string
}

export interface GroupCulprit {
  cow_id: number
  tag_number: string
  name: string
  estimated_loss_liters: number
  contribution_pct: number
  risk_score: number
  suspected_cause: string
  cv_findings: string[]
  biometric_findings: string[]
  metrics: Record<string, number | null>
}

export interface GroupDetail extends GroupShort {
  culprits: GroupCulprit[]
  healthy_count: number
  ai_summary: { summary: string; priority_actions: string[]; source_doc: string; llm_mode?: string }
}

export const groupsApi = {
  list: () => request<GroupShort[]>('/api/groups'),
  detail: (id: number) => request<GroupDetail>(`/api/groups/${id}`),
  updateYield: (id: number, liters: number) =>
    request<GroupDetail>(`/api/groups/${id}/yield`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ weekly_actual_liters: liters }),
    }),
}
