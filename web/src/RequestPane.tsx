import { ArrowRight, Braces, Check, ChevronRight, Clipboard, Code2, CornerDownLeft, FileText, GitBranch, Globe2, KeyRound, List, LockKeyhole, Play, Plus, Save, Terminal, Trash2, Workflow, X } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'

import { ApiError, api, message, methods, type CurlPreview, type Definition, type PersonalEnvironment, type RequestItem, type Row, type RunPreview, type RunResult, type Variables } from './api'
import { Empty, MethodBadge, Modal, Notice, Spinner } from './ui'

function PairEditor({ rows, onChange, name, valueName = 'Value' }: {
  rows: Row[]; onChange?: (rows: Row[]) => void; name: string; valueName?: string
}) {
  function update(index: number, patch: Partial<Row>) {
    onChange?.(rows.map((row, position) => position === index ? { ...row, ...patch } : row))
  }
  return <div className="pair-editor">
    {rows.length > 0 && <div className="pair-labels"><span /><span>{name}</span><span>{valueName}</span><span /></div>}
    {rows.map((row, index) => <div className="pair-row" key={index}>
      <input type="checkbox" aria-label={`Enable row ${index + 1}`} checked={row.enabled} disabled={!onChange}
        onChange={event => update(index, { enabled: event.target.checked })} />
      <input aria-label={`${name} ${index + 1}`} placeholder={name} value={row.key} readOnly={!onChange}
        onChange={event => update(index, { key: event.target.value })} />
      <input aria-label={`${valueName} ${index + 1}`} placeholder={valueName} value={row.value} readOnly={!onChange}
        onChange={event => update(index, { value: event.target.value })} />
      {onChange && <button type="button" className="icon-button" aria-label={`Remove row ${index + 1}`}
        onClick={() => onChange(rows.filter((_row, position) => position !== index))}><X size={16} /></button>}
    </div>)}
    {onChange && <button className="button quiet" type="button" onClick={() => onChange([...rows, { key: '', value: '', enabled: true }])}
      disabled={rows.length >= 150}><Plus size={16} /> Add row</button>}
  </div>
}

const responseTokens = /("(?:\\.|[^"\\])*"\s*:)|("(?:\\.|[^"\\])*")|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[Ee][+-]?\d+)?)/g

function HighlightedJson({ source }: { source: string }) {
  const tokens = []
  let cursor = 0
  for (const match of source.matchAll(responseTokens)) {
    const index = match.index!
    tokens.push(source.slice(cursor, index))
    const type = match[1] ? 'key' : match[2] ? 'string' : match[3] ? 'literal' : 'number'
    tokens.push(<span key={index} className={`syntax-${type}`}>{match[0]}</span>)
    cursor = index + match[0].length
  }
  return <>{tokens}{source.slice(cursor)}</>
}

