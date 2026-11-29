import { describe, expect, it } from 'vitest'
import { defaultParts, inZone, joinTrigger, splitTrigger, until, wallDate, wallText } from '../utils/schedule'

describe('schedule triggers', () => {
  const base = defaultParts(new Date(2026, 10, 29, 12, 0))
  it('round-trips the three modes', () => {
    expect(joinTrigger({ ...base, mode: 'every', everyN: 30, everyUnit: 'm' })).toBe('@every 30m')
    expect(joinTrigger({ ...base, mode: 'once', once: '2026-12-24 18:00' })).toBe('@once 2026-12-24 18:00')
    expect(joinTrigger({ ...base, mode: 'cron', cron: ' 0  9 * * 1-5 ' })).toBe('0 9 * * 1-5')
    expect(splitTrigger('@every 2h', base)).toMatchObject({ mode: 'every', everyN: 2, everyUnit: 'h' })
    expect(splitTrigger('@once 2026-12-24T18:00', base)).toMatchObject({ mode: 'once', once: '2026-12-24 18:00' })
    expect(splitTrigger('@daily', base)).toMatchObject({ mode: 'cron', cron: '0 0 * * *' })
    expect(splitTrigger('@every 1h30m', base)).toMatchObject({ mode: 'cron', cron: '@every 1h30m' })
  })
  it('defaults to tomorrow 09:00 for a one-off', () => {
    expect(base.once).toBe('2026-11-30 09:00')
    expect(wallText(wallDate('2026-12-24 18:05')!)).toBe('2026-12-24 18:05')
  })
  it('formats time until a run and wall time in a zone', () => {
    const now = Date.parse('2026-11-29T12:00:00Z')
    expect(until('2026-11-29T12:10:00Z', now)).toBe('in 10 min')
    expect(until('2026-11-29T15:00:00Z', now)).toBe('in 3 h')
    expect(until('2026-12-05T12:00:00Z', now)).toBe('in 6 d')
    expect(until('2026-11-29T11:59:00Z', now)).toBe('due now')
    expect(inZone('2026-11-30T08:00:00Z', 'Europe/Amsterdam')).toBe('Mon 30 Nov 09:00')
  })
})

import { callLine, exampleWorkflow } from '../utils/recipes'

describe('recipe snippets', () => {
  const step = {
    name: 'update_page', line: 1,
    inputs: [{ name: 'title', type: 'str' }, { name: 'space', type: 'str' }, { name: 'html', type: 'str' },
      { name: 'message', type: 'str', optional: true, default: '' }],
    outputs: [{ name: 'id', type: 'str' }, { name: 'version', type: 'int' }],
  }
  it('builds a call and an example workflow', () => {
    expect(callLine('confluence', step)).toBe('result = confluence.update_page(title, space, html)')
    const src = exampleWorkflow('confluence', step)
    expect(src).toContain('from recipes import confluence')
    expect(src).toContain('def main(title: str, space: str, html: str) -> dict:')
    expect(src).toContain('# optional: message=""')
    expect(src).toContain('    return result')
  })
})
