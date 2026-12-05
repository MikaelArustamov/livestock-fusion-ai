import { useCallback, useEffect, useState } from 'react'
import { api, type Cow } from '../api'
import { mlApi, type Alert } from '../mlApi'
import { TopBar, StatusDot, BtnOutline } from '../components/Shell'

type HerdRow = Cow & { attention: 'crit' | 'warn' | 'ok'; alertCount: number }

export function HerdPage({ onOpenCow }: { onOpenCow: (id: number) => void }) {
  const [rows, setRows] = useState<HerdRow[]>([])
  const [search, setSearch] = useState('')

  const load = useCallback(async () => {
    const cows = await api.cows(search).catch(() => [])
    const alerts = await mlApi.alerts().catch(() => [] as Alert[])
    const byCow = new Map<number, Alert[]>()
    for (const a of alerts) {
      if (a.cow_id == null || a.is_acknowledged) continue
      if (!byCow.has(a.cow_id)) byCow.set(a.cow_id, [])
      byCow.get(a.cow_id)!.push(a)
    }
    setRows(
      cows.map((c) => {
        const list = byCow.get(c.id) ?? []
        const crit = list.some((a) => a.severity === 'critical' || a.severity === 'high')
        const warn = list.some((a) => a.severity === 'medium')
        return { ...c, attention: crit ? 'crit' : warn ? 'warn' : 'ok', alertCount: list.length }
      }),
    )
  }, [search])

  useEffect(() => {
    const t = setTimeout(load, 250)
    return () => clearTimeout(t)
  }, [load])

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Стадо" subtitle="Выберите животное — откроется карточка с биометрией и историей проходов">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Поиск по номеру…"
          className="h-8 w-56 px-2.5 rounded-md bg-surface border border-line text-[13px] outline-none focus:border-meta placeholder:text-meta"
        />
        <BtnOutline onClick={load}>Обновить</BtnOutline>
      </TopBar>

      <div className="flex-1 overflow-y-auto">
        <table className="w-full">
          <thead>
            <tr className="border-b border-line bg-surface">
              <th className="label text-left font-medium px-4 h-8 w-20">Статус</th>
              <th className="label text-left font-medium px-4 h-8 w-24">Номер</th>
              <th className="label text-left font-medium px-4 h-8">Кличка</th>
              <th className="label text-left font-medium px-4 h-8 w-44">Группа</th>
              <th className="label text-right font-medium px-4 h-8 w-40">Активные аномалии</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr
                key={c.id}
                onClick={() => onOpenCow(c.id)}
                className="h-11 border-b border-line hover:bg-surface cursor-pointer"
              >
                <td className="px-4">
                  <StatusDot level={c.attention} />
                </td>
                <td className="px-4 mono text-[13px] font-medium">{c.tag_number}</td>
                <td className="px-4 text-[13px]">{c.name}</td>
                <td className="px-4 text-[13px] text-sub">{c.group_name}</td>
                <td className="px-4 text-right mono text-[12.5px] text-sub tabular">
                  {c.alertCount > 0 ? c.alertCount : '—'}
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-[13px] text-meta">
                  Животные не найдены
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
