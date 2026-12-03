import { ArrowRight, Braces, Cable, FolderTree, LockKeyhole, ShieldCheck, Terminal } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { api, message, type Theme } from './api'
import { Brand, Notice, Spinner, ThemeToggle, usePageTheme } from './ui'

const themeKey = 'elryan:sign-in-theme'

export function Access({ invite, onSuccess }: { invite: string; onSuccess: () => Promise<void> }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [theme, setTheme] = useState<Theme>(() => {
    try { return localStorage.getItem(themeKey) === 'dark' ? 'dark' : 'light' }
    catch { return 'light' }
  })
  usePageTheme(theme)

  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark'
    setTheme(next)
    try { localStorage.setItem(themeKey, next) } catch { /* The theme still works on this page. */ }
  }

  async function enter(guest = false) {
    setBusy(true)
    setError('')
    try {
      if (guest) {
        await api('guest', 'POST', { theme })
      } else if (invite) {
        await api('activate', 'POST', { token: invite, password })
        history.replaceState(null, '', window.location.pathname)
      } else {
        await api('login', 'POST', { username, password })
      }
      await onSuccess()
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void enter()
  }

  return <>
    <header className="topbar access-header">
      <Brand />
      <ThemeToggle theme={theme} busy={busy} onToggle={toggleTheme} />
    </header>
    <main className="access-layout">
      <section className="access-showcase">
        <div className="access-visual" aria-hidden="true">
          <div className="orbit orbit-outer" /><div className="orbit orbit-inner" />
          <div className="orbit-center"><Cable size={45} strokeWidth={1.5} /></div>
          <div className="orbit-node node-top"><Braces size={22} /></div>
          <div className="orbit-node node-right"><ShieldCheck size={22} /></div>
          <div className="orbit-node node-bottom"><Terminal size={22} /></div>
        </div>
        <div className="access-copy">
          <div className="eyebrow"><span className="signal-dot" /> INTERNAL DEVELOPER TOOLS</div>
          <h1>Your APIs.<br /><span>One workspace.</span></h1>
          <p>Organize endpoints, test requests, and share what you ship with the Elryan team.</p>
          <div className="access-tags"><span><FolderTree size={15} /> Shared collections</span><span><LockKeyhole size={15} /> Controlled environments</span></div>
        </div>
      </section>
      <section className="access-form-wrap">
        <form className="access-form" onSubmit={submit}>
          <div className="empty-icon"><LockKeyhole size={21} /></div>
          <p className="eyebrow">ELRYAN API HUB</p>
          <h2>{invite ? 'Set up your account' : 'Welcome back'}</h2>
          <p className="muted">{invite ? 'Choose a password to accept your invitation.' : 'Sign in to open your team’s API workspace.'}</p>
          <Notice>{error}</Notice>
          {!invite && <label>Username<input value={username} onChange={event => setUsername(event.target.value)}
            autoComplete="username" placeholder="Your username" required /></label>}
          <label>Password<input type="password" value={password} onChange={event => setPassword(event.target.value)}
            autoComplete={invite ? 'new-password' : 'current-password'} minLength={invite ? 12 : undefined}
            placeholder={invite ? 'At least 12 characters' : 'Your password'} required /></label>
          <button className="button primary access-submit" disabled={busy}>
            {busy ? <Spinner /> : <ArrowRight size={17} />}{invite ? 'Activate account' : 'Sign in'}
          </button>
          {!invite && <button type="button" className="button secondary" disabled={busy} onClick={() => void enter(true)}>
            Enter as a guest
          </button>}
          <div className="access-foot"><ShieldCheck size={15} /> Access is managed by your workspace Admin.</div>
        </form>
      </section>
    </main>
  </>
}
