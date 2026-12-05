import { useEffect, useState } from 'react'
import { Activity, Dog, Video, Cpu, BarChart3, PanelRight } from 'lucide-react'
import { mlApi, type PipelineStatus } from '../mlApi'
import { useUi } from '../ui'

export type PageId = 'overview' | 'animals' | 'groups' | 'video' | 'devices'

const NAV: { id: PageId; label: string; icon: typeof Activity }[] = [
  { id: 'overview', label: 'Обзор', icon: Activity },
  { id: 'animals', label: 'Стадо', icon: Dog },
  { id: 'groups', label: 'Группы и надои', icon: BarChart3 },
  { id: 'video', label: 'Видеоаналитика', icon: Video },
  { id: 'devices', label: 'Датчики', icon: Cpu },
]

function Dot({ ok }: { ok: boolean }) {
  return <span className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${ok ? 'bg-ok' : 'bg-crit'}`} />
}

/** Живой статус ML-пайплайна (11px mono, точки 6px). */
function PipelineFooter() {
  const [st, setSt] = useState<PipelineStatus | null>(null)
  useEffect(() => {
    const load = () => mlApi.pipelineStatus().then(setSt).catch(() => {})
    load()
    const t = setInterval(load, 10000)
    return () => clearInterval(t)
  }, [])
  return (
    <div className="px-3 py-3 border-t border-line flex flex-col gap-1.5">
      <div className="mono text-[11px] leading-4 text-sub flex items-center gap-1.5">
        <Dot ok={st?.event_bus_mode === 'redis'} />
        {st?.event_bus_mode === 'redis' ? 'Redis Streams' : 'SQLite очередь'}
      </div>
      <div className="mono text-[11px] leading-4 text-sub flex items-center gap-1.5">
        <Dot ok={(st?.qdrant_docs_count ?? 0) > 0} />
        Qdrant · {st?.qdrant_docs_count ?? 0} чанков
      </div>
      <div className="mono text-[11px] leading-4 text-sub flex items-center gap-1.5">
        <Dot ok={!!st?.llm_configured} />
        {st?.llm_configured ? 'LLM подключён' : 'LLM офлайн'}
      </div>
    </div>
  )
}

export function Sidebar({ page, onNavigate }: { page: PageId; onNavigate: (p: PageId) => void }) {
  return (
    <aside className="hidden md:flex w-[220px] shrink-0 bg-panel border-r border-line flex flex-col">
      <div className="h-12 border-b border-line flex items-center px-4 gap-2">
        <span className="w-4 h-4 rounded-[4px] bg-forest flex items-center justify-center">
          <span className="w-1.5 h-1.5 rounded-full bg-ok" />
        </span>
        <span className="text-[13px] font-semibold tracking-tight">HerdPulse</span>
      </div>
      <nav className="p-2 flex flex-col gap-0.5">
        {NAV.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => onNavigate(id)}
            className={
              'h-8 px-2.5 rounded-md flex items-center gap-2 text-[13px] ' +
              (page === id
                ? 'bg-active text-ink font-medium'
                : 'text-sub hover:bg-surface hover:text-ink')
            }
          >
            <Icon size={15} strokeWidth={1.6} className="shrink-0" />
            {label}
          </button>
        ))}
      </nav>
      <div className="mt-auto">
        <PipelineFooter />
      </div>
    </aside>
  )
}

/** Мобильная навигация: горизонтальные чипы (только <md). */
export function MobileNav({ page, onNavigate }: { page: PageId; onNavigate: (p: PageId) => void }) {
  return (
    <div className="md:hidden shrink-0 border-b border-line bg-panel px-2 py-1.5 flex gap-1 overflow-x-auto">
      {NAV.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          onClick={() => onNavigate(id)}
          className={
            'h-8 px-2.5 rounded-md inline-flex items-center gap-1.5 text-[12.5px] whitespace-nowrap shrink-0 ' +
            (page === id ? 'bg-active text-ink font-medium' : 'text-sub hover:text-ink')
          }
        >
          <Icon size={14} strokeWidth={1.6} />
          {label}
        </button>
      ))}
    </div>
  )
}

/** Топбар раздела: h-12, border-b, заголовок 15px font-medium, actions справа. */
export function TopBar({ title, subtitle, children }: { title: string; subtitle?: string; children?: React.ReactNode }) {
  const { panelOpen, setPanelOpen } = useUi()
  return (
    <div className="h-12 shrink-0 border-b border-line flex items-center justify-between px-4 gap-3">
      <div className="flex items-baseline gap-3 min-w-0">
        <h1 className="text-[15px] font-medium shrink-0">{title}</h1>
        {subtitle && <span className="text-[12px] text-meta truncate">{subtitle}</span>}
      </div>
      <div className="flex items-center gap-2">
        {children}
        <button
          onClick={() => setPanelOpen(!panelOpen)}
          title={panelOpen ? 'Скрыть ИИ-Ветеринара' : 'Показать ИИ-Ветеринара'}
          className={'h-8 w-8 rounded-md border inline-flex items-center justify-center shrink-0 ' +
            (panelOpen ? 'border-forest text-forest bg-surface' : 'border-line text-sub hover:text-ink hover:bg-surface')}
        >
          <PanelRight size={15} strokeWidth={1.6} />
        </button>
      </div>
    </div>
  )
}

/** Кнопки 32px в едином инженерном стиле. */
export function BtnPrimary({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`h-8 px-3 text-[13px] font-medium rounded-md bg-forest text-white hover:opacity-90 disabled:opacity-40 ${props.className ?? ''}`}
    >
      {children}
    </button>
  )
}

export function BtnOutline({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`h-8 px-3 text-[13px] font-medium rounded-md border border-line text-ink hover:bg-surface disabled:opacity-40 ${props.className ?? ''}`}
    >
      {children}
    </button>
  )
}

/** Тег статуса (сдержанный, rounded 4px). */
export function SevTag({ severity }: { severity: string }) {
  const map: Record<string, string> = {
    critical: 'bg-[#FEF2F2] text-crit border-[#FECACA]',
    high: 'bg-[#FEF2F2] text-crit border-[#FECACA]',
    medium: 'bg-[#FFFBEB] text-warn border-[#FDE68A]',
    low: 'bg-surface text-sub border-line',
  }
  const label: Record<string, string> = { critical: 'Критично', high: 'Высокий', medium: 'Внимание', low: 'Низкий' }
  return (
    <span className={`text-[11px] font-medium px-1.5 py-[1px] rounded border ${map[severity] ?? map.low}`}>
      {label[severity] ?? severity}
    </span>
  )
}

/** Статусная точка 6px. */
export function StatusDot({ level }: { level: 'ok' | 'warn' | 'crit' }) {
  const color = level === 'crit' ? 'bg-crit' : level === 'warn' ? 'bg-warn' : 'bg-ok'
  return <span className={`inline-block w-1.5 h-1.5 rounded-full ${color} shrink-0`} />
}
