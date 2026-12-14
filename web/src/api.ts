export type Role = 'admin' | 'editor'
export type Theme = 'light' | 'dark'
export type Tab = 'workspace' | 'users' | 'environments' | 'activity'
export const methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'] as const
export type Method = typeof methods[number]

export interface User {
  id: number
  username: string
  name: string
  first_name: string
  active: boolean
  pending: boolean
  role: Role
}
export interface Session { user: User | null; guest: boolean; theme: Theme; production_enabled: boolean }
export interface Row { key: string; value: string; enabled: boolean }
export type Variables = Record<string, string>
export interface Definition {
  method: Method
  path: string
  service: string
  params: Row[]
  headers: Row[]
  body: { mode: 'none' | 'json' | 'raw' | 'urlencoded'; raw: string; fields: Row[] }
  ticket: string
  notes: string
}
export interface Collection {
  id: string
  name: string
  description: string
  variables: Variables
  updated_at: string
}
export interface Item {
  id: string
  collection: string
  parent: string | null
  kind: 'folder' | 'request'
  name: string
  method: Method | ''
  ticket?: string
  revision: string
  position: number
  updated_at: string
}
export interface RequestItem extends Item { definition: Definition }
export interface Library { collections: Collection[]; items: Item[] }
export interface PersonalEnvironment {
  id: string
  name: string
  variables: Variables
  shared_base: string
  owned: boolean
}
export interface EnvironmentImport {
  name: string
  variables: Variables
  skipped: number
}
export interface CurlPreview { command: string; omits_credentials: boolean }
export interface ImportNode { name: string; kind: 'folder' | 'request'; method?: Method; children?: ImportNode[] }
export interface ImportPreview {
  name: string
  counts: { requests?: number; folders?: number }
  warnings: Record<string, number>
  tree: ImportNode[]
}
export interface RunResult {
  status: number
  reason: string
  elapsed_ms: number
  size: number
  headers: [string, string][]
  body: string
  truncated: boolean
  notice: string
}
export interface RunPreview {
  confirmation: string
  method: Method
  url: string
  headers: [string, string][]
  body: string
  credential_headers: string[]
}
export interface AuditEvent {
  id: number
  actor: string
  action: string
  detail: Record<string, string | number | boolean>
  created_at: string
}

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' })
  if (method !== 'GET') {
    const token = document.cookie.split('; ').find(cookie => cookie.startsWith('elryan_csrf='))?.split('=')[1]
    if (token) headers.set('X-CSRFToken', decodeURIComponent(token))
    if (!(body instanceof FormData)) headers.set('Content-Type', 'application/json')
  }
  let response: Response
  try {
    response = await fetch(`/api/${path}/`, {
      method, headers, credentials: 'same-origin', signal,
      body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError('Could not reach Elryan API Hub. Check your connection and try again.', 0)
  }
  const value = await response.json().catch(() => null)
  if (!response.ok || value === null) {
    if (response.status === 401 && path !== 'login' && path !== 'activate') {
      window.dispatchEvent(new Event('elryan:session-expired'))
    }
    throw new ApiError(value?.error ?? `The server could not complete this request (${response.status}).`, response.status)
  }
  return value as T
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

export function blankDefinition(): Definition {
  return {
    method: 'GET', path: '', service: '', params: [], headers: [],
    body: { mode: 'none', fields: [], raw: '' }, ticket: '', notes: '',
  }
}

export function parseVariables(source: string): Variables {
  let value: unknown
  try { value = JSON.parse(source || '{}') } catch { throw new Error('Variables must be valid JSON.') }
  if (value === null || typeof value !== 'object' || Array.isArray(value) ||
      Object.values(value).some(child => typeof child !== 'string')) {
    throw new Error('Variables must be a JSON object with string values, such as {"store": "en"}.')
  }
  return value as Variables
}
