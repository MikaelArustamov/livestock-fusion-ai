// Frontier CV-пайплайн: покадровый JSON телеметрии

export interface TelemetryTrack {
  track_id: number
  cow_id: string
  reid_conf: number
  conf: number
  bbox: number[]
  mask_poly: [number, number][]
  keypoints: number[][]
  trail: [number, number][]
  behavior: string
  behavior_conf: number
  lameness_pct: number
  activity_pct: number
  status: string
  back_arch?: number
}

export interface Telemetry {
  video_meta: { fps: number; width: number; height: number; duration_sec: number; model: string }
  perf_metrics: { processing_fps: number; inference_ms: number; avg_conf: number; unique_cows: number; total_passes: number }
  session_summary: { group_name: string; avg_activity_pct: number; avg_lying_hours: number; lameness_flagged: number; group_health_index: number; activity_sparkline: number[] }
  events: { ts: number; cow_id: string; track_id: number; title: string; behavior: string; activity_pct: number; lameness_pct: number; severity: string }[]
  heatmap_grid: number[][]
  frames: Record<string, TelemetryTrack[]>
}

export const cvApi = {
  telemetry: (videoId: number) => request<Telemetry>(`/api/videos/${videoId}/telemetry`),
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch { /* ignore */ }
    throw new Error(String(detail))
  }
  return res.json() as Promise<T>
}
