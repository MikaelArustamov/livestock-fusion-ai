// ML-пайплайн: алерты, SSE, статус пайплайна, ассистент

export type Severity = 'low' | 'medium' | 'high' | 'critical'

export interface Alert {
  id?: number
  cow_id: number | null
  anomaly_type: string
  severity: Severity
  title: string
  summary: string
  probable_cause: string
  recommended_actions: string[]
  protocol_source: string
  raw_metrics: Record<string, number | null>
  llm_mode: 'groq_rag' | 'offline_qdrant'
  is_acknowledged: boolean
  created_at: string
}

export interface PipelineStatus {
  event_bus_mode: 'redis' | 'sqlite'
  qdrant_docs_count: number
  llm_configured: boolean
  llm_model: string
  active_alerts_count: number
  demo_mode: boolean
  sse_clients: number
}

export interface AskResult {
  cow_id: number
  cow_tag: string
  question: string
  severity: Severity
  title: string
  summary: string
  probable_cause: string
  recommended_actions: string[]
  protocol_source: string
  llm_mode: string
  generated_at: string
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

export const mlApi = {
  alerts: (params?: { cow_id?: number; unacknowledged_only?: boolean }) => {
    const q = new URLSearchParams()
    if (params?.cow_id) q.set('cow_id', String(params.cow_id))
    if (params?.unacknowledged_only) q.set('unacknowledged_only', 'true')
    return request<Alert[]>(`/api/alerts?${q}`)
  },
  ack: (id: number) => request<{ status: string }>(`/api/alerts/${id}/ack`, { method: 'POST' }),
  pipelineStatus: () => request<PipelineStatus>('/api/pipeline/status'),
  ask: (cowId: number, question: string, history: { role: 'user' | 'assistant'; content: string }[] = []) =>
    request<AskResult>('/api/assistant/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ cow_id: cowId, question, history }),
    }),
  simulate: (scenario: 'tachycardia' | 'hyperthermia' | 'fusion') =>
    request<{ status: string; detail?: string }>(`/api/simulate/${scenario}`, { method: 'POST' }),
}

/** Подписка на SSE-поток алертов. Возвращает функцию закрытия. */
export function subscribeAlerts(onAlert: (a: Alert) => void, onConnect?: () => void): () => void {
  const es = new EventSource('/api/alerts/stream')
  es.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data)
      if (msg.type === 'alert' && msg.alert) onAlert(msg.alert)
      if (msg.type === 'connected') onConnect?.()
    } catch { /* ignore */ }
  }
  es.onerror = () => { /* EventSource переподключается сам */ }
  return () => es.close()
}


// ---------- ИИ-агент ----------

export interface AgentReportCard {
  period: string
  cow_id: string
  risk_level: 'normal' | 'warning' | 'high' | 'critical'
  estimated_milk_loss_l: number
  key_metrics: { label: string; value: string; status: 'normal' | 'warning' | 'critical' }[]
  checklist: string[]
  suspected_cause?: string
}

export interface AgentReply {
  reply_markdown: string
  report_card: AgentReportCard | null
  tools_used: string[]
  sources: string[]
  engine: 'groq_agent' | 'offline_fallback'
}

export interface AgentMessageRow {
  id: number
  role: 'user' | 'assistant'
  content: string
  meta: { report_card?: AgentReportCard | null; tools_used?: string[]; sources?: string[]; engine?: string; mode?: string }
  created_at: string
}

export const agentApi = {
  chat: (payload: { message: string; cow_id?: number; group_id?: number; mode: 'chat' | 'weekly_report'; context?: { page: string | null; cow_id: number | null; group_id: number | null }; history?: { role: string; content: string }[] }) =>
    request<AgentReply>('/api/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  history: (cowId?: number) => request<AgentMessageRow[]>(`/api/agent/history${cowId ? `?cow_id=${cowId}` : ''}`),
  vetSms: (cowId: number, phone?: string) =>
    request<{ status: string; text: string; phone: string | null; provider?: string; detail?: string }>(
      '/api/agent/vet-sms',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ cow_id: cowId, phone: phone ?? null }),
      },
    ),
  clearHistory: (cowId?: number) =>
    request<{ status: string; deleted: number }>(`/api/agent/history${cowId ? `?cow_id=${cowId}` : ''}`, { method: 'DELETE' }),
}
