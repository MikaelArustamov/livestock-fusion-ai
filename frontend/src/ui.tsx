import { createContext, useContext } from 'react'
import type { ReactNode } from 'react'
import type { PageId } from './components/Shell'

export interface AgentVideoContext {
  videoId: number
  title: string
  timeSec: number
  selectedTag: string | null
}

export interface UiContextValue {
  page: PageId
  cowId: number | null
  groupId: number | null
  panelOpen: boolean
  setPanelOpen: (v: boolean) => void
  /** Режим отображения: «Фермер» (без инженерного шума) или «Тех. CV». */
  viewMode: 'farmer' | 'tech'
  setViewMode: (m: 'farmer' | 'tech') => void
  openAgent: (message: string, mode: 'chat' | 'weekly_report') => void
  agentSeed: { nonce: number; message: string; mode: 'chat' | 'weekly_report' } | null
  contextLabel: string
  openCow: (id: number) => void
  openCowByTag: (tag: string) => void
  openGroup: (id: number) => void
  /** Контекст открытого видео для агента. */
  videoCtx: AgentVideoContext | null
  setVideoCtx: (v: AgentVideoContext | null) => void
  /** Перемотка видео из внешних элементов (таймкоды агента, таймлайн). */
  seekReq: { sec: number; nonce: number } | null
  requestSeek: (sec: number) => void
  /** Выбранная на видео корова (клик по Canvas HUD). */
  focusedCowTag: string | null
  setFocusedCowTag: (tag: string | null) => void
}

export const UiContext = createContext<UiContextValue>({
  page: 'overview',
  cowId: null,
  groupId: null,
  panelOpen: false,
  setPanelOpen: () => {},
  viewMode: 'farmer',
  setViewMode: () => {},
  openAgent: () => {},
  agentSeed: null,
  contextLabel: 'Всё стадо (252 головы)',
  openCow: () => {},
  openCowByTag: () => {},
  openGroup: () => {},
  videoCtx: null,
  setVideoCtx: () => {},
  seekReq: null,
  requestSeek: () => {},
  focusedCowTag: null,
  setFocusedCowTag: () => {},
})

export const useUi = () => useContext(UiContext)

export function uiContextLabel(page: string, cowId: number | null, groupId: number | null,
                               cowTag: string | null, groupName: string | null): string {
  if (cowId || cowTag) return `Корова ${cowTag ?? '#' + cowId}`
  if (groupId || groupName) return groupName ?? `Группа №${groupId}`
  if (page === 'groups') return 'Группы и надои'
  if (page === 'video') return 'Видеоаналитика'
  if (page === 'devices') return 'Датчики'
  return 'Всё стадо (252 головы)'
}

export function UiBridge({ value, children }: { value: UiContextValue; children: ReactNode }) {
  return <UiContext.Provider value={value}>{children}</UiContext.Provider>
}
