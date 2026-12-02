import { FlaskConical, Globe2, Plus, SlidersHorizontal, Trash2, Upload } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import { api, message, type EnvironmentImport, type PersonalEnvironment } from './api'
import { Empty, Modal, Notice, Spinner } from './ui'

interface VariableRow { key: string; value: string }

function environmentRows(variables: Record<string, string> = {}): VariableRow[] {
  const rows = Object.entries(variables).map(([key, value]) => ({ key, value }))
  return rows.length ? rows : [{ key: '', value: '' }]
}

function EnvironmentDialog({ environment, importing, removing, onClose, onSaved }: {
  environment?: PersonalEnvironment; importing?: boolean; removing?: boolean;
  onClose: () => void; onSaved: (notice: string) => void
}) {
  const [name, setName] = useState(environment?.name ?? '')
  const [rows, setRows] = useState(() => environmentRows(environment?.variables))
  const [imported, setImported] = useState<EnvironmentImport | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  function updateRow(index: number, patch: Partial<VariableRow>) {
    setRows(current => current.map((row, position) => position === index ? { ...row, ...patch } : row))
  }

  async function readExport(file: File) {
    setError('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('file', file)
      const preview = await api<EnvironmentImport>('personal-environments/import', 'POST', form)
      setImported(preview)
      setName(preview.name)
      setRows(environmentRows(preview.variables))
    } catch (error) {
      setImported(null)
      setError(message(error))
    } finally { setBusy(false) }
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const path = environment ? `personal-environments/${environment.id}` : 'personal-environments'
      if (removing) {
        await api(path, 'DELETE')
        onSaved('Personal environment deleted.')
      } else {
        const entries = rows.map(({ key, value }) => [key.trim(), value] as const).filter(([key, value]) => key || value)
        if (entries.some(([key]) => !key)) throw new Error('Enter a key for each value.')
        if (new Set(entries.map(([key]) => key)).size !== entries.length) throw new Error('Use a different key on each row.')
        await api(path, environment ? 'PATCH' : 'POST', {
          name, variables: Object.fromEntries(entries),
        })
        onSaved(importing ? 'Personal environment imported.' : 'Personal environment saved.')
      }
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }

  const title = removing ? `Delete ${environment?.name}?` : environment ? 'Edit personal environment' :
    importing ? 'Import Postman environment' : 'New personal environment'
  return <Modal title={title} onClose={onClose} busy={busy} subtitle={removing
    ? 'This removes your environment. Shared endpoints will still be available.'
    : 'Use variables such as {{baseUrl}} and {{store}} in your requests.'} wide={!removing}>
    <form className="modal-form" onSubmit={submit}>
      {importing && <label>Postman environment file<input type="file" accept=".json,application/json" disabled={busy}
        onChange={event => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          if (file) void readExport(file)
        }} /></label>}
      {!!imported?.skipped && <Notice>Skipped {imported.skipped} disabled, sensitive, or unsupported {imported.skipped === 1 ? 'entry' : 'entries'}.</Notice>}
      {!removing && (!importing || imported) && <>
        <label>Environment name<input value={name} onChange={event => setName(event.target.value)}
          maxLength={100} required placeholder="e.g. QA – Arabic store" /></label>
        <fieldset className="environment-variables" disabled={busy}>
          <legend>Variables</legend>
          <div className="environment-variable-row variable-headings" aria-hidden="true"><span>Key</span><span>Value</span></div>
          {rows.map((row, index) => <div className="environment-variable-row" key={index}>
            <input className="mono" aria-label={`Key ${index + 1}`} placeholder="e.g. baseUrl" maxLength={80} spellCheck={false}
              value={row.key} onChange={event => updateRow(index, { key: event.target.value })} />
            <input className="mono" aria-label={`Value ${index + 1}`} placeholder="https://staging.example.com/rest" maxLength={4000}
              value={row.value} onChange={event => updateRow(index, { value: event.target.value })} />
            <button className="icon-button danger-text" type="button" aria-label={`Remove variable ${index + 1}`}
              onClick={() => setRows(current => current.filter((_row, position) => position !== index))}><Trash2 size={16} /></button>
          </div>)}
          <button className="button quiet" type="button" disabled={rows.length >= 301}
            onClick={() => setRows(current => [...current, { key: '', value: '' }])}><Plus size={16} /> Add variable</button>
        </fieldset>
      </>}
      <Notice>{error}</Notice>
      <div className="modal-actions">
        <button className="button ghost" type="button" disabled={busy} onClick={onClose}>Cancel</button>
        <button className={`button ${removing ? 'danger' : 'primary'}`} disabled={busy || (importing && !imported)}>
          {busy && <Spinner />}{removing ? 'Delete environment' : 'Save environment'}
        </button>
      </div>
    </form>
  </Modal>
}

export function PersonalEnvironmentsPage({ environments, refresh }: {
  environments: PersonalEnvironment[]; refresh: () => Promise<void>
}) {
  const [dialog, setDialog] = useState<{ environment?: PersonalEnvironment; importing?: boolean; removing?: boolean } | null>(null)
  const [notice, setNotice] = useState('')
  return <section className="admin-view view-enter">
    <div className="page-heading"><div><div className="eyebrow">PERSONAL SETTINGS</div>
      <h1>My environments</h1><p>Save your own variables, then choose an environment on each shared request.</p></div>
      <div className="heading-actions">
        <button className="button secondary" onClick={() => setDialog({ importing: true })}><Upload size={16} /> Import JSON</button>
        <button className="button primary" onClick={() => setDialog({})}><Plus size={17} /> New environment</button>
      </div></div>
    <Notice success>{notice}</Notice>
    <div className="panel admin-panel">
      <div className="panel-heading"><span><Globe2 size={18} /> Personal environments</span><span className="count-chip">{environments.length}</span></div>
      {environments.length ? <ul className="service-list">{environments.map(environment => {
        const count = Object.keys(environment.variables).length
        return <li key={environment.id}>
          <div><strong>{environment.name}</strong><small className="muted">{count} {count === 1 ? 'variable' : 'variables'}</small></div>
          <button className="icon-button" aria-label={`Edit ${environment.name}`} onClick={() => setDialog({ environment })}><SlidersHorizontal size={16} /></button>
          <button className="icon-button danger-text" aria-label={`Delete ${environment.name}`}
            onClick={() => setDialog({ environment, removing: true })}><Trash2 size={16} /></button>
        </li>
      })}</ul> : <Empty icon={<FlaskConical size={24} />} title="No personal environments">Create one here or import a Postman environment JSON file.</Empty>}
    </div>
    {dialog && <EnvironmentDialog {...dialog} onClose={() => setDialog(null)}
      onSaved={notice => { setDialog(null); setNotice(notice); void refresh() }} />}
  </section>
}
