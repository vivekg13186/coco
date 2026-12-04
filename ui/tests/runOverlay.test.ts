import { describe, expect, it } from 'vitest'
import fixture from './fixtures-run.json'
import { buildOverlay, statusOf, visibleExecs } from '../utils/runOverlay'
import type { CocoEvent } from '../types/api'
import type { CallBlock, FlowTree, ForBlock, IfBlock } from '../types/visual'

// A real run of `main` (see the Python source in the fixture's tree): items [1, 3, 0, 60];
// 1 -> else (sub-flow inner), 3 and 60 -> two `double` calls, 0 -> elif; then `boom` fails.
const tree = fixture.tree as unknown as FlowTree
const events = fixture.events as unknown as CocoEvent[]
const loop = tree.body.find(b => b.kind === 'for') as ForBlock
const cond = loop.body[0] as IfBlock
const [d1, d2] = cond.branches[0]!.body.filter(b => b.kind === 'call') as CallBlock[]
const inner = cond.else!.find(b => b.kind === 'call') as CallBlock
const last = tree.body.find(b => b.kind === 'if') as IfBlock
const boom = last.branches[0]!.body[0] as CallBlock

describe('run overlay', () => {
  const o = buildOverlay(tree, events, true)

  it('puts each call on its card, telling repeated calls apart', () => {
    expect(o.unplaced).toBe(0)
    expect(o.cards.get(d1!.id)!.execs.map(e => e.input)).toEqual([{ n: 3 }, { n: 60 }])
    expect(o.cards.get(d2!.id)!.execs.map(e => e.input)).toEqual([{ n: 6 }, { n: 120 }])
    expect(o.cards.get(d2!.id)!.execs[1]!.output).toEqual({ result: 240 })
    expect(o.cards.get(d1!.id)!.execs[0]!.logs[0]!.message).toContain('doubling')
  })

  it('shows sub-flows, branches, loops and the failure', () => {
    const sub = o.cards.get(inner.id)!
    expect(sub.status).toBe('succeeded')
    expect(sub.execs[0]!.output).toEqual({ result: 2 })
    expect(o.cards.get(cond.id)!.execs.map(e => e.arm)).toEqual(['else', 'then', 'elif1', 'then'])
    expect(o.cards.get(loop.id)!.execs[0]!.items).toEqual([[0, 1], [1, 3], [2, 0], [3, 60]])
    expect(o.cards.get(boom.id)!.status).toBe('failed')
    expect(o.cards.get(boom.id)!.execs[0]!.error?.message).toContain('bad 252')
    expect(o.cards.get(last.id)!.status).toBe('failed')
    expect(o.cards.get(loop.id)!.status).toBe('succeeded')
  })

  it('narrows to one loop iteration', () => {
    const run = o.cards.get(d1!.id)!
    const second = visibleExecs(run.execs, { [loop.id]: 3 })
    expect(second.map(e => e.input)).toEqual([{ n: 60 }])
    const first = visibleExecs(run.execs, { [loop.id]: 0 })
    expect(statusOf(run, first)).toBe('skipped')
  })

  it('ignores events that no longer match the cards', () => {
    const edited: FlowTree = { ...tree, body: tree.body.filter(b => b.kind !== 'for') }
    const e = buildOverlay(edited, events, true)
    expect(e.unplaced).toBeGreaterThan(0)
    expect(e.cards.get(boom.id)?.status).toBe('skipped')
  })
})
