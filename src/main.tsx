import React, { useCallback } from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import { RepoProvider } from './contexts/RepoContext.tsx'
import type { PersistedRepoState } from './contexts/RepoContext.tsx'
import { AuthProvider, useAuth } from './contexts/AuthContext.tsx'
import { saveActiveRepo } from './services/authApi.ts'
import './index.css'

// Each account gets its own active repository, saved on the backend so it follows
// the user across logins and devices. Signed-out visitors keep theirs in the browser.
const ScopedRepoProvider = ({ children }: { children: React.ReactNode }) => {
  const { user, loading, setUser } = useAuth()

  const persistForUser = useCallback((s: PersistedRepoState) => {
    saveActiveRepo({ analysis_id: s.analysisId, repo_url: s.repoUrl, repo_name: s.repoName, source: s.source })
      .then(setUser)
      .catch(err => console.error('[RepoMind] Could not save active repository', err))
  }, [setUser])

  // Wait for the stored session to be checked so we never flash another scope's repo.
  if (loading) return null

  if (!user) {
    return <RepoProvider key="guest" storageKey="repomind_active_repo:guest">{children}</RepoProvider>
  }

  const saved = user.active_repo
  return (
    <RepoProvider
      key={`user-${user.id}`}
      serverState={saved ? { analysisId: saved.analysis_id, repoUrl: saved.repo_url, repoName: saved.repo_name, source: saved.source } : null}
      onPersist={persistForUser}
    >
      {children}
    </RepoProvider>
  )
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthProvider>
      <ScopedRepoProvider>
        <App />
      </ScopedRepoProvider>
    </AuthProvider>
  </React.StrictMode>,
)
