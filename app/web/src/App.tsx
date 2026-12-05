import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from './api'
import StartPage from './pages/StartPage'
import ReviewPage from './pages/ReviewPage'
import type { AppStatus } from './types'

interface Toast {
  id: number
  text: string
  kind?: 'fehler'
  action?: { label: string; run: () => void }
}

interface AppContextValue {
  status: AppStatus | null
  setUser: (name: string) => Promise<void>
  toast: (text: string, opts?: { kind?: 'fehler'; action?: Toast['action'] }) => void
  go: (hash: string) => void
}

const AppContext = createContext<AppContextValue>(null!)
export const useApp = () => useContext(AppContext)

function useHash(): string {
  const [hash, setHash] = useState(window.location.hash)
  useEffect(() => {
    const on = () => setHash(window.location.hash)
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return hash
}

export default function App() {
  const hash = useHash()
  const [status, setStatus] = useState<AppStatus | null>(null)
  const [toasts, setToasts] = useState<Toast[]>([])

  // Ask again until the server answers: the page can open while it is still starting.
  useEffect(() => {
    let stop = false
    const ask = () =>
      api.status().then((s) => !stop && setStatus(s)).catch(() => !stop && window.setTimeout(ask, 800))
    ask()
    return () => {
      stop = true
    }
  }, [])

  const toast = useCallback((text: string, opts: { kind?: 'fehler'; action?: Toast['action'] } = {}) => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t.slice(-2), { id, text, ...opts }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), opts.action ? 6000 : 3500)
  }, [])

  const setUser = useCallback(async (name: string) => {
    const r = await api.saveUser(name)
    setStatus((s) => (s ? { ...s, user: r.user } : s))
  }, [])

  const go = useCallback((h: string) => {
    window.location.hash = h
  }, [])

  const review = hash.match(/^#\/review\/([0-9a-f]+)/)

  return (
    <AppContext.Provider value={{ status, setUser, toast, go }}>
      {review ? <ReviewPage key={review[1]} id={review[1]} /> : <StartPage />}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind || ''}`}>
            {t.text}
            {t.action && (
              <button
                onClick={() => {
                  t.action!.run()
                  setToasts((x) => x.filter((y) => y.id !== t.id))
                }}
              >
                {t.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </AppContext.Provider>
  )
}
