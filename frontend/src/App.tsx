import { useEffect, useState } from 'react'
import { Sidebar, type PageId } from './components/Sidebar'
import { OverviewPage } from './pages/Overview'
import { VideoAnalysisPage } from './pages/VideoAnalysis'
import { AnimalsPage } from './pages/Animals'
import { CameraPage } from './pages/Camera'
import { DevicesPage } from './pages/Devices'
import { MlProvider } from './mlProvider'

export default function App() {
  const [page, setPage] = useState<PageId>(() => (location.hash.slice(1) || 'overview') as PageId)
  const [focusCowId, setFocusCowId] = useState<number | null>(null)

  useEffect(() => {
    location.hash = page
  }, [page])

  const openCow = (cowId: number) => {
    setFocusCowId(cowId)
    setPage('animals')
  }

  return (
    <MlProvider onOpenCow={openCow}>
      <div className="flex min-h-screen bg-cream">
        <Sidebar page={page} onNavigate={(p) => { setFocusCowId(null); setPage(p) }} />
        <main className="flex-1 min-w-0 px-6 py-7 max-w-[1180px]">
          {page === 'overview' && <OverviewPage onNavigate={setPage} onOpenCow={openCow} />}
          {page === 'video' && <VideoAnalysisPage />}
          {page === 'animals' && <AnimalsPage key={focusCowId ?? 'auto'} initialCowId={focusCowId} />}
          {page === 'camera' && <CameraPage />}
          {page === 'devices' && <DevicesPage />}
        </main>
      </div>
    </MlProvider>
  )
}
