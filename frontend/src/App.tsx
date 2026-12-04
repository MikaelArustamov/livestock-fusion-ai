import { useEffect, useState } from 'react'
import { Sidebar, type PageId } from './components/Shell'
import { OverviewPage } from './pages/Overview'
import { VideoAnalysisPage } from './pages/VideoAnalysis'
import { HerdPage } from './pages/Herd'
import { CowDetailPage } from './pages/CowDetail'
import { CameraPage } from './pages/Camera'
import { DevicesPage } from './pages/Devices'
import { MlProvider } from './mlProvider'

export default function App() {
  const [page, setPage] = useState<PageId | 'cow'>(() => (location.hash.slice(1) || 'overview') as PageId | 'cow')
  const [focusCowId, setFocusCowId] = useState<number | null>(null)

  useEffect(() => {
    location.hash = page === 'cow' ? 'animals' : page
  }, [page])

  const openCow = (cowId: number) => {
    setFocusCowId(cowId)
    setPage('cow')
  }

  const navigate = (p: PageId) => {
    setFocusCowId(null)
    setPage(p)
  }

  return (
    <MlProvider onOpenCow={openCow}>
      <div className="flex h-screen overflow-hidden bg-white">
        <Sidebar page={page === 'cow' ? 'animals' : page} onNavigate={navigate} />
        <main className="flex-1 min-w-0 flex flex-col">
          {page === 'overview' && <OverviewPage onNavigate={navigate} onOpenCow={openCow} />}
          {page === 'animals' && <HerdPage onOpenCow={openCow} />}
          {page === 'cow' && focusCowId != null && (
            <CowDetailPage key={focusCowId} cowId={focusCowId} onBack={() => navigate('animals')} />
          )}
          {page === 'video' && <VideoAnalysisPage />}
          {page === 'camera' && <CameraPage />}
          {page === 'devices' && <DevicesPage />}
        </main>
      </div>
    </MlProvider>
  )
}
