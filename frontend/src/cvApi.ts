// Frontier CV-пайплайн: покадровый JSON телеметрии

export interface TelemetryTrack {
  track_id: number
  cow_id: string
  reid_conf: number
  conf: number
  bbox: number[]
  mask_poly: [number, number][]
  spine_arc: [number, number][]
  hooves: [number, number][]
  trail: [number, number][]
  bev_xy: [number, number]
  gait_score: number
  gait_label: string
  back_arch_deg: number
  bcs: number
  rumination_cpm: number | null
  behavior: string
  zone: string
  isolated: boolean
  lameness_pct: number
  activity_pct: number
  status: string
  coasted?: boolean
}

export interface Telemetry {
  video_meta: { fps: number; width: number; height: number; duration_sec: number; model: string }
  camera_health: { sharpness_score: number; exposure: string; lens_status: string }
  roi_zones: string[]
  perf_metrics: { processing_fps: number; inference_ms: number; avg_conf: number; pipeline_stack: string[] }
  behavior_tracks: { cow_id: string; segments: { start: number; end: number; state: string; label: string; severity: string }[] }[]
  live_captions: { start: number; end: number; cow_id: string; severity: string; text: string }[]
  session_summary: { unique_cows: number; avg_bcs: number; avg_rumination_cpm: number; lameness_flagged: number; gait_assessed?: number; isolated_count: number }
  events?: { ts: number; cow_id: string; track_id: number; title: string; behavior: string; activity_pct: number; lameness_pct: number; severity: string }[]
  heatmap_grid?: number[][]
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