function ResponsePanel({ result, waiting, onCancel }: { result: RunResult | null; waiting: boolean; onCancel: () => void }) {
  const [view, setView] = useState<'body' | 'headers'>('body')
  const [copied, setCopied] = useState(false)
  const pretty = useMemo(() => {
    if (!result?.body) return null
    try { return JSON.stringify(JSON.parse(result.body), null, 2) } catch { return null }
  }, [result])
  const tone = !result ? '' : result.status < 300 ? 'good' : result.status < 400 ? 'warn' : 'bad'
  return <section className="panel response-panel" aria-label="Response">
    <div className="panel-heading"><span><Terminal size={18} /> Response</span>
      {result && <span className={`status-badge ${tone}`}>{result.status} {result.reason}</span>}</div>
    {waiting ? <div className="empty response-empty"><div className="empty-icon"><Spinner /></div>
      <h3>Waiting for the API</h3><p>The response will show here as soon as it arrives.</p>
      <button className="button quiet" onClick={onCancel}>Stop waiting</button>
    </div> : result ? <div className="response-content" key={`${result.elapsed_ms}-${result.status}`}>
      <div className="tabs response-tabs">
        <button className={view === 'body' ? 'selected' : ''} onClick={() => setView('body')}>Body</button>
        <button className={view === 'headers' ? 'selected' : ''} onClick={() => setView('headers')}>Headers <small>{result.headers.length}</small></button>
        <button className="icon-button copy-response" aria-label="Copy response body" title="Copy response body"
          onClick={async () => {
            try { await navigator.clipboard.writeText(pretty ?? result.body); setCopied(true) } catch { setCopied(false) }
          }}>{copied ? <Check size={16} /> : <Clipboard size={16} />}</button>
      </div>
      {view === 'body' ? <pre className="response-code">{pretty !== null && pretty.length < 40000
        ? <HighlightedJson source={pretty} /> : pretty ?? (result.body || 'No response body.')}</pre>
        : <dl className="header-list">{result.headers.map(([key, value], index) =>
          <div key={index}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
      <div className="response-meta"><span>{pretty === null ? 'TEXT' : 'JSON'}</span><span>{result.elapsed_ms} ms</span>
        <span>{result.size > 1023 ? `${(result.size / 1024).toFixed(1)} KiB` : `${result.size} B`}</span>
        {result.truncated && <span>TRUNCATED</span>}</div>
      <Notice>{result.notice}</Notice>
    </div> : <Empty icon={<Braces size={26} />} title="No response yet">Send a request to see the status, timing, headers, and response body.</Empty>}
  </section>
}

export function MfaDialog({ onClose, onVerified }: { onClose: () => void; onVerified: () => void }) {
  const [configured, setConfigured] = useState<boolean | null>(null)
  const [url, setUrl] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api<{ configured: boolean }>('mfa', 'GET', undefined, controller.signal).then(value => setConfigured(value.configured))
      .catch(error => { if (!controller.signal.aborted) setError(message(error)) })
    return () => controller.abort()
  }, [])
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (!configured && !url) {
        const result = await api<{ url: string }>('mfa', 'POST', { action: 'setup', password })
        setUrl(result.url); setPassword('')
      } else {
        await api('mfa', 'POST', { action: configured ? 'verify' : 'confirm', token: code })
        onVerified()
      }
    } catch (error) { setError(message(error)) } finally { setBusy(false) }
  }
  return <Modal title={configured ? 'Verify your authenticator' : 'Admin authenticator'} onClose={onClose} busy={busy}
    subtitle="An authenticator code unlocks Production for five minutes.">
    <form className="modal-form" onSubmit={submit}>
      {configured === null ? <div className="inline-loading"><Spinner /> Loading security settings…</div>
        : !configured && !url ? <label>Current password<input value={password} onChange={event => setPassword(event.target.value)}
          type="password" autoComplete="current-password" required /></label> : <>
          {url && <div className="mfa-setup"><QRCodeSVG value={url} size={150} marginSize={2} /><p>Scan with your authenticator app.</p>
            <details><summary>Enter the secret manually</summary><code>{new URL(url).searchParams.get('secret')}</code></details></div>}
          <label>Six-digit code<input value={code} onChange={event => setCode(event.target.value)} inputMode="numeric"
            autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required /></label>
        </>}
      <Notice>{error}</Notice>
      <div className="modal-actions"><button type="button" className="button ghost" onClick={onClose} disabled={busy}>Cancel</button>
        <button className="button primary" disabled={busy || configured === null}>
          {busy ? <Spinner /> : <KeyRound size={16} />}{configured || url ? 'Verify code' : 'Set up authenticator'}</button></div>
    </form>
  </Modal>
}

