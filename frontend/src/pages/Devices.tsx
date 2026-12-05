import { useCallback, useEffect, useState } from 'react'
import { api, type Device } from '../api'
import { deviceLabel } from '../utils'
import { BtnOutline, StatusDot, TopBar } from '../components/Shell'
import { mlApi } from '../mlApi'

const SCENARIOS: { id: 'tachycardia' | 'hyperthermia' | 'fusion'; label: string }[] = [
  { id: 'tachycardia', label: 'Симулировать тахикардию (122 bpm)' },
  { id: 'hyperthermia', label: 'Симулировать гипертермию (40.1°C)' },
  { id: 'fusion', label: 'Симулировать Sensor Fusion' },
]

type OpResult = { ok: boolean; text: string }

export function DevicesPage() {
  const [devices, setDevices] = useState<Device[]>([])
  const [cowTag, setCowTag] = useState('#1204')
  const [simResult, setSimResult] = useState<OpResult | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => api.devices().then(setDevices).catch(() => {}), [])
  useEffect(() => {
    load()
  }, [load])

  const onAssign = async (deviceCode: string) => {
    setBusy(true)
    setSimResult(null)
    try {
      const r = await api.assign(deviceCode, cowTag)
      setSimResult({
        ok: true,
        text: `${deviceLabel(deviceCode)}: привязан к ${r.assigned_to.tag_number}. История прежней коровы сохранена.`,
      })
      load()
    } catch (e) {
      setSimResult({ ok: false, text: e instanceof Error ? e.message : 'Ошибка привязки' })
    } finally {
      setBusy(false)
    }
  }

  const runScenario = async (id: (typeof SCENARIOS)[number]['id'], label: string) => {
    setBusy(true)
    try {
      await mlApi.simulate(id)
      setSimResult({ ok: true, text: `${label}: серия показаний отправлена. Алерт поступит по SSE в течение 3–8 с.` })
    } catch (e) {
      setSimResult({ ok: false, text: e instanceof Error ? e.message : 'Ошибка запуска сценария' })
    } finally {
      setBusy(false)
    }
  }

  const onTestReading = async () => {
    setBusy(true)
    try {
      const r = await api.telemetryTest()
      setSimResult({
        ok: true,
        text:
          r.status === 'accepted'
            ? 'Тестовое показание принято и записано (помечено ТЕСТ).'
            : 'Дубль проигнорирован: показание с этим ключом уже записано.',
      })
    } catch (e) {
      setSimResult({ ok: false, text: e instanceof Error ? e.message : 'Ошибка' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex flex-col h-full">
      <TopBar title="Датчики" subtitle="Привязка датчиков к животным и тестовый генератор показаний — отсюда вносятся измерения">
        <span className="mono text-[12px] text-meta tabular">{devices.length} устройств</span>
      </TopBar>

      <div className="flex-1 overflow-y-auto">
        {/* Таблица устройств */}
        <table className="w-full">
          <thead>
            <tr className="border-b border-line bg-surface">
              <th className="label text-left font-medium px-4 h-8">Код устройства</th>
              <th className="label text-left font-medium px-4 h-8">Тип</th>
              <th className="label text-left font-medium px-4 h-8">Привязка к корове</th>
              <th className="label text-left font-medium px-4 h-8">Канал</th>
              <th className="label text-left font-medium px-4 h-8">Статус</th>
              <th className="label text-right font-medium px-4 h-8">Перепривязать</th>
            </tr>
          </thead>
          <tbody>
            {devices.map((d) => (
              <tr key={d.id} className="h-11 border-b border-line hover:bg-surface">
                <td className="px-4 mono text-[13px] font-medium">{deviceLabel(d.device_code)}</td>
                <td className="px-4 text-[13px] text-sub">
                  {d.device_code.startsWith('COOSPO') ? 'Носимый BLE-датчик' : 'Мультисенсор (локальный шлюз)'}
                </td>
                <td className="px-4 mono text-[13px]">{d.current_cow ? d.current_cow.tag_number : '—'}</td>
                <td className="px-4 text-[12.5px] text-sub">{d.device_code.startsWith('COOSPO') ? 'BLE → локальный шлюз' : 'Локальный шлюз'}</td>
                <td className="px-4">
                  <span className="inline-flex items-center gap-1.5 text-[13px]">
                    <StatusDot level={d.status === 'online' ? 'ok' : 'crit'} />
                    {d.status === 'online' ? 'Онлайн' : 'Нет связи'}
                  </span>
                </td>
                <td className="px-4 text-right">
                  <button
                    onClick={() => onAssign(d.device_code)}
                    disabled={busy}
                    className="h-7 px-2 text-[12px] font-medium rounded-md border border-line hover:bg-surface disabled:opacity-40"
                  >
                    На {cowTag}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>

        {/* Тестирование ML-пайплайна */}
        <div className="border-t border-line">
          <div className="h-8 bg-surface border-b border-line flex items-center px-4">
            <span className="label">Тестирование ML-пайплайна</span>
          </div>
          <div className="px-4 py-3 flex items-center gap-2 flex-wrap">
            <p className="w-full text-[12px] text-meta -mt-1">
              Показания синтетические — генератор имитирует поток носимого BLE-датчика для проверки цепочки
              (генератор → шина → ML → Qdrant RAG → SSE-алерт). Реальные измерения — через BLE-мост.
            </p>
            {SCENARIOS.map((s) => (
              <BtnOutline key={s.id} disabled={busy} onClick={() => runScenario(s.id, s.label)}>
                {s.label}
              </BtnOutline>
            ))}
            <BtnOutline disabled={busy} onClick={onTestReading}>
              Тестовое показание (идемпотентность)
            </BtnOutline>
          </div>
          <div className="px-4 pb-4">
            <div className="flex items-center gap-2 mb-2">
              <span className="label">Привязка датчика к животному</span>
              <input
                value={cowTag}
                onChange={(e) => setCowTag(e.target.value)}
                className="h-7 w-28 px-2 rounded-md bg-surface border border-line mono text-[12px] outline-none focus:border-meta"
              />
            </div>
            {simResult && (
              <div className={'text-[12.5px] rounded-md border px-2.5 py-1.5 ' + (simResult.ok ? 'bg-[#F0FDF4] border-line text-ink' : 'bg-[#FEF2F2] border-[#FECACA] text-crit')}>
                {simResult.text}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
