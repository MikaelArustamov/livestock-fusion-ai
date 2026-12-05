import { useEffect, useMemo, useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { groupsApi, type GroupShort } from '../api'
import { TopBar, StatusDot } from '../components/Shell'

const fmt = (n: number) => n.toLocaleString('ru-RU')

export function GroupsListPage({ onOpenGroup }: { onOpenGroup: (id: number) => void }) {
  const [groups, setGroups] = useState<GroupShort[]>([])
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    groupsApi.list().then(setGroups).catch(() => {}).finally(() => setLoaded(true))
  }, [])

  const totals = useMemo(() => {
    const heads = groups.reduce((s, g) => s + g.cow_count, 0)
    const plan = groups.reduce((s, g) => s + g.weekly_plan_liters, 0)
    const actual = groups.reduce((s, g) => s + g.weekly_actual_liters, 0)
    const deficient = groups.filter((g) => g.status !== 'normal').length
    return { heads, plan, actual, deficient }
  }, [groups])

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Группы и надои" subtitle="Атрибуция недобора молока по производственным группам за 7 дней" />

      {/* KPI-полоса */}
      <div className="h-16 shrink-0 border-b border-line grid grid-cols-2 md:grid-cols-4 divide-x divide-line">
        <div className="px-4 py-2.5">
          <div className="label">Всего групп</div>
          <div className="text-[20px] font-semibold tabular leading-6">
            {groups.length || '—'} <span className="text-[12px] font-normal text-meta">· {totals.heads} голов</span>
          </div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">План за неделю</div>
          <div className="text-[20px] font-semibold tabular leading-6">{totals.plan ? fmt(Math.round(totals.plan)) : '—'}<span className="text-[12px] font-normal text-meta ml-1">л</span></div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Факт за неделю</div>
          <div className="text-[20px] font-semibold tabular leading-6">{totals.actual ? fmt(Math.round(totals.actual)) : '—'}<span className="text-[12px] font-normal text-meta ml-1">л</span></div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Групп с недобором</div>
          <div className="text-[20px] font-semibold tabular leading-6 flex items-center gap-2">
            {totals.deficient > 0 && <StatusDot level={groups.some((g) => g.status === 'critical') ? 'crit' : 'warn'} />}
            {totals.deficient}
          </div>
        </div>
      </div>

      {/* Таблица */}
      <div className="flex-1 overflow-auto">
        <table className="w-full min-w-[640px]">
          <thead>
            <tr className="border-b border-line bg-surface">
              <th className="label text-left font-medium px-4 h-8 w-24">Статус</th>
              <th className="label text-left font-medium px-4 h-8">Группа</th>
              <th className="label text-right font-medium px-4 h-8 w-20">Голов</th>
              <th className="label text-right font-medium px-4 h-8 w-44">План / Факт (л)</th>
              <th className="label text-right font-medium px-4 h-8 w-40">Отклонение</th>
              <th className="label text-right font-medium px-4 h-8 w-36 hidden md:table-cell">Причины (CV + датчики)</th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => {
              const level = g.status === 'critical' ? 'crit' : g.status === 'warning' ? 'warn' : 'ok'
              const deficitColor = g.deficit_liters > 0
                ? (g.status === 'critical' ? 'text-crit' : 'text-warn')
                : 'text-sub'
              return (
                <tr
                  key={g.id}
                  onClick={() => onOpenGroup(g.id)}
                  className="h-11 border-b border-line hover:bg-surface cursor-pointer"
                >
                  <td className="px-4"><StatusDot level={level} /></td>
                  <td className="px-4 text-[13px] font-medium">{g.name}</td>
                  <td className="px-4 text-right mono text-[13px] tabular">{g.cow_count}</td>
                  <td className="px-4 text-right mono text-[13px] tabular text-sub">
                    {fmt(Math.round(g.weekly_plan_liters))} / {fmt(Math.round(g.weekly_actual_liters))}
                  </td>
                  <td className={`px-4 text-right mono text-[13px] tabular font-medium ${deficitColor}`}>
                    {g.deficit_liters > 0
                      ? `−${fmt(Math.round(g.deficit_liters))} л (${g.deficit_pct}%)`
                      : `+${fmt(Math.round(g.weekly_actual_liters - g.weekly_plan_liters))} л`}
                  </td>
                  <td className="px-4 text-right text-[13px] text-sub hidden md:table-cell">
                    {g.flagged_cows_count > 0 ? `${g.flagged_cows_count} коров` : '—'}
                    <ArrowRight size={13} strokeWidth={1.6} className="inline ml-2 text-meta" />
                  </td>
                </tr>
              )
            })}
            {!loaded && (
              <tr><td colSpan={6} className="px-4 py-6 text-[13px] text-meta">Загрузка…</td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="h-9 shrink-0 border-t border-line px-4 flex items-center">
        <span className="text-[12px] text-meta">
          Норма: факт 99–103% плана · предупреждение: −2…−5% · критично: ниже −5%
        </span>
      </div>
    </div>
  )
}
