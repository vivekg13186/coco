import { describe, expect, it } from 'vitest'
import {
  actionBlock, argExpr, argKind, assignedNames, cloneBlock, freshName, insertValue, locate, scopeMap,
} from '../utils/visual'
import type { Catalog, FlowTree } from '../types/visual'

const catalog: Catalog = {
  fetch: { kind: 'step', inputs: [{ name: 'url', type: 'str' }, { name: 'retries', type: 'int', optional: true }],
    outputs: [{ name: 'status', type: 'int' }, { name: 'body', type: 'str' }], doc: '', source: 'workflow' },
  'pdf.merge': { kind: 'step', inputs: [{ name: 'files', type: 'list[str]' }], outputs: [{ name: 'result', type: 'str' }],
    doc: '', source: 'recipe' },
  'pdf.split': { kind: 'step', inputs: [], outputs: [{ name: 'result1', type: 'str' }, { name: 'result2', type: 'int' }],
    doc: '', source: 'recipe' },
  notify: { kind: 'step', inputs: [{ name: 'flag', type: 'bool' }], outputs: [], doc: '', source: 'workflow' },
}

const tree: FlowTree = {
  name: 'main', params: [{ name: 'url', type: 'str' }], returns: null, doc: '',
  body: [
    { id: 'a', kind: 'call', callee: 'fetch', target: ['page'], args: {}, extra_pos: [] },
    { id: 'b', kind: 'for', target: 'i, f', iter: 'enumerate(files)', body: [
      { id: 'c', kind: 'call', callee: 'pdf.split', target: ['parts'], args: {}, extra_pos: [] },
      { id: 'd', kind: 'log', func: 'log', args: [] },
    ] },
    { id: 'e', kind: 'set', target: 'total', value: { literal: 0 } },
    { id: 'f', kind: 'return', mode: 'none' },
  ],
}

describe('visual builder helpers', () => {
  it('lists values available before each card', () => {
    const scope = scopeMap(tree, catalog, ['pdf'])
    expect(scope.get('a')!.map(v => v.expr)).toEqual(['url', 'env.pdf'])
    const inLoop = scope.get('d')!.map(v => v.expr)
    expect(inLoop.slice(0, 2)).toEqual(['i', 'f'])
    expect(inLoop).toContain('page["status"]')
    expect(inLoop).toContain('parts[1]')
    expect(scope.get('f')!.map(v => v.expr)).toContain('total')
    expect(scope.get('f')!.map(v => v.expr)).not.toContain('i')
  })

  it('creates action cards with fresh output names', () => {
    const b = actionBlock('pdf.merge', catalog['pdf.merge'], assignedNames(tree))
    expect(b.target).toEqual(['merge_result'])
    expect(b.args).toEqual({ files: { expr: '' } })
    expect(actionBlock('notify', catalog.notify, new Set()).target).toEqual([])
    expect(actionBlock('notify', catalog.notify, new Set()).args).toEqual({ flag: { literal: false } })
    expect(freshName('log', new Set())).toBe('log_value')
    expect(freshName('x', new Set(['x', 'x_2']))).toBe('x_3')
  })

  it('turns values into Python and mixes dynamic content into text', () => {
    expect(argExpr({ literal: 'a "b"' })).toBe('"a \\"b\\""')
    expect(argExpr({ literal: true })).toBe('True')
    expect(argExpr({ expr: 'x + 1', literal: 3 })).toBe('x + 1')
    expect(insertValue({ literal: '' }, 'name')).toEqual({ expr: 'name' })
    expect(insertValue({ literal: 'Hi {there} ' }, 'name')).toEqual({ expr: 'f"Hi {{there}} {name}"' })
    expect(insertValue({ expr: 'f"Hi {a}"' }, 'b')).toEqual({ expr: 'f"Hi {a}{b}"' })
    expect(argKind('str | None')).toBe('text')
    expect(argKind('list[str]')).toBe('expr')
  })

  it('finds and copies cards', () => {
    expect(locate(tree.body, 'd')).toMatchObject({ index: 1 })
    const copy = cloneBlock(tree.body[1]!)
    expect(copy.id).not.toBe('b')
    expect(copy.kind === 'for' && copy.body[0]!.id).not.toBe('c')
  })
})
