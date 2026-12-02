import { ArrowRight, FileJson, FilePlus2, Folder, FolderOpen, Upload } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'

import { api, blankDefinition, message, parseVariables, type Collection, type ImportNode, type ImportPreview, type Item, type Library, type RequestItem } from './api'
import type { TreeAction } from './CollectionTree'
import { MethodBadge, Modal, Notice, Spinner } from './ui'

export function TreeDialog({ action, library, standalone = false, onClose, onChange }: {
  action: TreeAction; library: Library; standalone?: boolean; onClose: () => void;
  onChange: (notice: string, collection: string, parent?: string | null, item?: RequestItem) => void
}) {
  const collection = 'collection' in action && typeof action.collection === 'object' ? action.collection : undefined
  const item = 'item' in action ? action.item : undefined
  const collectionId = action.type === 'new' ? action.collection : item?.collection || collection?.id || ''
  const [name, setName] = useState(collection?.name ?? (action.type === 'rename' ? item?.name : '') ?? '')
  const [details, setDetails] = useState(collection?.description ?? '')
  const [vars, setVars] = useState(JSON.stringify(collection?.variables ?? {}, null, 2))
  const [parent, setParent] = useState((action.type === 'new' ? action.parent : item?.parent) ?? '')
  const [selectedCollection, setSelectedCollection] = useState(collectionId)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const deleting = action.type === 'delete' || action.type === 'deleteCollection'
  const title = action.type === 'collection' ? (collection ? 'Collection settings' : 'New collection')
    : action.type === 'new' ? (action.kind === 'folder' ? 'New folder' : 'New request')
    : action.type === 'move' ? 'Move item' : action.type === 'rename' ? 'Rename item' : 'Delete permanently'
  const nested = new Map(library.items.map(row => [row.id, row]))
  function folderPath(folder: Item): string {
    const ancestor = folder.parent ? nested.get(folder.parent) : undefined
    return ancestor ? `${folderPath(ancestor)} / ${folder.name}` : folder.name
  }
  function canMoveTo(folder: Item): boolean {
    if (!item) return true
    if (folder.id === item.id) return false
    const ancestor = folder.parent ? nested.get(folder.parent) : undefined
    return !ancestor || canMoveTo(ancestor)
  }
  const folders = library.items.filter(row => row.collection === selectedCollection && row.kind === 'folder' && canMoveTo(row))
    .map(row => ({ id: row.id, path: folderPath(row) })).sort((a, b) => a.path.localeCompare(b.path))
  const targetName = item?.name ?? collection?.name

  async function submit(event: FormEvent) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (action.type === 'collection') {
        const path = collection ? `collections/${collection.id}` : 'collections'
        const saved = await api<Collection>(path, collection ? 'PATCH' : 'POST', {
          name, description: details, variables: parseVariables(vars), updated_at: collection?.updated_at,
        })
        onChange(collection ? 'Collection updated.' : 'Collection created.', saved.id)
      } else if (action.type === 'new') {
        const made = await api<RequestItem>('items', 'POST', {
          name, parent: parent || null, collection: selectedCollection, kind: action.kind,
          definition: blankDefinition(),
        })
        onChange(action.kind === 'request' ? 'Request created.' : 'Folder created.', made.collection,
          action.kind === 'folder' ? made.id : made.parent, made.kind === 'request' ? made : undefined)
      } else if (action.type === 'deleteCollection') {
        await api(`collections/${action.collection.id}`, 'DELETE', { confirm: name })
        onChange('Collection deleted.', action.collection.id)
      } else if ('item' in action) {
        const payload = action.type === 'move' ? { parent: parent || null } : deleting ? { confirm: name } : { name }
        const saved = await api<RequestItem>(`items/${action.item.id}`, deleting ? 'DELETE' : 'PATCH',
          { ...payload, revision: action.item.revision })
        onChange(action.type === 'move' ? 'Item moved.' : deleting ? 'Item deleted.' : 'Item renamed.',
          action.item.collection, action.type === 'move' ? saved.parent : undefined, deleting ? undefined : saved)
      }
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }

  return <Modal title={title} subtitle={deleting ? `This will remove “${targetName}” and anything inside it from the shared workspace.` : undefined}
    onClose={onClose} busy={busy}>
    <form className="modal-form" onSubmit={submit}>
      {action.type !== 'move' && <label>{deleting ? `Type “${targetName}” to confirm` : action.type === 'collection' ? 'Collection name' : 'Name'}
        <input autoFocus value={name} onChange={event => setName(event.target.value)} maxLength={150} required
          placeholder={action.type === 'new' && action.kind === 'request' ? 'e.g. List products' : undefined} /></label>}
      {action.type === 'new' && standalone && <label>Collection<select value={selectedCollection} required onChange={event => {
        setSelectedCollection(event.target.value); setParent('')
      }}><option value="">Choose a collection</option>
        {library.collections.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>}
      {(action.type === 'move' || action.type === 'new') && <label>Parent folder<select value={parent}
        onChange={event => setParent(event.target.value)}><option value="">Collection root</option>
        {folders.map(row => <option key={row.id} value={row.id}>{row.path}</option>)}</select></label>}
      {action.type === 'collection' && <>
        <label>Description<textarea value={details} rows={2} maxLength={3000} onChange={event => setDetails(event.target.value)} /></label>
        <label>Collection variables <textarea className="mono" value={vars} rows={4} onChange={event => setVars(event.target.value)} spellCheck={false} />
          <small>Non-secret values only. Use {'{{variable}}'} in requests.</small></label>
      </>}
      <Notice>{error}</Notice>
      <div className="modal-actions"><button type="button" className="button ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button className={`button ${deleting ? 'danger' : 'primary'}`} disabled={busy || (deleting && name !== targetName)}>
          {busy && <Spinner />}{deleting ? 'Delete permanently' : action.type === 'move' ? 'Move item' :
            action.type === 'new' ? `Create ${action.kind}` : collection || item ? 'Save changes' : 'Create collection'}
        </button></div>
    </form>
  </Modal>
}

