import { useEffect, useState } from 'react'
import { Activity, Dog, Video, Cpu, BarChart3, PanelRight } from 'lucide-react'
import { mlApi, type PipelineStatus } from '../mlApi'
import { useUi } from '../ui'
import { LogoMark, LogoWordmark } from './Logo'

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

/** Живой статус ML-пайплайна — только в режиме «Тех. CV». */
function PipelineFooter() {
  const [st, setSt] = useState<PipelineStatus | null>(null)
  useEffect(() => {
    const load = () => mlApi.pipelineStatus().then(setSt).catch(() => {})
    load()
    const t = setInterval(load, 10000)
    return () => clearInterval(t)
  }, [])
  return (
    <div className="px-4 py-4 border-t border-line flex flex-col gap-2">
      <div className="mono text-[12px] leading-4 text-sub flex items-center gap-2">
        <Dot ok={st?.event_bus_mode === 'redis'} />
        {st?.event_bus_mode === 'redis' ? 'Redis Streams' : 'SQLite очередь'}
      </div>
      <div className="mono text-[12px] leading-4 text-sub flex items-center gap-2">
        <Dot ok={(st?.qdrant_docs_count ?? 0) > 0} />
        Qdrant · {st?.qdrant_docs_count ?? 0} чанков
      </div>
      <div className="mono text-[12px] leading-4 text-sub flex items-center gap-2">
        <Dot ok={!!st?.llm_configured} />
        {st?.llm_configured ? 'LLM подключён' : 'LLM офлайн'}
      </div>
    </div>
  )
}

export function Sidebar({ page, onNavigate }: { page: PageId; onNavigate: (p: PageId) => void }) {
  const { viewMode } = useUi()
  return (
    <aside className="hidden md:flex w-[240px] shrink-0 bg-panel border-r border-line flex-col">
      <div className="h-[88px] flex items-center px-5 gap-3 border-b border-line">
        <LogoMark size={44} />
        <div className="flex flex-col">
          <LogoWordmark />
          <span className="text-[11.5px] text-meta leading-4">умный мониторинг стада</span>
        </div>
      </div>
      <nav className="flex-1 min-h-0 px-3 py-3 flex flex-col gap-2">
        {NAV.map(({ id, label }) => (
          <button
            key={id}
            onClick={() => onNavigate(id)}
            className={
              'flex-1 min-h-[52px] px-4 rounded-full flex items-center gap-3 text-[15px] text-left ' +
              (page === id
                ? 'bg-brand text-white font-medium'
                : 'text-ink hover:bg-surface')
            }
          >
            <span className={'w-2 h-2 rounded-full shrink-0 ' + (page === id ? 'bg-white' : 'bg-[#C9CDC8]')} />
            {label}
          </button>
        ))}
      </nav>
      <div className="shrink-0">
        {viewMode === 'tech' && <PipelineFooter />}
        <div className="px-5 py-4 border-t border-line text-[12px] text-meta flex items-center gap-2">
          <span className="w-1.5 h-1.5 rounded-full bg-brand" />
          Демо-стенд · MVP
        </div>
      </div>
    </aside>
  )
}

/** Мобильная навигация: горизонтальные чипы (только <md). */
export function MobileNav({ page, onNavigate }: { page: PageId; onNavigate: (p: PageId) => void }) {
  return (
    <div className="md:hidden shrink-0 border-b border-line bg-panel px-3 py-2 flex gap-1.5 overflow-x-auto">
      {NAV.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          onClick={() => onNavigate(id)}
          className={
            'h-9 px-3.5 rounded-full inline-flex items-center gap-1.5 text-[13px] whitespace-nowrap shrink-0 ' +
            (page === id ? 'bg-brand text-white font-medium' : 'text-ink hover:bg-surface')
          }
        >
          <Icon size={14} strokeWidth={1.8} />
          {label}
        </button>
      ))}
    </div>
  )
}

/** Переключатель «Фермер | Тех. CV». */
export function ViewModeToggle() {
  const { viewMode, setViewMode } = useUi()
  return (
    <div className="flex items-center rounded-full border border-line bg-surface p-1 gap-0.5 shrink-0">
      {([['farmer', 'Фермер'], ['tech', 'Тех. CV']] as const).map(([id, label]) => (
        <button
          key={id}
          onClick={() => setViewMode(id)}
          className={
            'h-8 px-4 rounded-full text-[13px] font-medium ' +
            (viewMode === id ? 'bg-white text-ink shadow-[0_1px_4px_rgba(20,23,21,0.08)]' : 'text-sub hover:text-ink')
          }
        >
          {label}
        </button>
      ))}
    </div>
  )
}

/** Топбар раздела: заголовок 24px semibold, actions справа (переносятся на узких экранах). */
export function TopBar({ title, subtitle, children }: { title: string; subtitle?: string; children?: React.ReactNode }) {
  const { panelOpen, setPanelOpen } = useUi()
  return (
    <div className="min-h-16 shrink-0 border-b border-line bg-white flex items-center justify-between px-6 py-2 gap-4 flex-wrap">
      <div className="flex items-baseline gap-3 min-w-0">
        <h1 className="text-[20px] font-semibold tracking-tight shrink-0">{title}</h1>
        {subtitle && <span className="text-[13px] text-sub truncate">{subtitle}</span>}
      </div>
      <div className="flex items-center gap-2.5 flex-wrap">
        {children}
        <ViewModeToggle />
        <button
          onClick={() => setPanelOpen(!panelOpen)}
          title={panelOpen ? 'Скрыть ИИ-Ветеринара' : 'Показать ИИ-Ветеринара'}
          className={'h-10 w-10 rounded-full border inline-flex items-center justify-center shrink-0 ' +
            (panelOpen ? 'border-brand text-brand bg-active' : 'border-line text-sub hover:text-ink hover:bg-surface')}
        >
          <PanelRight size={16} strokeWidth={1.8} />
        </button>
      </div>
    </div>
  )
}

/** Главное действие: зелёная пилюля. */
export function BtnPrimary({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`h-10 px-5 text-[14px] font-medium rounded-full bg-brand text-white hover:bg-brand-hover disabled:opacity-40 ${props.className ?? ''}`}
    >
      {children}
    </button>
  )
}

export function BtnOutline({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      {...props}
      className={`h-10 px-5 text-[14px] font-medium rounded-full border border-line bg-white text-ink hover:bg-surface disabled:opacity-40 ${props.className ?? ''}`}
    >
      {children}
    </button>
  )
}

/** Тег статуса. */
export function SevTag({ severity }: { severity: string }) {
  const map: Record<string, string> = {
    critical: 'bg-[#FFF1F3] text-crit border-[#FBD5DC]',
    high: 'bg-[#FFF1F3] text-crit border-[#FBD5DC]',
    medium: 'bg-[#FFFBEB] text-warn border-[#FDE68A]',
    low: 'bg-surface text-sub border-line',
  }
  const label: Record<string, string> = { critical: 'Критично', high: 'Высокий', medium: 'Внимание', low: 'Низкий' }
  return (
    <span className={`text-[12px] font-medium px-2.5 py-[3px] rounded-full border ${map[severity] ?? map.low}`}>
      {label[severity] ?? severity}
    </span>
  )
}

/** Статусная точка 6px. */
export function StatusDot({ level }: { level: 'ok' | 'warn' | 'crit' }) {
  const color = level === 'crit' ? 'bg-crit' : level === 'warn' ? 'bg-warn' : 'bg-ok'
  return <span className={`inline-block w-1.5 h-1.5 rounded-full ${color} shrink-0`} />
}
