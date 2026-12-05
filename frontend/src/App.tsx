import { useEffect, useState } from 'react'
import { MobileNav, Sidebar, type PageId } from './components/Shell'
import { OverviewPage } from './pages/Overview'
import { VideoAnalysisPage } from './pages/VideoAnalysis'
import { HerdPage } from './pages/Herd'
import { CowDetailPage } from './pages/CowDetail'
import { GroupsListPage } from './pages/Groups'
import { GroupDetailPage } from './pages/GroupsDetail'
import { DevicesPage } from './pages/Devices'
import { MlProvider } from './mlProvider'

export default function App() {
  const [page, setPage] = useState<PageId | 'cow' | 'group'>(() => {
    const h = location.hash.slice(1)
    return (h || 'overview') as PageId | 'cow' | 'group'
  })
  const [focusCowId, setFocusCowId] = useState<number | null>(null)
  const [focusGroupId, setFocusGroupId] = useState<number | null>(null)

  useEffect(() => {
    location.hash = page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page
  }, [page])

  const openCow = (cowId: number) => {
    setFocusCowId(cowId)
    setPage('cow')
  }

  const openGroup = (groupId: number) => {
    setFocusGroupId(groupId)
    setPage('group')
  }

  const navigate = (p: PageId) => {
    setFocusCowId(null)
    setFocusGroupId(null)
    setPage(p)
  }

  return (
    <MlProvider onOpenCow={openCow}>
      <div className="flex flex-col h-screen overflow-hidden bg-white md:flex-row">
        <Sidebar page={page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page} onNavigate={navigate} />
        <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
          <MobileNav page={page === 'cow' ? 'animals' : page === 'group' ? 'groups' : page} onNavigate={navigate} />
          <main className="flex-1 min-h-0 flex flex-col overflow-hidden">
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
      </div>
    </MlProvider>
  )
}