function ImportBranch({ nodes }: { nodes: ImportNode[] }) {
  return <ul className="preview-tree">{nodes.map((node, index) => <li key={index}>
    {node.kind === 'folder' ? <details><summary><FolderOpen size={15} />{node.name}</summary>
      <ImportBranch nodes={node.children ?? []} /></details>
      : <span><MethodBadge method={node.method} />{node.name}</span>}
  </li>)}</ul>
}

export function ImportDialog({ onClose, onImported }: {
  onClose: () => void; onImported: (collection: Collection) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ImportPreview | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function upload(selected: File, commit: boolean) {
    setError('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('file', selected)
      form.append('commit', String(commit))
      const result = await api<ImportPreview & { collection: Collection }>('import', 'POST', form)
      if (commit) onImported(result.collection)
      else setPreview(result)
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }

  function select(selected: File) {
    setFile(selected)
    setPreview(null)
    void upload(selected, false)
  }

  return <Modal title="Import from Postman" subtitle="Add a collection JSON export with its folders and requests." onClose={onClose} busy={busy} wide>
    <div className="modal-form">
      <input ref={input} type="file" accept=".json,application/json" className="visually-hidden" aria-label="Postman collection file"
        tabIndex={-1} disabled={busy} onChange={event => {
          const selected = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          if (selected) select(selected)
        }} />
      <button className="dropzone" disabled={busy} onClick={() => input.current?.click()}
        onDragOver={event => event.preventDefault()} onDrop={event => {
          event.preventDefault()
          const selected = event.dataTransfer.files[0]
          if (selected && !busy) select(selected)
        }}>
        <span className="empty-icon">{busy ? <Spinner /> : <FileJson size={22} />}</span>
        <strong>{file?.name || 'Choose or drop a collection'}</strong>
        <small>{busy ? 'Reading collection…' : 'Postman Collection v2.1 / v2.0 · up to 24 MiB'}</small>
      </button>
      {preview && <div className="import-preview">
        <div className="preview-stats"><strong>{preview.name}</strong><span><Folder size={14} /> {preview.counts.folders ?? 0} {preview.counts.folders === 1 ? 'folder' : 'folders'}</span>
          <span><FilePlus2 size={14} /> {preview.counts.requests ?? 0} {preview.counts.requests === 1 ? 'request' : 'requests'}</span></div>
        {Object.entries(preview.warnings).length > 0 && <div className="import-warnings">
          {Object.entries(preview.warnings).map(([warning, count]) => <div key={warning}>{warning} <strong>{count}</strong></div>)}
        </div>}
        <div className="preview-list"><ImportBranch nodes={preview.tree} /></div>
        <p className="muted">Review imported data for private values. After importing, select your environment on each request.</p>
      </div>}
      <Notice>{error}</Notice>
      <div className="modal-actions"><button className="button ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="button primary" disabled={!preview || busy} onClick={() => file && upload(file, true)}>
          {busy ? <Spinner /> : <Upload size={16} />} Import collection <ArrowRight size={15} />
        </button></div>
    </div>
  </Modal>
}
