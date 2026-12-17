import { describe, expect, it } from 'vitest'
import { scopeMap } from '../utils/visual'
import { buildOverlay } from '../utils/runOverlay'
import type { Catalog, FlowTree } from '../types/visual'
import type { CocoEvent } from '../types/api'

const catalog: Catalog = {
  work: { kind: 'step', inputs: [{ name: 'n', type: 'int' }], outputs: [{ name: 'a', type: 'int' }, { name: 'b', type: 'str' }], doc: '', source: 'workflow' },
}
const tree: FlowTree = {
  name: 'main', params: [{ name: 'items', type: 'list' }], returns: null, doc: '',
  body: [
    { id: 'L', kind: 'for', target: 'x', iter: 'items', parallel: true, workers: '3', body: [
      { id: 'c', kind: 'call', callee: 'work', target: ['r'], args: {}, extra_pos: [] },
      { id: 'd', kind: 'log', func: 'log', args: [] },
    ] },
    { id: 'end', kind: 'return', mode: 'none' },
  ],
}

describe('parallel loops in the builder', () => {
  it('offers collected lists after the loop, not per-item outputs', () => {
    const scope = scopeMap(tree, catalog)
    expect(scope.get('d')!.map(v => v.expr)).toContain('r["a"]')
    const after = scope.get('end')!
    expect(after.find(v => v.expr === 'r')).toMatchObject({ detail: 'list · one per item', group: 'Collected from parallel loop' })
    expect(after.map(v => v.expr)).not.toContain('r["a"]')
    expect(after.map(v => v.expr)).not.toContain('x')
  })

  it('places loop items by index when they arrive out of order', () => {
    const ev = (seq: number, index: number): CocoEvent => ({ run_id: 'r', seq, type: 'loop.iteration', ts: '', path: 'main/for#0', step: null,
      payload: { index, value: index * 10, parallel: true, workers: 3 } })
    const o = buildOverlay(tree, [ev(1, 2), ev(2, 0), ev(3, 1)], true)
    expect(o.cards.get('L')!.execs[0]!.items).toEqual([0, 10, 20])
  })
})