function ProductionDialog({ preview, onClose, onSend }: { preview: RunPreview; onClose: () => void; onSend: () => void }) {
  return <Modal title="Send to Production?" subtitle="This is a live environment. Review the resolved request before sending." onClose={onClose} wide>
    <div className="modal-form">
      <div className="resolved-url"><MethodBadge method={preview.method} /><code>{preview.url}</code></div>
      {(preview.headers.length > 0 || preview.credential_headers.length > 0) && <dl className="header-list">
        {preview.headers.map(([key, value], index) => <div key={index}><dt>{key}</dt><dd>{value}</dd></div>)}
        {preview.credential_headers.map(key => <div key={key}><dt>{key}</dt><dd>Configured credential</dd></div>)}
      </dl>}
      {preview.body && <pre className="response-code confirmation-code">{preview.body}</pre>}
      <div className="modal-actions"><button className="button ghost" onClick={onClose}>Cancel</button>
        <button className="button danger" onClick={onSend}><ArrowRight size={17} /> Send to Production</button></div>
    </div>
  </Modal>
}

function CurlDialog({ preview, onClose }: { preview: CurlPreview; onClose: () => void }) {
  const field = useRef<HTMLTextAreaElement>(null)
  const [copied, setCopied] = useState(false)
  const [manual, setManual] = useState(false)
  async function copy() {
    try {
      await navigator.clipboard.writeText(preview.command)
      setCopied(true)
      setManual(false)
    } catch {
      field.current?.focus()
      field.current?.select()
      setManual(true)
    }
  }
  return <Modal title="Request as cURL" subtitle="This command uses the current draft and selected environment." onClose={onClose} wide>
    <div className="modal-form">
      <textarea className="curl-command mono" aria-label="cURL command" readOnly ref={field} value={preview.command} spellCheck={false} />
      {preview.omits_credentials && <p className="muted">Server-managed credentials are omitted. Authenticate with your own approved credentials if needed.</p>}
      <Notice>{manual && 'The command is selected. Press Ctrl+C or Cmd+C to copy it.'}</Notice>
      <div className="modal-actions"><button className="button ghost" onClick={onClose}>Done</button>
        <button className="button primary" onClick={copy}>{copied ? <Check size={16} /> : <Clipboard size={16} />}
          {copied ? 'Copied' : 'Copy cURL'}</button></div>
    </div>
  </Modal>
}

const tabLabels = { params: 'Params', headers: 'Headers', body: 'Body', details: 'Details' } as const
const variablePattern = /{{\s*([A-Za-z_][A-Za-z0-9_.-]{0,79})\s*}}/g
const noVariables: Variables = {}

