// The HTTP inspector: `http` run events (one per request a step made, secrets already masked by the engine).
import type { CocoEvent } from '~/types/api'

export interface HttpBody { text?: string; size?: number | null; truncated?: boolean; note?: string }

export interface HttpCall {
  seq: number
  ts: string
  path: string | null
  step: string | null
  method: string
  url: string
  final_url?: string
  status?: number
  reason?: string
  duration_ms: number
  request_headers: Record<string, string>
  response_headers?: Record<string, string>
  request_body: HttpBody
  response_body?: HttpBody
  error?: string
}

export function httpCalls(events: CocoEvent[]): HttpCall[] {
  return events.filter(e => e.type === 'http').map(e => ({
    seq: e.seq, ts: e.ts, path: e.path, step: e.step, ...(e.payload as Omit<HttpCall, 'seq' | 'ts' | 'path' | 'step'>),
    request_headers: e.payload.request_headers ?? {}, request_body: e.payload.request_body ?? {},
  }))
}

export type HttpOutcome = 'ok' | 'redirect' | 'client' | 'server' | 'error'

export function outcome(c: HttpCall): HttpOutcome {
  if (c.error || c.status === undefined) return 'error'
  if (c.status >= 500) return 'server'
  if (c.status >= 400) return 'client'
  if (c.status >= 300) return 'redirect'
  return 'ok'
}

export function isFailure(c: HttpCall): boolean {
  const o = outcome(c)
  return o === 'error' || o === 'client' || o === 'server'
}

export function formatSize(n: number | null | undefined): string {
  if (n === null || n === undefined) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} kB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

export function formatMs(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`
}

/** Host and path parts of a URL, for the list. */
export function splitUrl(url: string): { origin: string; path: string; query: [string, string][] } {
  try {
    const u = new URL(url)
    return { origin: u.origin, path: decodeURIComponent(u.pathname), query: [...u.searchParams.entries()] }
  } catch {
    return { origin: '', path: url, query: [] }
  }
}

function header(headers: Record<string, string> | undefined, name: string): string {
  if (!headers) return ''
  const k = Object.keys(headers).find(h => h.toLowerCase() === name.toLowerCase())
  return k ? headers[k]! : ''
}

export function contentType(headers: Record<string, string> | undefined): string {
  return header(headers, 'content-type').split(';')[0]!.trim()
}

const SKIP_IN_CURL = new Set(['content-length', 'host', 'connection', 'accept-encoding', 'user-agent'])

function shq(s: string): string {
  return `'${s.replace(/'/g, `'\\''`)}'`
}

/** A cURL command for the request. Masked values (***) must be filled in before it runs. */
export function toCurl(c: HttpCall): string {
  const parts = [`curl -X ${c.method} ${shq(c.url)}`]
  for (const [k, v] of Object.entries(c.request_headers)) {
    if (!SKIP_IN_CURL.has(k.toLowerCase())) parts.push(`-H ${shq(`${k}: ${v}`)}`)
  }
  const body = c.request_body?.text
  if (body) {
    let data = body
    if (/^\s*[[{]/.test(body)) {
      try { data = JSON.stringify(JSON.parse(body)) } catch { /* not JSON: keep */ }
    }
    parts.push(`--data-raw ${shq(data)}`)
  }
  return parts.join(' \\\n  ')
}

/** Pretty JSON when the body is JSON, else the text as it is. */
export function prettyBody(b: HttpBody | undefined, ct: string): string {
  const t = b?.text ?? ''
  if (!t) return ''
  if (ct.includes('json') || /^\s*[[{]/.test(t)) {
    try { return JSON.stringify(JSON.parse(t), null, 2) } catch { return t }
  }
  return t
}

export function summary(c: HttpCall): string {
  const status = c.error ? c.error : `${c.status} ${c.reason ?? ''}`.trim()
  return `${c.method} ${splitUrl(c.url).path} → ${status} · ${formatMs(c.duration_ms)}`
}
