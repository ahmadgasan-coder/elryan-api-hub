import { AlertCircle, Check, LoaderCircle, Moon, Sun, X } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, type ReactNode } from 'react'

import type { Method, Theme } from './api'
import logo from './elryan-logo.png'

export function Brand() {
  return <div className="brand"><img src={logo} width="96" height="24" alt="Elryan" /><span />
    <strong>API Hub</strong></div>
}

export function usePageTheme(theme: Theme) {
  useLayoutEffect(() => {
    const root = document.documentElement
    const browserColor = document.querySelector('meta[name="theme-color"]')
    const defaultColor = browserColor?.getAttribute('content')
    root.dataset.theme = theme
    if (theme === 'dark') browserColor?.setAttribute('content', '#0b1020')
    return () => {
      delete root.dataset.theme
      if (defaultColor) browserColor?.setAttribute('content', defaultColor)
    }
  }, [theme])
}

export function ThemeToggle({ theme, busy = false, onToggle }: { theme: Theme; busy?: boolean; onToggle: () => void }) {
  const dark = theme === 'dark'
  return <button type="button" className="icon-button" aria-label="Dark mode" aria-pressed={dark}
    aria-disabled={busy} title={dark ? 'Switch to light mode' : 'Switch to dark mode'}
    onClick={() => { if (!busy) onToggle() }}>{dark ? <Sun size={18} /> : <Moon size={18} />}</button>
}

export function MethodBadge({ method }: { method: Method | '' | undefined }) {
  return <span className={`method method-${method?.toLowerCase() ?? 'get'}`}>{method || 'GET'}</span>
}


export function Notice({ children, success = false }: { children: ReactNode; success?: boolean }) {
  if (!children) return null
  return <div className={`notice ${success ? 'success' : ''}`} role={success ? 'status' : 'alert'}>
    {success ? <Check size={16} /> : <AlertCircle size={16} />}<div>{children}</div>
  </div>
}

export function Spinner() { return <LoaderCircle size={16} className="spin" aria-hidden="true" /> }

export function Modal({ title, subtitle, children, onClose, busy = false, wide = false }: {
  title: string; subtitle?: string; children: ReactNode; onClose: () => void; busy?: boolean; wide?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => { element?.close() }
  }, [])
  return <dialog ref={dialog} className={`modal ${wide ? 'wide' : ''}`} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <div className="modal-heading"><div><h2 id={titleId}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      <button className="icon-button" aria-label="Close dialog" onClick={onClose} disabled={busy}><X size={19} /></button>
    </div>
    {children}
  </dialog>
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return <div className="empty"><div className="empty-icon">{icon}</div><h3>{title}</h3><p>{children}</p></div>
}
