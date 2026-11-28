import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Toaster } from 'react-hot-toast'
import App from './App'
import { ErrorBoundary } from './components/ErrorBoundary'
import './index.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ErrorBoundary>
          <App />
        </ErrorBoundary>
        <Toaster
          position="top-right"
          toastOptions={{
            style: {
              background: 'var(--sl-panel)',
              color: 'var(--sl-fg)',
              border: '1px solid var(--sl-line)',
              borderRadius: '14px',
              fontSize: '13px',
              boxShadow: '0 18px 40px -24px rgba(0,0,0,0.8)',
            },
            success: { iconTheme: { primary: '#22d3ee', secondary: '#0b1220' } },
            error: { iconTheme: { primary: '#fb7185', secondary: '#0b1220' } },
          }}
        />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
