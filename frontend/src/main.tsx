import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router'
import { LibraryGate } from './components/LibraryGate'
import { PlayerBar } from './components/PlayerBar'
import { SideMenu } from './components/SideMenu'
import { JobsProvider } from './jobs'
import { AttentionPage } from './pages/AttentionPage'
import { DownloadsPage } from './pages/DownloadsPage'
import { ExportifyFilesPage } from './pages/ExportifyFilesPage'
import { GuidePage } from './pages/GuidePage'
import { PlaylistRoute } from './pages/PlaylistPage'
import { VersionsPage } from './pages/VersionsPage'
import { PlaylistsPage } from './pages/PlaylistsPage'
import { SchedulesPage } from './pages/SchedulesPage'
import { SettingsPage } from './pages/SettingsPage'
import { PlayerProvider } from './player'
import './styles.css'

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 5_000 } } })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <JobsProvider>
          <PlayerProvider>
            <div className="layout">
              <SideMenu />
              <main className="content">
                <LibraryGate>
                  <Routes>
                    <Route path="/" element={<PlaylistsPage />} />
                    <Route path="/attention" element={<AttentionPage />} />
                    <Route path="/downloads" element={<DownloadsPage />} />
                    <Route path="/schedules" element={<SchedulesPage />} />
                    <Route path="/exportify" element={<ExportifyFilesPage />} />
                    <Route path="/settings" element={<SettingsPage />} />
                    <Route path="/guide" element={<GuidePage />} />
                    <Route path="/versions" element={<VersionsPage />} />
                    <Route path="/:folder/:name" element={<PlaylistRoute />} />
                    <Route
                      path="*"
                      element={
                        <p className="notice">
                          Page not found. <Link to="/">Go to your playlists</Link>
                        </p>
                      }
                    />
                  </Routes>
                </LibraryGate>
              </main>
            </div>
            <PlayerBar />
          </PlayerProvider>
        </JobsProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
