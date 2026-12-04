import { LayoutDashboard, Video, Dog, Cctv, Cpu } from 'lucide-react'

export type PageId = 'overview' | 'video' | 'animals' | 'camera' | 'devices'

export const NAV: { id: PageId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: 'overview', label: 'Обзор', icon: LayoutDashboard },
  { id: 'video', label: 'Анализ видео', icon: Video },
  { id: 'animals', label: 'Животные', icon: Dog },
  { id: 'camera', label: 'Камера', icon: Cctv },
  { id: 'devices', label: 'Устройства', icon: Cpu },
]

export function Sidebar({ page, onNavigate }: { page: PageId; onNavigate: (p: PageId) => void }) {
  return (
    <aside className="w-56 shrink-0 bg-forest text-white rounded-3xl my-4 ml-4 py-6 px-4 flex flex-col gap-6 h-[calc(100vh-2rem)] sticky top-4">
      <div className="flex items-center gap-2.5 px-2">
        <span className="w-8 h-8 rounded-lg bg-accent flex items-center justify-center text-forest text-xl font-bold leading-none">
          +
        </span>
        <span className="text-[15px] font-semibold tracking-tight">СтартСтада</span>
      </div>
      <nav className="flex flex-col gap-1">
        {NAV.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => onNavigate(id)}
            className={
              'flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-[14px] text-left ' +
              (page === id
                ? 'bg-forest-btn font-semibold text-accent-soft'
                : 'text-white/75 hover:bg-white/5 hover:text-white')
            }
          >
            <Icon size={18} strokeWidth={2} />
            {label}
          </button>
        ))}
      </nav>
      <div className="mt-auto px-3 text-[12px] text-white/40">MVP · демо-стенд</div>
    </aside>
  )
}
