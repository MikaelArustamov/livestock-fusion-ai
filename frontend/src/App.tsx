import { useEffect, useState } from 'react'
import { MobileNav, Sidebar, TopBar, type PageId } from './components/Shell'
import { OverviewPage } from './pages/Overview'
import { VideoAnalysisPage } from './pages/VideoAnalytics'
import { HerdPage } from './pages/Herd'
import { CowDetailPage } from './pages/CowDetail'
import { GroupsListPage } from './pages/Groups'
import { GroupDetailPage } from './pages/GroupsDetail'
import { DevicesPage } from './pages/Devices'
import { GlobalAgentPanel } from './components/GlobalAgentPanel'
import { MlProvider } from './mlProvider'
import { api } from './api'
import type { AgentVideoContext } from './ui'
import { uiContextLabel } from './ui'
import { UiBridge, type UiContextValue } from './ui'

export default function App() {
  const [page, setPage] = useState<PageId | 'cow' | 'group'>(() => {
    const h = location.hash.slice(1)
    return (h || 'overview') as PageId | 'cow' | 'group'
  })
  const [focusCowId, setFocusCowId] = useState<number | null>(null)
  const [focusCowTag, setFocusCowTag] = useState<string | null>(null)
  const [focusGroupId, setFocusGroupId] = useState<number | null>(null)
  const [focusGroupName, setFocusGroupName] = useState<string | null>(null)
  const [panelOpen, setPanelOpen] = useState(true)
  const [viewMode, setViewMode] = useState<'farmer' | 'tech'>('farmer')
  const [cowTagResolved, setCowTagResolved] = useState<string | null>(null)
  const [agentSeed, setAgentSeed] = useState<{ nonce: number; message: string; mode: 'chat' | 'weekly_report' } | null>(null)

  useEffect(() => {
    location.hash = page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page
  }, [page])

  const openCow = (cowId: number) => {
    setFocusCowId(cowId)
    api.cows(String(cowId)).then((cows) => {
      const c = cows.find((x) => x.id === cowId)
      setFocusCowTag(c ? c.tag_number : null)
      setCowTagResolved(c ? c.tag_number : null)
    }).catch(() => setFocusCowTag(null))
    setPage('cow')
  }

  const openCowByTag = (tag: string) => {
    api.cows(tag).then((cows) => {
      const c = cows.find((x) => x.tag_number === tag)
      if (c) {
        setFocusCowId(c.id)
        setFocusCowTag(c.tag_number)
        setPage('cow')
      }
    }).catch(() => {})
  }

  const openGroup = (groupId: number) => {
    setFocusGroupId(groupId)
    import('./api').then(({ groupsApi }) => {
      groupsApi.detail(groupId).then((g) => setFocusGroupName(g.name)).catch(() => {})
    })
    setPage('group')
  }

  const contextLabel = uiContextLabel(
    page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page,
    page === 'cow' ? focusCowId : null,
    page === 'group' ? focusGroupId : null,
    cowTagResolved,
    focusGroupName,
  )

  const navigate = (p: PageId) => {
    setFocusCowId(null)
    setFocusGroupId(null)
    setPage(p)
  }

  const openAgent = (message: string, mode: 'chat' | 'weekly_report') => {
    setPanelOpen(true)
    setAgentSeed({ nonce: Date.now(), message, mode })
  }

  const [videoCtxState, setVideoCtxState] = useState<AgentVideoContext | null>(null)
  const [seekReqState, setSeekReqState] = useState<{ sec: number; nonce: number } | null>(null)
  const [focusedCowTag, setFocusedCowTag] = useState<string | null>(null)

  const ui: UiContextValue = {
    page: page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page,
    cowId: page === 'cow' ? focusCowId : null,
    groupId: page === 'group' ? focusGroupId : null,
    panelOpen,
    setPanelOpen,
    viewMode,
    setViewMode,
    openAgent,
    agentSeed,
    contextLabel,
    openCow,
    openCowByTag,
    openGroup,
    videoCtx: videoCtxState,
    setVideoCtx: setVideoCtxState,
    seekReq: seekReqState,
    requestSeek: (sec) => setSeekReqState({ sec, nonce: Date.now() }),
    focusedCowTag,
    setFocusedCowTag,
  }

  return (
    <UiBridge value={ui}>
      <MlProvider>
        <div className="flex flex-col h-screen overflow-hidden bg-white md:flex-row">
          <Sidebar page={ui.page} onNavigate={navigate} />
          <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
            <MobileNav page={ui.page} onNavigate={navigate} />
            <main className="flex-1 min-h-0 flex flex-col overflow-hidden bg-workspace">
              {page === 'overview' && <OverviewPage onNavigate={navigate} onOpenCow={openCow} />}
              {page === 'animals' && <HerdPage onOpenCow={openCow} />}
              {page === 'cow' && focusCowId != null && (
                <CowDetailPage key={focusCowId} cowId={focusCowId} onBack={() => navigate('animals')} />
              )}
              {page === 'groups' && <GroupsListPage onOpenGroup={openGroup} />}
              {page === 'group' && focusGroupId != null && (
                <GroupDetailPage key={focusGroupId} groupId={focusGroupId} onBack={() => navigate('groups')} onOpenCow={openCow} />
              )}
              {page === 'video' && <VideoAnalysisPage />}
              {page === 'devices' && <DevicesPage />}
            </main>
          </div>
          {panelOpen && (
            <GlobalAgentPanel
              onClose={() => setPanelOpen(false)}
              onOpenCow={openCow}
              onOpenCowByTag={openCowByTag}
              onOpenGroup={openGroup}
            />
          )}
        </div>
      </MlProvider>
    </UiBridge>
  )
}
