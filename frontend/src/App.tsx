import { useEffect } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { RequireAuth } from './components/layout/ProtectedRoute'
import { Shell } from './components/layout/Shell'
import Alerts from './pages/Alerts'
import Anomalies from './pages/Anomalies'
import AskSmartlog from './pages/AskSmartlog'
import DemoMode from './pages/DemoMode'
import Dashboard from './pages/Dashboard'
import IncidentDetailPage from './pages/IncidentDetail'
import Incidents from './pages/Incidents'
import LiveMonitor from './pages/LiveMonitor'
import Login from './pages/Login'
import ModelPerformance from './pages/ModelPerformance'
import NotFound from './pages/NotFound'
import Playground from './pages/Playground'
import Profile from './pages/Profile'
import Register from './pages/Register'
import Settings from './pages/Settings'
import Upload from './pages/Upload'
import WebImport from './pages/WebImport'
import { useAuthStore } from './store/auth'

export default function App() {
  const bootstrap = useAuthStore((s) => s.bootstrap)

  useEffect(() => {
    void bootstrap()
  }, [bootstrap])

  return (
    <Routes>
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />

      <Route element={<RequireAuth />}>
        <Route element={<Shell />}>
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/live" element={<LiveMonitor />} />
          <Route path="/playground" element={<Playground />} />
          <Route path="/upload" element={<Upload />} />
          <Route path="/web-import" element={<WebImport />} />
          <Route path="/incidents" element={<Incidents />} />
          <Route path="/incidents/:id" element={<IncidentDetailPage />} />
          <Route path="/anomalies" element={<Anomalies />} />
          <Route path="/models" element={<ModelPerformance />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/ask" element={<AskSmartlog />} />
          <Route path="/demo" element={<DemoMode />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Route>
    </Routes>
  )
}