function RequestUrl({ path, variables, onChange }: {
  path: string; variables: ReadonlyMap<string, string>; onChange?: (path: string) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const highlight = useRef<HTMLDivElement>(null)
  const matches = [...path.matchAll(variablePattern)]
  function syncScroll() {
    if (highlight.current && input.current) highlight.current.scrollLeft = input.current.scrollLeft
  }
  useLayoutEffect(syncScroll, [path])

  return <div className="request-url">
    {matches.length > 0 && <div ref={highlight} className="request-url-highlight mono" aria-hidden="true">
      {matches.map((match, index) => {
        const previous = matches[index - 1]
        const start = previous ? previous.index + previous[0].length : 0
        return <Fragment key={match.index}>{path.slice(start, match.index)}
          <mark className={variables.get(match[1]) ? 'url-variable' : 'url-variable missing'}>{match[0]}</mark>
          {index === matches.length - 1 && path.slice(match.index + match[0].length)}
        </Fragment>
      })}
    </div>}
    <input ref={input} className={`request-path mono ${matches.length ? 'has-variables' : ''}`}
      aria-label="Request path" placeholder="/api/products or {{baseUrl}}/api/products"
      value={path} maxLength={8000} spellCheck={false} readOnly={!onChange} onScroll={syncScroll}
      onChange={event => onChange?.(event.target.value)} />
  </div>
}

interface EditorProps {
  item: RequestItem; draft: Definition; collection: string; collectionVariables?: Variables; dirty: boolean; saving: boolean;
  onEdit: (draft: Definition) => void; onSave: () => void; onDelete: () => void
}

export function RequestEditor({ userId, environments, onManageEnvironments, ...editor }: EditorProps & {
  userId?: number; environments: PersonalEnvironment[]; onManageEnvironments: () => void
}) {
  const guest = userId === undefined
  const storageKey = `elryan:environment:${userId ?? 'guest'}:${editor.item.id}`
  const [selected, setSelected] = useState(() => {
    try {
      const stored = localStorage.getItem(storageKey) ?? ''
      return stored === 'staging' || stored === 'production' ? '' : stored
    } catch { return '' }
  })
  const profile = environments.find(profile => profile.id === selected)
  function change(value: string) {
    setSelected(value)
    try { localStorage.setItem(storageKey, value) } catch { /* The selection still works in this tab. */ }
  }
  const selector = <label><Globe2 size={15} /><span>Environment</span>
    <select aria-label="Request environment" value={profile?.id ?? ''} onChange={event => change(event.target.value)}>
      <option value="">{guest ? 'Choose a shared environment' : 'Choose an environment'}</option>
      {environments.map(profile => <option key={profile.id} value={profile.id}>{profile.name}</option>)}
    </select>
  </label>
  return <RequestPane {...editor} key={profile?.id} profile={profile} selector={selector} guest={guest} onManageEnvironments={onManageEnvironments} />
}

function RequestPane({ item, draft, collection, collectionVariables = noVariables, profile, selector, guest, dirty, saving,
  onEdit, onSave, onDelete, onManageEnvironments }: EditorProps & {
  profile?: PersonalEnvironment; selector: ReactNode; guest: boolean; onManageEnvironments: () => void;
}) {
  const [tab, setTab] = useState<keyof typeof tabLabels>('params')
  const [result, setResult] = useState<RunResult | null>(null)
  const [waiting, setWaiting] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<RunPreview | null>(null)
  const [curl, setCurl] = useState<CurlPreview | null>(null)
  const [curlLoading, setCurlLoading] = useState(false)
  const [mfa, setMfa] = useState<'send' | 'curl' | null>(null)
  const [mappedPath, setMappedPath] = useState('')
  const active = useRef<AbortController | null>(null)
  const { path, method, body } = draft
  const absoluteUrl = /^https?:\/\//i.test(path)
  const variables = new Map(Object.entries({ ...collectionVariables, ...profile?.variables }))
  if (!variables.has('baseUrl')) {
    const alias = [...variables].find(([key]) => ['baseurl', 'apibaseurl'].includes(key.toLowerCase().replace(/[_-]/g, '')))
    if (alias) variables.set('baseUrl', alias[1])
  }
  const referencedKeys = new Set([...path.matchAll(variablePattern)].map(match => match[1]))
  const update = (patch: Partial<Definition>) => onEdit({ ...draft, ...patch })
  const canPrepare = !!profile && !!path.trim()
  const canRun = !guest || ((method === 'GET' || method === 'HEAD') && body.mode === 'none' && !!path.trim())
  const payload = {
    definition: draft, collection: item.collection,
    personal_environment: profile?.id,
  }
  useEffect(() => () => active.current?.abort(), [])

  async function sendRequest(confirmation?: string) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setWaiting(true)
    setResult(null)
    setError('')
    setPreview(null)
    try {
      const runPayload = guest ? { item: item.id, revision: item.revision, personal_environment: profile?.id }
        : { ...payload, confirmation, review_if_production: true }
      const response = await api<RunResult | (RunPreview & { review_required: true })>(
        'run', 'POST', runPayload, controller.signal,
      )
      if ('review_required' in response) setPreview(response)
      else setResult(response)
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof ApiError && error.status === 428) setMfa('send')
      else setError(message(error))
    } finally {
      if (active.current === controller) {
        active.current = null
        setWaiting(false)
      }
    }
  }

  async function showCurl() {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setCurlLoading(true)
    setError('')
    try {
      setCurl(await api<CurlPreview>('run/curl', 'POST', payload, controller.signal))
    } catch (error) {
      if (controller.signal.aborted) return
      if (error instanceof ApiError && error.status === 428) setMfa('curl')
      else setError(message(error))
    } finally {
      if (active.current === controller) {
        active.current = null
        setCurlLoading(false)
      }
    }
  }

  function stopWaiting() {
    active.current?.abort()
    active.current = null
    setWaiting(false)
    setError('Stopped waiting. A request already received by the service may still finish.')
  }

  function openMapping() {
    const value = path.replace(/^https?:\/\//i, '')
    const slash = value.indexOf('/')
    setMappedPath(slash === -1 ? '/' : value.slice(slash))
  }

  return <div className="editor-view view-enter" onKeyDown={event => {
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && !mfa && !preview && !mappedPath && !curl &&
      !waiting && !curlLoading && canRun && canPrepare) { event.preventDefault(); void sendRequest() }
  }}>
    <div className="page-heading editor-heading">
      <div><div className="breadcrumb"><span>Collections</span><ChevronRight size={13} /><span>{collection}</span></div>
      <h1>{item.name}</h1><p>{draft.ticket ? <>Ticket: <span className="ticket-label">{draft.ticket}</span></>
        : !guest ? 'Build, run, and share this request with your team.'
          : canRun ? 'Run this saved request in a shared Staging environment.'
            : 'Guests can only run saved GET and HEAD requests without a body.'}</p></div>
      {!guest && <div className="heading-actions">
        {dirty && <span className="unsaved"><i /> Unsaved</span>}
        <button className="button secondary" disabled={!dirty || saving} onClick={onSave}>{saving ? <Spinner /> : <Save size={17} />} Save</button>
        <button className="button secondary delete-request" title="Delete request" aria-label="Delete request" onClick={onDelete}><Trash2 size={16} /></button>
      </div>}
    </div>
    <div className="request-bar">
      <div className="request-bar-top">
        <select aria-label="HTTP method" className={`method-select method-${method.toLowerCase()}`} value={method} disabled={guest}
          onChange={event => update({ method: event.target.value as Definition['method'] })}>
          {methods.map(value => <option key={value}>{value}</option>)}
        </select>
        <RequestUrl path={path} variables={variables} onChange={guest ? undefined : path => { update({ path }); setError('') }} />
        {canRun && <button className="button primary send-button" disabled={waiting || curlLoading || !canPrepare}
          onClick={() => sendRequest()} title="Send (Ctrl or Cmd + Enter)">
          {waiting ? <Spinner /> : <Play size={17} />} Send request <CornerDownLeft className="send-shortcut" size={14} />
        </button>}
      </div>
      <div className="request-target">
        {selector}
        {!guest && <>
          {absoluteUrl && <button className="text-button" onClick={openMapping}>Use environment URL <ArrowRight size={14} /></button>}
          <button className="text-button" onClick={onManageEnvironments}>Manage environments</button>
          <button className="button secondary curl-button" disabled={!canPrepare || waiting || curlLoading} onClick={showCurl}>
            {curlLoading ? <Spinner /> : <Code2 size={16} />} View cURL</button>
        </>}
      </div>
      {(!guest || referencedKeys.size > 0) && <div className="request-url-preview">
        {referencedKeys.size === 0 ? <p>Use any variable from your selected environment with <code>{'{{variableName}}'}</code>.</p> : <>
          <span>URL variables</span>
          <dl className="request-url-values" aria-label="URL variables">
            {[...referencedKeys].map(key => {
              const value = variables.get(key)
              return <div key={key}>
                <dt><code className={`url-variable ${value ? '' : 'missing'}`}>{`{{${key}}}`}</code></dt>
                <dd>{value ? <code>{value}</code> :
                   value === '' ? 'Empty value' : profile ? `Not set for ${profile.name}${guest ? '' : ' or this collection'}` : 'Choose an environment'}</dd>
              </div>
            })}
          </dl>
        </>}
      </div>}
    </div>
    <Notice>{error}</Notice>
    <div className="request-columns">
      <section className="panel request-panel" aria-label="Request settings">
        <div className="panel-heading"><span><Workflow size={18} /> Request</span></div>
        <div className="tabs">
          {Object.entries(tabLabels).map(([key, label]) => <button key={key} className={tab === key ? 'selected' : ''}
            onClick={() => setTab(key as keyof typeof tabLabels)}>{label}{(key === 'params' || key === 'headers') && draft[key].length > 0
              && <small>{draft[key].length}</small>}</button>)}
        </div>
        <div className="request-settings">
          {tab === 'params' && <><p className="field-intro"><List size={15} /> Query parameters are added to the request URL.</p>
            <PairEditor rows={draft.params} onChange={guest ? undefined : params => update({ params })} name="Parameter" /></>}
          {tab === 'headers' && <><p className="field-intro"><LockKeyhole size={15} />
            {guest ? 'Guest requests run without server-managed credentials.' : 'Service credentials are applied on the server.'}</p>
            <PairEditor rows={draft.headers} onChange={guest ? undefined : headers => update({ headers })} name="Header" /></>}
          {tab === 'body' && <div className="body-settings"><label><Code2 size={16} /> Body type
            <select aria-label="Body type" value={body.mode} disabled={guest}
              onChange={event => update({ body: { ...body, mode: event.target.value as typeof body.mode } })}>
              <option value="none">None</option><option value="json">JSON</option><option value="raw">Raw text</option><option value="urlencoded">URL-encoded form</option>
            </select></label>
            {body.mode === 'none' ? <p className="muted">This request has no body.</p>
              : guest ? <p className="muted">Saved body contents are available to signed-in team members.</p>
              : body.mode === 'urlencoded' ? <PairEditor rows={body.fields} name="Field" onChange={fields => update({ body: { ...body, fields } })} />
              : <textarea className="body-input mono" aria-label="Request body" spellCheck={false} value={body.raw}
                placeholder={body.mode === 'json' ? '{\n  "name": "Example"\n}' : 'Enter the raw request body'}
                onChange={event => update({ body: { ...body, raw: event.target.value } })} />}
          </div>}
          {tab === 'details' && (guest ? <div className="request-details">
            <label><span><GitBranch size={16} /> Ticket ID</span>
              <input readOnly value={draft.ticket} placeholder="No ticket ID" /></label>
            <p className="field-intro">Notes are available to signed-in team members.</p>
          </div>
            : <div className="request-details">
              <label><span><GitBranch size={16} /> Ticket reference</span><input value={draft.ticket} maxLength={400}
                placeholder="e.g. API-248 or a ticket URL" onChange={event => update({ ticket: event.target.value })} /></label>
              <label><span><FileText size={16} /> Notes</span><textarea rows={5} value={draft.notes} maxLength={3000}
                placeholder="What does this request do?" onChange={event => update({ notes: event.target.value })} /></label>
            </div>)}
        </div>
      </section>
      <ResponsePanel result={result} waiting={waiting} onCancel={stopWaiting} />
    </div>
    {mappedPath && <Modal title="Use environment URL" subtitle="Use a relative path to append it to the selected environment’s baseUrl." onClose={() => setMappedPath('')}>
      <form className="modal-form" onSubmit={event => { event.preventDefault(); update({ path: mappedPath }); setMappedPath('') }}>
        <label>Imported URL<code className="display-code">{path}</code></label>
        <label>Relative path<input className="mono" value={mappedPath} pattern="/[^/].*|/" required
          onChange={event => setMappedPath(event.target.value || '/')} /></label>
        <div className="modal-actions"><button className="button ghost" type="button" onClick={() => setMappedPath('')}>Cancel</button>
          <button className="button primary">Use path</button></div>
      </form>
    </Modal>}
    {curl && <CurlDialog preview={curl} onClose={() => setCurl(null)} />}
    {mfa && <MfaDialog onClose={() => setMfa(null)} onVerified={() => {
      setMfa(null)
      if (mfa === 'curl') void showCurl()
      else void sendRequest()
    }} />}
    {preview && <ProductionDialog preview={preview} onClose={() => setPreview(null)} onSend={() => sendRequest(preview.confirmation)} />}
  </div>
}
