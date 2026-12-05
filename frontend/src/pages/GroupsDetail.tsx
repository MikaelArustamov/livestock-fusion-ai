import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, ChevronLeft } from 'lucide-react'
import { groupsApi, type GroupDetail } from '../api'
import { stripMd } from '../utils'
import { BtnOutline, SevTag, TopBar, StatusDot } from '../components/Shell'

const fmt = (n: number) => n.toLocaleString('ru-RU')

export function GroupDetailPage({ groupId, onBack, onOpenCow }: {
  groupId: number
  onBack: () => void
  onOpenCow: (id: number) => void
}) {
  const [g, setG] = useState<GroupDetail | null>(null)
  const [yieldInput, setYieldInput] = useState<string>('')
  const [saving, setSaving] = useState(false)
  const [checked, setChecked] = useState<Set<number>>(new Set())

  const load = useMemo(() => async () => {
    const d = await groupsApi.detail(groupId).catch(() => null)
    if (d) {
      setG(d)
      setYieldInput(String(Math.round(d.weekly_actual_liters)))
    }
  }, [groupId])

  useEffect(() => {
    load()
  }, [load])

  const saveYield = async () => {
    const v = Number(yieldInput)
    if (!v || saving) return
    setSaving(true)
    try {
      setG(await groupsApi.updateYield(groupId, v))
    } finally {
      setSaving(false)
    }
  }

  const toggle = (i: number) => {
    setChecked((prev) => {
      const next = new Set(prev)
      if (next.has(i)) next.delete(i)
      else next.add(i)
      return next
    })
  }

  if (!g) return <div className="p-4 text-[13px] text-meta">Загрузка…</div>

  const level = g.status === 'critical' ? 'crit' : g.status === 'warning' ? 'warn' : 'ok'
  const maxLoss = Math.max(...g.culprits.map((c) => c.estimated_loss_liters), 1)
  const deficitColor = g.deficit_liters > 0
    ? (g.status === 'critical' ? 'text-crit' : 'text-warn')
    : 'text-sub'

  return (
    <div className="flex flex-col h-full">
      <TopBar title="">
        <div className="flex items-center gap-2.5 flex-1 min-w-0">
          <button onClick={onBack} className="h-8 px-2 rounded-md hover:bg-surface inline-flex items-center gap-1 text-[13px] text-sub hover:text-ink">
            <ArrowLeft size={14} strokeWidth={1.6} /> Группы и надои
          </button>
          <ChevronLeft size={13} strokeWidth={1.6} className="text-meta -ml-1 rotate-180" />
          <span className="text-[14px] font-medium truncate">{g.name}</span>
          <SevTag severity={g.status === 'critical' ? 'critical' : g.status === 'warning' ? 'medium' : 'low'} />
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="label hidden sm:block">Ввести факт надоя</span>
          <input
            value={yieldInput}
            onChange={(e) => setYieldInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && saveYield()}
            inputMode="decimal"
            className="h-8 w-24 px-2 rounded-md bg-surface border border-line mono text-[13px] tabular outline-none focus:border-meta"
          />
          <BtnOutline onClick={saveYield} disabled={saving}>Обновить</BtnOutline>
        </div>
      </TopBar>

      {/* Полоса сводки */}
      <div className="h-16 shrink-0 border-b border-line grid grid-cols-2 md:grid-cols-4 divide-x divide-line">
        <div className="px-4 py-2.5">
          <div className="label">План за неделю</div>
          <div className="text-[20px] font-semibold tabular leading-6">{fmt(Math.round(g.weekly_plan_liters))} <span className="text-[12px] font-normal text-meta">л</span></div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Факт за неделю</div>
          <div className="text-[20px] font-semibold tabular leading-6">{fmt(Math.round(g.weekly_actual_liters))} <span className="text-[12px] font-normal text-meta">л</span></div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Недобор</div>
          <div className={`text-[20px] font-semibold tabular leading-6 ${deficitColor}`}>
            {g.deficit_liters > 0 ? `−${fmt(Math.round(g.deficit_liters))} л` : '—'}
            {g.deficit_pct !== 0 && <span className="text-[12px] font-normal text-meta ml-1">({g.deficit_pct}%)</span>}
          </div>
        </div>
        <div className="px-4 py-2.5">
          <div className="label">Выявлено аномалий</div>
          <div className="text-[20px] font-semibold tabular leading-6 flex items-center gap-2">
            {g.culprits.length > 0 && <StatusDot level={level} />}
            {g.culprits.length} <span className="text-[12px] font-normal text-meta">из {g.cow_count}</span>
          </div>
        </div>
      </div>

      <div className="flex-1 min-h-0 flex flex-col md:flex-row">
        {/* Левая часть: вероятные причины */}
        <div className="flex-1 min-w-0 flex flex-col overflow-y-auto">
          <div className="h-8 shrink-0 bg-surface border-b border-line flex items-center px-4">
            <span className="label">Вероятные причины недобора за 7 дней</span>
          </div>

          {g.culprits.map((c, idx) => (
            <div key={c.cow_id} className="px-4 py-3 border-b border-line">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="mono text-[13px] font-medium">{c.tag_number}</span>
                <span className="text-[13px] text-sub">{c.suspected_cause}</span>
                <span className="ml-auto mono text-[13px] tabular font-medium">
                  ~{fmt(Math.round(c.estimated_loss_liters))} л
                  <span className="text-meta font-normal"> ({c.contribution_pct}%)</span>
                </span>
              </div>

              <div className="mt-1.5 h-1 rounded-full bg-line-soft overflow-hidden">
                <div
                  className={c.contribution_pct >= 40 ? 'h-full bg-crit' : c.contribution_pct >= 20 ? 'h-full bg-warn' : 'h-full bg-ok'}
                  style={{ width: `${Math.max(3, Math.round((c.estimated_loss_liters / maxLoss) * 100))}%` }}
                />
              </div>

              <div className="mt-2 flex items-center gap-x-3 gap-y-1 flex-wrap text-[12px]">
                {c.cv_findings.length > 0 && (
                  <span className="label">CV:</span>
                )}
                {c.cv_findings.map((f, i) => (
                  <span key={`cv${i}`} className="text-sub border border-line rounded px-1.5 py-[1px]">{f}</span>
                ))}
                {c.biometric_findings.length > 0 && (
                  <span className="label ml-1">Датчик:</span>
                )}
                {c.biometric_findings.map((f, i) => (
                  <span key={`b${i}`} className="text-sub border border-line rounded px-1.5 py-[1px]">{f}</span>
                ))}
                <button
                  onClick={() => onOpenCow(c.cow_id)}
                  className="ml-auto h-8 px-2.5 text-[12px] font-medium rounded-md border border-line hover:bg-surface inline-flex items-center gap-1"
                >
                  Карточка →
                </button>
              </div>
              {idx === g.culprits.length - 1 && g.healthy_count > 0 && (
                <div className="mt-3 text-[12.5px] text-meta border-t border-line pt-2.5">
                  Остальные {g.healthy_count} коров в норме — отклонений CV и биометрии не выявлено
                </div>
              )}
            </div>
          ))}

          {g.culprits.length === 0 && (
            <div className="px-4 py-6 text-[13px] text-meta">
              Аномалий не выявлено — недобор не связан со здоровьем животных (проверьте кормление и условия содержания).
            </div>
          )}
        </div>

        {/* Правая панель: ИИ-ветеринар */}
        <div className="w-full md:w-[380px] shrink-0 border-t md:border-t-0 md:border-l border-line flex flex-col">
          <div className="h-12 shrink-0 border-b border-line flex items-center justify-between px-4">
            <span className="label">ИИ-Ветеринар · Анализ группы</span>
            {g.ai_summary.llm_mode && (
              <span className="text-[11px] font-medium px-1.5 py-[1px] rounded border border-line mono">
                {g.ai_summary.llm_mode === 'groq_rag' ? 'Groq RAG' : 'Qdrant Offline'}
              </span>
            )}
          </div>

          <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 flex flex-col gap-3">
            <p className="text-[13px] leading-5">{stripMd(g.ai_summary.summary)}</p>

            <div>
              <div className="label mb-1.5">Чеклист осмотра</div>
              <ul className="flex flex-col gap-1.5">
                {g.ai_summary.priority_actions.map((act, i) => (
                  <li key={i}>
                    <button onClick={() => toggle(i)} className="flex items-start gap-2 text-left w-full group">
                      <span
                        className={
                          'mt-[2px] w-3.5 h-3.5 rounded-[3px] border shrink-0 flex items-center justify-center text-[9px] ' +
                          (checked.has(i) ? 'bg-forest border-forest text-white' : 'border-line group-hover:border-meta')
                        }
                      >
                        {checked.has(i) ? '✓' : ''}
                      </span>
                      <span className={'text-[13px] leading-5 ' + (checked.has(i) ? 'text-meta line-through' : 'text-ink')}>
                        {stripMd(act)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>

            <div className="mono text-[11px] text-meta bg-surface border border-line rounded-md px-2 py-1 self-start">
              {g.ai_summary.source_doc}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
