import { createContext, useContext } from 'react'
import type { PageId } from './components/Shell'
import type { ReactNode } from 'react'

export interface UiContextValue {
  page: PageId
  cowId: number | null
  groupId: number | null
  panelOpen: boolean
  setPanelOpen: (v: boolean) => void
  /** Открыть глобальную панель на вкладке агента и сразу отправить запрос. */
  openAgent: (message: string, mode: 'chat' | 'weekly_report') => void
  /** Внешний триггер запроса (nonce + текст + режим). */
  agentSeed: { nonce: number; message: string; mode: 'chat' | 'weekly_report' } | null
  /** Человекочитаемая строка текущего контекста. */
  contextLabel: string
  /** Открыть карточку коровы по внутреннему ID. */
  openCow: (id: number) => void
  /** Открыть карточку коровы по номеру тега (#1042). */
  openCowByTag: (tag: string) => void
  /** Открыть карточку группы. */
  openGroup: (id: number) => void
}

export const UiContext = createContext<UiContextValue>({
  page: 'overview',
  cowId: null,
  groupId: null,
  panelOpen: false,
  setPanelOpen: () => {},
  openAgent: () => {},
  agentSeed: null,
  contextLabel: 'Всё стадо',
  openCow: () => {},
  openCowByTag: () => {},
  openGroup: () => {},
})

export const useUi = () => useContext(UiContext)

export function UiBridge({ value, children }: { value: UiContextValue; children: ReactNode }) {
  return <UiContext.Provider value={value}>{children}</UiContext.Provider>
}

export function uiContextLabel(page: string, cowId: number | null, groupId: number | null,
                               cowTag: string | null, groupName: string | null): string {
  if (cowId || cowTag) return `Корова ${cowTag ?? '#' + cowId}`
  if (groupId || groupName) return groupName ?? `Группа №${groupId}`
  if (page === 'groups') return 'Группы и надои'
  if (page === 'video') return 'Видеоаналитика'
  if (page === 'devices') return 'Датчики'
  return 'Всё стадо'
}
