import { Activity, ArrowRight, Braces, Cable, Cloud, FilePlus2, FolderTree, Globe2, Layers3, LayoutGrid, LogOut, PanelLeft, Plus, ShieldCheck, Sparkles, Terminal, Upload, Users, X } from 'lucide-react'
import { StrictMode, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'

import { Access } from './Access'
import { ActivityPage, UsersPage } from './Admin'
import { CollectionTree, type TreeAction } from './CollectionTree'
import { ImportDialog, TreeDialog } from './Dialogs'
import { PersonalEnvironmentsPage } from './PersonalEnvironments'
import { RequestEditor } from './RequestPane'
import { api, message, type Definition, type Item, type Library, type PersonalEnvironment, type RequestItem, type Session, type Tab, type Theme, type User } from './api'
import { Brand, Empty, MethodBadge, Notice, Spinner, ThemeToggle, usePageTheme } from './ui'
import './styles.css'

const emptyLibrary: Library = { collections: [], items: [] }
const nav = [
  { tab: 'workspace', name: 'Workspace', icon: LayoutGrid, admin: false },
  { tab: 'environments', name: 'My environments', icon: Globe2, admin: false },
  { tab: 'users', name: 'Team access', icon: Users, admin: true },
  { tab: 'activity', name: 'Activity log', icon: Activity, admin: true },
] as const

function serializedDefinition(value: Definition | null | undefined) {
  return JSON.stringify(value, (_key, field: unknown) => {
    if (!field || typeof field !== 'object' || Array.isArray(field)) return field
    // PostgreSQL JSONB can return object keys in a different order from a newly saved draft.
    return Object.fromEntries(Object.entries(field).sort(([left], [right]) => left.localeCompare(right)))
  })
}

function Overview({ user, library, environmentCount, onImport, onCreate, onSelect }: {
  user: User | null; library: Library; environmentCount: number; onImport: () => void; onCreate: () => void; onSelect: (id: string) => void
}) {
  const requests = library.items.filter(item => item.kind === 'request')
  const folders = library.items.length - requests.length
  return <div className="overview view-enter">
    <div className="page-heading"><div><div className="eyebrow"><span className="signal-dot" /> DEVELOPER WORKSPACE</div>
      <h1>API Workspace</h1><p>{user ? `Welcome, ${user.first_name || user.username}. Here’s where your team builds and tests API requests.`
        : 'Browse saved requests and run eligible GET or HEAD requests in a shared Staging environment.'}</p></div>
      {user && <button className="button secondary" onClick={onImport}><Upload size={17} /> Import JSON</button>}</div>
    <section className="hero">
      <div className="hero-copy"><span className="hero-tag"><Sparkles size={14} /> ELRYAN API HUB</span>
        <h2>From ticket to<br /><span>tested endpoint.</span></h2>
        <p>{user ? 'Organize requests in collections, test them on Staging, and give your team a reproducible starting point.'
          : 'Select a request from Collections to get started.'}</p>
        {user && <button className="button primary" onClick={onCreate}>
          {library.collections.length ? <FilePlus2 size={18} /> : <Plus size={18} />}
          {library.collections.length ? 'New request' : 'Create collection'} <ArrowRight size={16} /></button>}
      </div>
      <div className="hero-art" aria-hidden="true">
        <div className="art-orbit art-orbit-a" /><div className="art-orbit art-orbit-b" />
        <div className="art-icon"><Cable size={34} strokeWidth={1.5} /></div>
        <div className="art-request"><MethodBadge method="GET" /><code>/api/products</code><ArrowRight size={15} /></div>
        <div className="art-response"><Terminal size={16} /><code>200 OK</code><span>24 ms</span></div>
        <div className="art-braces"><Braces size={25} /></div>
      </div>
    </section>
    <div className="stats-grid">
      <div className="stat-card"><span className="stat-icon indigo"><Layers3 size={20} /></span><div><strong>{library.collections.length}</strong><span>Collections</span></div></div>
      <div className="stat-card"><span className="stat-icon teal"><FolderTree size={20} /></span><div><strong>{folders}</strong><span>Folders</span></div></div>
      <div className="stat-card"><span className="stat-icon purple"><Braces size={20} /></span><div><strong>{requests.length}</strong><span>Saved requests</span></div></div>
      <div className="stat-card"><span className="stat-icon green"><Cloud size={20} /></span><div><strong>{environmentCount}</strong><span>{user ? 'Environments' : 'Shared environments'}</span></div></div>
    </div>
    <section className="panel overview-recent">
      <div className="panel-heading"><span><Activity size={18} /> Recently updated requests</span></div>
      {requests.length ? <ul className="recent-list">{[...requests].sort((a, b) => b.updated_at.localeCompare(a.updated_at)).slice(0, 5).map(item => <li key={item.id}>
        <button onClick={() => onSelect(item.id)}><MethodBadge method={item.method} /><strong>{item.name}</strong>
          <span>{library.collections.find(row => row.id === item.collection)?.name}</span><ArrowRight size={16} /></button>
      </li>)}</ul> : <Empty icon={<Terminal size={23} />} title="No requests yet">
        {user ? 'Create a request or import an existing Postman collection.'
          : 'Saved requests will appear here.'}
      </Empty>}
    </section>
  </div>
}

function Workspace({ user, theme, onThemeChange, onSessionChange }: {
  user: User | null; theme: Theme; onThemeChange: (theme: Theme) => Promise<void>; onSessionChange: () => Promise<void>
}) {
  const [library, setLibrary] = useState<Library>(emptyLibrary)
  const [environments, setEnvironments] = useState<PersonalEnvironment[]>([])
  const [loaded, setLoaded] = useState(false)
  const [tab, setTab] = useState<Tab>('workspace')
  const [selected, setSelected] = useState<RequestItem | null>(null)
  const [draft, setDraft] = useState<Definition | null>(null)
  const [open, setOpen] = useState<Set<string>>(new Set())
  const [action, setAction] = useState<TreeAction | null>(null)
  const [globalNew, setGlobalNew] = useState(false)
  const [importing, setImporting] = useState(false)
  const [mobile, setMobile] = useState(false)
  const [picking, setPicking] = useState(false)
  const [saving, setSaving] = useState(false)
  const [pendingTheme, setPendingTheme] = useState<Theme | null>(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [retry, setRetry] = useState(0)
  const search = useRef<HTMLInputElement>(null)
  const picker = useRef<AbortController | null>(null)
  const currentSelection = useRef(selected)
  currentSelection.current = selected
  const admin = user?.role === 'admin'
  const displayName = user?.name ?? 'Guest'
  const activeTheme = pendingTheme ?? theme
  const selectedCollection = selected && library.collections.find(row => row.id === selected.collection)
  const dirty = useMemo(() => draft !== null && selected !== null &&
    serializedDefinition(draft) !== serializedDefinition(selected.definition), [draft, selected])

  function fail(error: unknown) {
    setError(message(error))
  }

  async function refresh(signal?: AbortSignal) {
    try {
      const [shared, personal] = await Promise.all([
        api<Library>('collections', 'GET', undefined, signal),
        api<{ environments: PersonalEnvironment[] }>('personal-environments', 'GET', undefined, signal),
      ])
      if (signal?.aborted) return
      setLibrary(shared)
      setEnvironments(personal.environments)
      setSelected(current => current && shared.items.some(item => item.id === current.id) ? current : null)
      setLoaded(true)
    } catch (error) { if (!signal?.aborted) fail(error) }
  }

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => { controller.abort(); picker.current?.abort() }
  }, [retry])
  usePageTheme(activeTheme)
  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(''), 4200)
    return () => window.clearTimeout(timeout)
  }, [notice])
  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('dialog[open]')) return
        event.preventDefault()
        setMobile(true)
        requestAnimationFrame(() => search.current?.focus())
      }
    }
    window.addEventListener('keydown', keyboard)
    return () => window.removeEventListener('keydown', keyboard)
  }, [])
  useEffect(() => {
    if (!dirty) return
    function leaving(event: BeforeUnloadEvent) { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', leaving)
    return () => window.removeEventListener('beforeunload', leaving)
  }, [dirty])

  function discard() { return !dirty || window.confirm('Discard unsaved request changes?') }
  function toggle(id: string) {
    setOpen(current => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }
  function reveal(collection: string, parent?: string | null) {
    const byId = new Map(library.items.map(item => [item.id, item]))
    setOpen(current => {
      const next = new Set(current)
      next.add(collection)
      let path = parent
      while (path) { next.add(path); path = byId.get(path)?.parent }
      return next
    })
  }
  function show(item: RequestItem) {
    setSelected(item); setDraft(item.definition); setTab('workspace'); setMobile(false)
    reveal(item.collection, item.parent)
  }
  function cancelPick() {
    picker.current?.abort(); picker.current = null; setPicking(false)
  }
  async function select(id: string) {
    if (id === selected?.id) { setTab('workspace'); setMobile(false); return }
    if (!discard()) return
    picker.current?.abort()
    const controller = new AbortController()
    picker.current = controller
    setPicking(true); setError('')
    try {
      const item = await api<RequestItem>(`items/${id}`, 'GET', undefined, controller.signal)
      if (picker.current === controller) show(item)
    } catch (error) { if (!controller.signal.aborted) fail(error) }
    finally { if (picker.current === controller) { picker.current = null; setPicking(false) } }
  }
  async function save() {
    if (!selected || !draft) return
    const savingId = selected.id
    setSaving(true); setError('')
    try {
      const item = await api<RequestItem>(`items/${selected.id}`, 'PATCH', { revision: selected.revision, definition: draft })
      if (currentSelection.current?.id === savingId) {
        setSelected(item)
        setDraft(current => current === draft ? item.definition : current)
      }
      setNotice('Request saved.')
      await refresh()
    } catch (error) { fail(error) } finally { setSaving(false) }
  }
  async function move(item: Item, parent: string | null) {
    setError('')
    try {
      const moved = await api<RequestItem>(`items/${item.id}`, 'PATCH', { revision: item.revision, parent })
      if (currentSelection.current?.id === moved.id) setSelected(moved)
      reveal(item.collection, parent); setNotice('Item moved.'); await refresh()
    } catch (error) { fail(error) }
  }
  function showAction(next: TreeAction, fromOverview = false) {
    if ((next.type === 'new' && next.kind === 'request' || next.type === 'delete' && next.item.id === selected?.id) && !discard()) return
    setGlobalNew(fromOverview); setAction(next); setMobile(false)
  }
  function workspaceHome() {
    if (!discard()) return
    cancelPick(); setSelected(null); setDraft(null); setTab('workspace'); setMobile(false); setError('')
  }
  function changeTab(next: Tab) {
    if (next === 'workspace') { workspaceHome(); return }
    cancelPick(); setTab(next); setMobile(false); setError('')
  }
  async function toggleTheme() {
    if (pendingTheme !== null) return
    const next = theme === 'dark' ? 'light' : 'dark'
    setPendingTheme(next)
    try { await onThemeChange(next) }
    catch (error) { fail(error) }
    finally { setPendingTheme(null) }
  }
  async function signOut() {
    if (!discard()) return
    try { await api('logout', 'POST'); await onSessionChange() } catch (error) { fail(error) }
  }

  return <div className="app-shell">
    <header className="topbar">
      <div className="topbar-left"><button className="icon-button mobile-menu" aria-label={mobile ? 'Hide sidebar' : 'Show sidebar'}
        aria-expanded={mobile} onClick={() => setMobile(!mobile)}>{mobile ? <X size={21} /> : <PanelLeft size={21} />}</button>
        <button className="brand-button" aria-label="Workspace home" onClick={workspaceHome}><Brand /></button></div>
      <div className="topbar-right">
        <div className="topbar-person"><div className="avatar" aria-hidden="true">{displayName.slice(0, 2).toUpperCase()}</div>
          <div className="topbar-name"><strong>{displayName}</strong>{user && <span>{admin ? 'Admin' : 'Editor'}</span>}</div></div>
        <ThemeToggle theme={activeTheme} busy={pendingTheme !== null} onToggle={toggleTheme} />
        <button className="icon-button" aria-label={user ? 'Sign out' : 'Exit guest mode'} title={user ? 'Sign out' : 'Exit guest mode'}
          onClick={signOut}><LogOut size={18} /></button>
      </div>
    </header>
    <div className="app-body">
      {mobile && <button className="mobile-scrim" aria-label="Close sidebar" onClick={() => setMobile(false)} />}
      <aside className={`sidebar ${mobile ? 'mobile-open' : ''}`}>
        <div className="workspace-emblem"><div className="workspace-icon"><Cable size={23} /></div>
          <div><strong>Elryan API Hub</strong><small>INTERNAL API TOOLKIT</small></div></div>
        <nav className="navigation" aria-label="Workspace sections">{nav.filter(item => admin || !item.admin).map(({ tab: key, name, icon: Icon }) =>
          <button className={tab === key ? 'active' : ''} aria-current={tab === key ? 'page' : undefined} key={key} onClick={() => changeTab(key)}>
            <Icon size={18} />{!user && key === 'environments' ? 'Shared environments' : name}</button>)}</nav>
        <CollectionTree library={library} selected={tab === 'workspace' ? selected?.id ?? null : null} open={open}
          setOpen={toggle} searchRef={search} readOnly={!user} onSelect={select} onAction={showAction}
          onImport={() => { setImporting(true); setMobile(false) }} onMove={move} />
        <div className="sidebar-footer"><ShieldCheck size={15} /> {user ? 'Team workspace' : 'Read-only Guest access'} <span>v1.0</span></div>
      </aside>
      <main className="app-main" id="main-content">
        <Notice>{error}</Notice>
        {!loaded ? error ? <button className="button secondary" onClick={() => { setError(''); setRetry(retry + 1) }}>Retry</button>
          : <div className="inline-loading"><Spinner /> Loading workspace…</div> : null}
        {loaded && tab === 'workspace' && (picking ? <div className="inline-loading"><Spinner /> Loading request…</div>
          : selected && draft ? <RequestEditor key={selected.id} item={selected} draft={draft}
            collection={selectedCollection?.name ?? 'Shared collection'} collectionVariables={selectedCollection?.variables}
            userId={user?.id} environments={environments} onManageEnvironments={() => changeTab('environments')}
            dirty={dirty} saving={saving} onEdit={setDraft} onSave={save}
            onDelete={() => showAction({ type: 'delete', item: selected })} />
            : <Overview user={user} library={library} environmentCount={environments.length} onImport={() => setImporting(true)}
              onCreate={() => library.collections.length
                ? showAction({ type: 'new', kind: 'request', collection: '', parent: null }, true)
                : showAction({ type: 'collection' })} onSelect={select} />)}
        {loaded && admin && tab === 'users' && <UsersPage current={user} onSessionChange={() => void onSessionChange()} />}
        {loaded && tab === 'environments' && <PersonalEnvironmentsPage environments={environments} admin={admin} guest={!user} refresh={refresh} />}
        {loaded && admin && tab === 'activity' && <ActivityPage />}
      </main>
    </div>
    {notice && <div className="toast"><Notice success>{notice}</Notice></div>}
    {user && action && <TreeDialog action={action} library={library} standalone={globalNew}
      onClose={() => setAction(null)} onChange={(notice, collection, parent, item) => {
        setAction(null); setNotice(notice); setError('')
        if (item && action.type === 'new') show(item)
        else {
          if (item && item.id === selected?.id) setSelected(item)
          reveal(collection, parent)
        }
        void refresh()
      }} />}
    {user && importing && <ImportDialog
      onClose={() => setImporting(false)} onImported={collection => {
      setImporting(false); setNotice(`${collection.name} imported.`); reveal(collection.id); void refresh()
    }} />}
  </div>
}

function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [error, setError] = useState('')
  const invite = new URLSearchParams(location.hash.slice(1)).get('invite') ?? ''
  async function refresh(signal?: AbortSignal) {
    const result = await api<Session>('session', 'GET', undefined, signal)
    if (!signal?.aborted) { setSession(result); setError('') }
  }
  function retry(signal?: AbortSignal) {
    void refresh(signal).catch(error => { if (!signal?.aborted) setError(message(error)) })
  }
  async function saveTheme(owner: Session, theme: Theme) {
    const saved = await api<{ theme: Theme }>('preferences', 'PATCH', { theme })
    setSession(current => current && current.guest === owner.guest && current.user?.id === owner.user?.id
      ? { ...current, theme: saved.theme } : current)
  }
  useEffect(() => { const controller = new AbortController(); retry(controller.signal); return () => controller.abort() }, [])
  useEffect(() => {
    const expired = () => retry()
    window.addEventListener('elryan:session-expired', expired)
    return () => window.removeEventListener('elryan:session-expired', expired)
  }, [])
  if (!session) return <div className="boot"><Brand />{error ? <><Notice>{error}</Notice>
    <button className="button secondary" onClick={() => retry()}>Retry</button></> : <div className="inline-loading"><Spinner /> Opening workspace…</div>}</div>
  const { user, guest, theme } = session
  return (!user && !guest) || invite ? <Access key={invite || 'sign-in'} invite={invite} onSuccess={refresh} />
    : <Workspace key={user ? `${user.id}-${user.role}` : 'guest'} user={user} theme={theme}
      onThemeChange={next => saveTheme(session, next)}
      onSessionChange={async () => {
        try { await refresh() } catch (error) { setSession(null); setError(message(error)) }
      }} />
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
