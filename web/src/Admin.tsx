import { Activity, Clipboard, ShieldCheck, Trash2, UserPlus, Users } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'

import { api, message, type AuditEvent, type Role, type User } from './api'
import { Empty, Modal, Notice, Spinner } from './ui'

function UserDialog({ user, deleting, onClose, onDone }: {
  user?: User; deleting?: boolean; onClose: () => void; onDone: (notice: string, updated?: User, token?: string) => void
}) {
  const [name, setName] = useState('')
  const [username, setUsername] = useState('')
  const [role, setRole] = useState<Role>(user?.role ?? 'editor')
  const [active, setActive] = useState(user?.active ?? true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (deleting && user) {
        await api(`users/${user.id}`, 'DELETE', { confirm: username })
        onDone(`Deleted ${user.username}.`)
      } else if (user) {
        const result = await api<{ user: User }>(`users/${user.id}`, 'PATCH', { role, active })
        onDone('Account updated.', result.user)
      } else {
        const result = await api<{ user: User; invite: string }>('users', 'POST', { name, username, role })
        onDone('Account created.', result.user, result.invite)
      }
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }
  return <Modal title={deleting ? 'Delete user permanently' : user ? `Manage ${user.username}` : 'Create user'} onClose={onClose} busy={busy}
    subtitle={deleting ? 'This revokes access immediately. Shared collections and requests stay in the workspace.'
      : user ? 'Role and access changes take effect on the next request.' : 'Create the account and share a one-time setup link.'}>
    <form className="modal-form" onSubmit={submit}>
      {deleting ? <label>Type “{user?.username}” to confirm<input autoFocus value={username} onChange={event => setUsername(event.target.value)} required /></label>
        : <>
          {!user && <>
            <label>Display name <input value={name} maxLength={150} placeholder="e.g. Sam Ali" onChange={event => setName(event.target.value)} /></label>
            <label>Username <input value={username} minLength={4} maxLength={64} placeholder="e.g. sam.ali"
              onChange={event => setUsername(event.target.value)} autoComplete="off" required /></label>
          </>}
          <label>Role<select value={role} onChange={event => setRole(event.target.value as Role)}>
            <option value="editor">Editor</option><option value="admin">Admin</option></select>
            <small>{role === 'editor' ? 'Manage collections and run requests on Staging.' : 'Manage users and environments, and use Production when enabled.'}</small></label>
          {user && !user.pending && <label className="checkbox-label"><input type="checkbox" checked={active}
            onChange={event => setActive(event.target.checked)} /> Account is active</label>}
          {user?.pending && <p className="muted">This account becomes active after the setup link is accepted.</p>}
        </>}
      <Notice>{error}</Notice>
      <div className="modal-actions"><button className="button ghost" type="button" onClick={onClose} disabled={busy}>Cancel</button>
        <button className={`button ${deleting ? 'danger' : 'primary'}`} disabled={busy || (deleting && username !== user?.username)}>
          {busy && <Spinner />}{deleting ? 'Delete user' : user ? 'Save changes' : 'Create user'}
        </button></div>
    </form>
  </Modal>
}

