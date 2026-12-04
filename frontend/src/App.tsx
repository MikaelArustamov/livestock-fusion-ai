import { useEffect, useState } from 'react'
import { Sidebar, type PageId } from './components/Sidebar'
import { OverviewPage } from './pages/Overview'
import { VideoAnalysisPage } from './pages/VideoAnalysis'
import { AnimalsPage } from './pages/Animals'
import { CameraPage } from './pages/Camera'
import { DevicesPage } from './pages/Devices'

export default function App() {
  const [page, setPage] = useState<PageId>(() => (location.hash.slice(1) || 'overview') as PageId)

  useEffect(() => {
    location.hash = page
  }, [page])

  return (
    <div className="flex min-h-screen bg-cream">
      <Sidebar page={page} onNavigate={setPage} />
      <main className="flex-1 min-w-0 px-6 py-7 max-w-[1180px]">
        {page === 'overview' && <OverviewPage onNavigate={setPage} />}
        {page === 'video' && <VideoAnalysisPage />}
        {page === 'animals' && <AnimalsPage />}
        {page === 'camera' && <CameraPage />}
        {page === 'devices' && <DevicesPage />}
      </main>
    </div>
  )
}
