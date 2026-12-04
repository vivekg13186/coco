import { describe, expect, it } from 'vitest'
import { httpCalls, isFailure, outcome, prettyBody, splitUrl, toCurl } from '../utils/http'
import { buildOverlay } from '../utils/runOverlay'
import type { CocoEvent } from '../types/api'
import type { FlowTree } from '../types/visual'

const ev = (seq: number, payload: Record<string, unknown>, path = 'main/baw.start_service'): CocoEvent => ({
  run_id: 'r', seq, type: 'http', ts: '2026-12-04T14:00:00.000Z', path, step: 'baw.start_service', payload,
})

const ok = ev(3, {
  method: 'POST', url: 'https://h/bas/rest/bpm/wle/v1/service/VS@Hello?action=start&parts=all', status: 200, reason: 'OK',
  duration_ms: 84, request_headers: { Authorization: 'ZenApiKey ***', 'Content-Length': '0', "X-Note": "it's" },
  request_body: { text: '{"a": 1}', size: 8 }, response_headers: { 'Content-Type': 'application/json' },
  response_body: { text: '{"status":"200"}', size: 16 },
})
const blocked = ev(5, { ...ok.payload, status: 403, reason: 'Forbidden' })
const down = ev(6, { method: 'GET', url: 'https://x/y', duration_ms: 3, request_headers: {}, request_body: {},
  error: 'ConnectionError: refused' })

describe('HTTP inspector helpers', () => {
  it('reads calls and classifies them', () => {
    const calls = httpCalls([ok, blocked, down])
    expect(calls.map(outcome)).toEqual(['ok', 'client', 'error'])
    expect(calls.map(isFailure)).toEqual([false, true, true])
    expect(splitUrl(calls[0]!.url)).toEqual({ origin: 'https://h', path: '/bas/rest/bpm/wle/v1/service/VS@Hello',
      query: [['action', 'start'], ['parts', 'all']] })
    expect(prettyBody(calls[0]!.response_body, 'application/json')).toBe('{\n  "status": "200"\n}')
  })

  it('builds a cURL command', () => {
    const curl = toCurl(httpCalls([ok])[0]!)
    expect(curl).toContain("curl -X POST 'https://h/bas/rest/bpm/wle/v1/service/VS@Hello?action=start&parts=all'")
    expect(curl).toContain("-H 'Authorization: ZenApiKey ***'")
    expect(curl).not.toContain('Content-Length')
    expect(curl).toContain(`-H 'X-Note: it'\\''s'`)
    expect(curl).toContain(`--data-raw '{"a":1}'`)
  })

  it('puts HTTP calls on the card that made them', () => {
    const tree: FlowTree = { name: 'main', params: [], returns: null, doc: '',
      body: [{ id: 'c1', kind: 'call', callee: 'baw.start_service', target: ['r'], args: {}, extra_pos: [] }] }
    const started = { run_id: 'r', seq: 2, type: 'step.started', ts: '', path: 'main/baw.start_service', step: 'baw.start_service', payload: { input: {} } }
    const o = buildOverlay(tree, [started, ok, blocked], false)
    expect(o.cards.get('c1')!.execs[0]!.http.map(h => h.status)).toEqual([200, 403])
  })
})