export function UsersPage({ current, onSessionChange }: { current: User; onSessionChange: () => void }) {
  const [users, setUsers] = useState<User[] | null>(null)
  const [dialog, setDialog] = useState<{ user?: User; deleting?: boolean } | null>(null)
  const [invite, setInvite] = useState('')
  const [copied, setCopied] = useState(false)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState<number | null>(null)

  async function refresh(signal?: AbortSignal) {
    try { setUsers((await api<{ users: User[] }>('users', 'GET', undefined, signal)).users) }
    catch (error) { if (!signal?.aborted) setError(message(error)) }
  }
  useEffect(() => { const controller = new AbortController(); void refresh(controller.signal); return () => controller.abort() }, [])

  function done(success: string, updated?: User, token?: string) {
    setDialog(null)
    setNotice(success)
    if (token) { setCopied(false); setInvite(`${location.origin}/#invite=${encodeURIComponent(token)}`) }
    if (dialog?.user?.id === current.id && (dialog.deleting || updated?.role !== current.role || !updated.active)) onSessionChange()
    else void refresh()
  }
  async function reissue(user: User) {
    setError('')
    setPending(user.id)
    try { done('New setup link created.', user, (await api<{ invite: string }>(`users/${user.id}/invite`, 'POST')).invite) }
    catch (error) { setError(message(error)) } finally { setPending(null) }
  }

  return <section className="admin-view view-enter">
    <div className="page-heading"><div><div className="eyebrow">WORKSPACE ADMINISTRATION</div>
      <h1>Team access</h1><p>Invite teammates, manage roles, and revoke access.</p></div>
      <button className="button primary" onClick={() => { setError(''); setDialog({}) }}><UserPlus size={18} /> Create user</button>
    </div>
    <Notice success>{notice}</Notice><Notice>{error}</Notice>
    <div className="panel admin-panel">
      <div className="panel-heading"><span><Users size={18} /> Workspace users</span>{users && <span className="count-chip">{users.length}</span>}</div>
      {!users ? !error && <div className="inline-loading"><Spinner /> Loading users…</div> :
        <div className="table-scroll"><table><thead><tr><th>User</th><th>Role</th><th>Status</th><th><span className="visually-hidden">Actions</span></th></tr></thead>
          <tbody>{users.map(user => <tr key={user.id}>
            <td><div className="person"><div className="avatar">{user.name.slice(0, 2).toUpperCase()}</div>
              <div><strong>{user.name} {user.id === current.id && <small>(you)</small>}</strong><small>@{user.username}</small></div></div></td>
            <td><span className={`role-badge ${user.role}`}>{user.role === 'admin' && <ShieldCheck size={13} />}{user.role === 'admin' ? 'Admin' : 'Editor'}</span></td>
            <td><span className={`user-status ${user.active ? 'active' : ''}`}><i />{user.pending ? 'Invited' : user.active ? 'Active' : 'Inactive'}</span></td>
            <td><div className="row-actions">
              {user.pending && <button className="button quiet" disabled={pending === user.id} onClick={() => reissue(user)}>
                {pending === user.id ? <Spinner /> : <Clipboard size={15} />} New link</button>}
              <button className="button quiet" onClick={() => setDialog({ user })}>Manage</button>
              <button className="icon-button danger-text" aria-label={`Delete ${user.username}`} onClick={() => setDialog({ user, deleting: true })}><Trash2 size={16} /></button>
            </div></td>
          </tr>)}</tbody></table></div>}
    </div>
    {dialog && <UserDialog {...dialog} onClose={() => setDialog(null)} onDone={done} />}
    {invite && <Modal title="Share the setup link" subtitle="This link can be used once and expires in 24 hours." onClose={() => setInvite('')}>
      <div className="modal-form"><label>Setup link<input className="mono" value={invite} readOnly onFocus={event => event.target.select()} /></label>
        <div className="modal-actions"><button className="button ghost" onClick={() => setInvite('')}>Done</button>
          <button className="button primary" onClick={async () => {
            try { await navigator.clipboard.writeText(invite); setCopied(true) } catch { setCopied(false) }
          }}><Clipboard size={16} /> {copied ? 'Copied' : 'Copy link'}</button></div></div>
    </Modal>}
  </section>
}

export function ActivityPage() {
  const [events, setEvents] = useState<AuditEvent[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    api<{ events: AuditEvent[] }>('events', 'GET', undefined, controller.signal)
      .then(value => setEvents(value.events)).catch(error => { if (!controller.signal.aborted) setError(message(error)) })
    return () => controller.abort()
  }, [])
  return <section className="admin-view view-enter">
    <div className="page-heading"><div><div className="eyebrow">WORKSPACE ADMINISTRATION</div>
      <h1>Activity log</h1><p>Review account changes, collection imports, and Production sends.</p></div></div>
    <Notice>{error}</Notice>
    <div className="panel admin-panel"><div className="panel-heading"><span><Activity size={18} /> Recent events</span></div>
      {!events ? !error && <div className="inline-loading"><Spinner /> Loading activity…</div>
        : !events.length ? <Empty icon={<Activity size={24} />} title="No activity yet">Workspace events will appear here.</Empty>
          : <div className="table-scroll"><table><thead><tr><th>Event</th><th>Account</th><th>Time</th><th>Details</th></tr></thead>
            <tbody>{events.map(event => <tr key={event.id}><td><strong>{event.action.replaceAll(/[._]/g, ' ')}</strong></td>
              <td>{event.actor}</td><td>{new Date(event.created_at).toLocaleString()}</td>
              <td><div className="event-details">{Object.entries(event.detail).map(([key, value]) =>
                <span key={key}>{key.replaceAll('_', ' ')}: {String(value)}</span>)}</div></td></tr>)}</tbody></table></div>}
    </div>
  </section>
}
