import { useCallback, useEffect, useState } from 'react'
import { FlaskConical, Shuffle, Link2 } from 'lucide-react'
import { api, type Device } from '../api'

type OpResult = { ok: boolean; text: string }

export function DevicesPage() {
  const [devices, setDevices] = useState<Device[]>([])
  const [cowTag, setCowTag] = useState('#1204')
  const [simResult, setSimResult] = useState<OpResult | null>(null)
  const [testResults, setTestResults] = useState<OpResult[]>([])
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
        text: `${deviceCode}: снят с ${r.unassigned_from?.tag_number ?? '—'}, назначен ${r.assigned_to.tag_number}. История прежней коровы сохранена.`,
      })
      load()
    } catch (e) {
      setSimResult({ ok: false, text: e instanceof Error ? e.message : 'Ошибка привязки' })
    } finally {
      setBusy(false)
    }
  }

  const onSimulate = async () => {
    setBusy(true)
    try {
      const r = await api.telemetrySimulate()
      setSimResult({ ok: true, text: `Сгенерировано показаний: ${r.created}` })
    } catch (e) {
      setSimResult({ ok: false, text: e instanceof Error ? e.message : 'Ошибка генерации' })
    } finally {
      setBusy(false)
    }
  }

  const onTestReading = async () => {
    setBusy(true)
    try {
      const r = await api.telemetryTest()
      setTestResults((prev) =>
        [
          r.status === 'accepted'
            ? { ok: true, text: 'Принято: новое тестовое показание записано (бейдж ТЕСТ в карточке коровы)' }
            : { ok: true, text: 'Дубль проигнорирован: показание с этим ключом уже записано — дублирования нет' },
          ...prev,
        ].slice(0, 5),
      )
    } catch (e) {
      setTestResults((prev) => [{ ok: false, text: e instanceof Error ? e.message : 'Ошибка' }, ...prev].slice(0, 5))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <h1 className="text-[28px] font-bold tracking-tight">Устройства</h1>

      <div className="grid grid-cols-1 xl:grid-cols-[1fr_360px] gap-4 mt-5 items-start">
        <div className="bg-white border border-line rounded-2xl overflow-hidden">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="text-left text-muted border-b border-line">
                <th className="font-medium px-4 py-3">Устройство</th>
                <th className="font-medium px-4 py-3">Модель</th>
                <th className="font-medium px-4 py-3">Статус</th>
                <th className="font-medium px-4 py-3">Куда привязан</th>
                <th className="font-medium px-4 py-3">Перепривязать</th>
              </tr>
            </thead>
            <tbody>
              {devices.map((d) => (
                <tr key={d.id} className="border-b border-line/60 last:border-0">
                  <td className="px-4 py-3 font-semibold">
                    {d.device_code}
                    {d.is_simulated && <span className="ml-2 text-[10.5px] text-muted border border-line rounded px-1.5 py-0.5">виртуальный</span>}
                  </td>
                  <td className="px-4 py-3 text-muted">{d.model_name}</td>
                  <td className="px-4 py-3">
                    <span className="inline-flex items-center gap-1.5">
                      <span className={'w-2 h-2 rounded-full ' + (d.status === 'online' ? 'bg-accent' : 'bg-red-400')} />
                      {d.status === 'online' ? 'онлайн' : 'связи нет'}
                    </span>
                  </td>
                  <td className="px-4 py-3">{d.current_cow ? <b>{d.current_cow.tag_number}</b> : <span className="text-muted">—</span>}</td>
                  <td className="px-4 py-3">
                    <button
                      onClick={() => onAssign(d.device_code)}
                      disabled={busy}
                      className="text-[12.5px] font-semibold bg-forest-btn text-white rounded-lg px-3 py-1.5 hover:bg-forest disabled:opacity-50"
                    >
                      На {cowTag}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="flex flex-col gap-4">
          <div className="bg-white border border-line rounded-2xl p-5">
            <h2 className="text-[16px] font-bold flex items-center gap-2">
              <Link2 size={16} /> Привязка датчика
            </h2>
            <label className="text-[12.5px] text-muted mt-3 block">Номер животного</label>
            <input
              value={cowTag}
              onChange={(e) => setCowTag(e.target.value)}
              className="w-full border border-line rounded-xl px-3 py-2.5 text-[14px] mt-1 outline-none focus:border-forest"
              placeholder="#1042"
            />
            {simResult && (
              <div className={'mt-3 text-[12.5px] rounded-xl px-3 py-2.5 ' + (simResult.ok ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-700')}>
                {simResult.text}
              </div>
            )}
          </div>

          <div className="bg-white border border-line rounded-2xl p-5 flex flex-col gap-2.5">
            <button
              onClick={onSimulate}
              disabled={busy}
              className="bg-white border border-line hover:border-forest text-forest font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center justify-center gap-2 disabled:opacity-50"
            >
              <Shuffle size={15} /> Сгенерировать фейковые показания
            </button>
            <button
              onClick={onTestReading}
              disabled={busy}
              className="bg-forest-btn hover:bg-forest text-white font-semibold px-4 py-2.5 rounded-xl text-[13px] flex items-center justify-center gap-2 disabled:opacity-50"
            >
              <FlaskConical size={15} /> Отправить тестовое показание (проверка дублей)
            </button>
            {testResults.length > 0 && (
              <div className="mt-1 flex flex-col gap-1.5">
                {testResults.map((r, i) => (
                  <div key={i} className={'text-[12.5px] rounded-xl px-3 py-2 ' + (r.ok ? 'bg-green-50 text-green-800' : 'bg-red-50 text-red-700')}>
                    {i === 0 && <b className="block mb-0.5">Последний результат:</b>}
                    {r.text}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
