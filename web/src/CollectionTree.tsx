import { Boxes, ChevronDown, ChevronRight, Ellipsis, FilePlus2, Folder, FolderOpen, FolderPlus, Layers3, Search, Upload, X } from 'lucide-react'
import { useMemo, useState, type DragEvent, type RefObject } from 'react'

import type { Collection, Item, Library } from './api'
import { MethodBadge } from './ui'

export type TreeAction =
  | { type: 'collection'; collection?: Collection }
  | { type: 'new'; collection: string; parent: string | null; kind: Item['kind'] }
  | { type: 'rename' | 'move' | 'delete'; item: Item }
  | { type: 'deleteCollection'; collection: Collection }

export function CollectionTree({ library, selected, open, setOpen, searchRef, readOnly, onSelect, onAction, onImport, onMove }: {
  library: Library; selected: string | null; open: Set<string>; setOpen: (id: string) => void;
  readOnly: boolean;
  searchRef: RefObject<HTMLInputElement | null>; onSelect: (id: string) => void;
  onAction: (action: TreeAction) => void; onImport: () => void;
  onMove: (item: Item, parent: string | null) => void
}) {
  const [query, setQuery] = useState('')
  const [menu, setMenu] = useState<string | null>(null)
  const [dragging, setDragging] = useState<Item | null>(null)
  const [over, setOver] = useState('')
  const grouped = useMemo(() => {
    const index = new Map<string, Item[]>()
    for (const item of library.items) {
      const key = item.parent || item.collection
      const group = index.get(key) ?? []
      group.push(item)
      index.set(key, group)
    }
    return index
  }, [library.items])
  const search = query.trim().toLowerCase()
  const ticketSearch = /^[a-z][a-z0-9_]*-\d+$/.test(search)
  const numberSearch = /^\d+$/.test(search)
  const collectionNames = new Map(library.collections.map(row => [row.id, row.name]))
  const searchResults = search ? library.items.filter(item => {
    if (item.kind !== 'request') return false
    const label = `${item.name} ${item.method} ${collectionNames.get(item.collection)}`.toLowerCase()
    if (ticketSearch || numberSearch) {
      // Guests can only search IDs in public names, never private ticket references.
      const reference = readOnly ? label : item.ticket?.toLowerCase()
      const ids = reference?.match(/\b[a-z][a-z0-9_]*-\d+\b/g)
      if (ticketSearch) return ids?.includes(search)
      if (reference === search || ids?.some(id => id.endsWith(`-${search}`))) return true
    }
    return label.includes(search)
  }) : []

  function action(next: TreeAction) {
    setMenu(null)
    onAction(next)
  }

  function dropEvents(collection: string, parent: string | null) {
    const key = parent || collection
    const canDrop = dragging && dragging.collection === collection && dragging.id !== parent && dragging.parent !== parent
    return {
      onDragOver(event: DragEvent) {
        if (!canDrop) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
        setOver(key)
      },
      onDragLeave(event: DragEvent) {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver('')
      },
      onDrop(event: DragEvent) {
        event.preventDefault()
        if (canDrop) onMove(dragging, parent)
        setOver('')
        setDragging(null)
      },
    }
  }

  function branch(container: string) {
    return (grouped.get(container) ?? []).map(item => {
      const folder = item.kind === 'folder'
      const expanded = open.has(item.id)
      return <li key={item.id}>
        <div className={`tree-line ${selected === item.id ? 'active' : ''} ${over === item.id ? 'drop-target' : ''}`}
          draggable={!readOnly} onDragStart={event => {
            event.dataTransfer.setData('text/plain', item.id)
            event.dataTransfer.effectAllowed = 'move'
            setDragging(item)
          }} onDragEnd={() => { setDragging(null); setOver('') }}
          {...(folder ? dropEvents(item.collection, item.id) : {})}>
          <button className="tree-button" onClick={() => folder ? setOpen(item.id) : onSelect(item.id)}
            aria-expanded={folder ? expanded : undefined} aria-current={selected === item.id ? 'page' : undefined}>
            {folder ? <>{expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              {expanded ? <FolderOpen className="folder-icon" size={16} /> : <Folder className="folder-icon" size={16} />}</>
              : <MethodBadge method={item.method} />}
            <span title={item.name}>{item.name}</span>
          </button>
          {!readOnly && <button className="icon-button tree-options" aria-label={`Actions for ${item.name}`} aria-expanded={menu === item.id}
            onClick={() => setMenu(menu === item.id ? null : item.id)}><Ellipsis size={17} /></button>}
          {!readOnly && menu === item.id && <div className="tree-menu">
            {folder && <>
              <button onClick={() => action({ type: 'new', kind: 'request', collection: item.collection, parent: item.id })}><FilePlus2 size={15} /> Add request</button>
              <button onClick={() => action({ type: 'new', kind: 'folder', collection: item.collection, parent: item.id })}><FolderPlus size={15} /> Add folder</button>
            </>}
            <button onClick={() => action({ type: 'rename', item })}>Rename</button>
            <button onClick={() => action({ type: 'move', item })}>Move to…</button>
            <button className="danger-text" onClick={() => action({ type: 'delete', item })}>Delete</button>
          </div>}
        </div>
        {folder && expanded && <ul className="tree-branch">{branch(item.id)}</ul>}
      </li>
    })
  }

  return <section className="collection-panel" aria-label="Collections"
    onKeyDown={event => { if (event.key === 'Escape') setMenu(null) }}
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setMenu(null) }}>
    <div className="search"><Search size={16} /><input ref={searchRef}
      aria-label="Search requests by name, method, collection or ticket ID"
      placeholder="Find endpoint by ticket ID" value={query}
      onChange={event => setQuery(event.target.value)} onKeyDown={event => { if (event.key === 'Escape') setQuery('') }} />
      {query ? <button className="icon-button" aria-label="Clear search" onClick={() => { setQuery(''); searchRef.current?.focus() }}>
        <X size={15} /></button> : <kbd>⌘ K</kbd>}
    </div>
    <div className="sidebar-caption"><span aria-live="polite">{search
      ? `${searchResults.length} RESULT${searchResults.length === 1 ? '' : 'S'}` : 'COLLECTIONS'}</span>{!readOnly && <div>
      <button className="icon-button" aria-label="Import Postman collection" title="Import Postman collection" onClick={onImport}><Upload size={16} /></button>
      <button className="icon-button" aria-label="New collection" title="New collection" onClick={() => onAction({ type: 'collection' })}><FolderPlus size={17} /></button>
    </div>}</div>
    {search ? <ul className="tree-root">{searchResults.length ? searchResults.map(item =>
      <li key={item.id}><button className="tree-button search-result" aria-current={selected === item.id ? 'page' : undefined}
        onClick={() => { onSelect(item.id); if (!ticketSearch && !numberSearch) setQuery('') }}>
        <MethodBadge method={item.method} /><span>{item.name}<small>{collectionNames.get(item.collection)}</small></span></button></li>
    ) : <li className="tree-empty">No matching requests.</li>}</ul> : <ul className="tree-root">
      {library.collections.map(collection => {
        const expanded = open.has(collection.id)
        return <li key={collection.id}>
          <div className={`tree-line collection-line ${over === collection.id ? 'drop-target' : ''}`}
            {...dropEvents(collection.id, null)}>
            <button className="tree-button" aria-expanded={expanded} onClick={() => setOpen(collection.id)}>
              {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <Layers3 size={16} className="collection-icon" /><span title={collection.name}>{collection.name}</span>
            </button>
            {!readOnly && <button className="icon-button tree-options" aria-label={`Actions for ${collection.name}`} aria-expanded={menu === collection.id}
              onClick={() => setMenu(menu === collection.id ? null : collection.id)}><Ellipsis size={17} /></button>}
            {!readOnly && menu === collection.id && <div className="tree-menu">
              <button onClick={() => action({ type: 'new', kind: 'request', collection: collection.id, parent: null })}><FilePlus2 size={15} /> Add request</button>
              <button onClick={() => action({ type: 'new', kind: 'folder', collection: collection.id, parent: null })}><FolderPlus size={15} /> Add folder</button>
              <button onClick={() => action({ type: 'collection', collection })}>Collection settings</button>
              <button className="danger-text" onClick={() => action({ type: 'deleteCollection', collection })}>Delete collection</button>
            </div>}
          </div>
          {expanded && <ul className="tree-branch">{grouped.has(collection.id) ? branch(collection.id)
            : <li className="tree-empty">No requests yet.</li>}</ul>}
        </li>
      })}
      {!library.collections.length && <li className="tree-placeholder"><Boxes size={19} />
        {readOnly ? 'No collections yet.' : 'Collections you create or import will appear here.'}</li>}
    </ul>}
  </section>
}
