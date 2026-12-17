// Pure helpers for the visual flow builder (no Vue, so they are unit-tested).
import type { Param, Recipe } from '~/types/api'
import type { Arg, Block, BlockKind, CallBlock, Catalog, CatalogEntry, FlowTree } from '~/types/visual'

let counter = 0
export function uid(): string {
  counter += 1
  return `n${Date.now().toString(36)}${counter}`
}

/** Names a flow cannot assign (Coco's own globals and Python keywords that look like names). */
export const RESERVED = new Set(['log', 'info', 'warn', 'warning', 'error', 'debug', 'log_table', 'env', 'context',
  'print', 'True', 'False', 'None', 'step', 'flow'])

export const PY_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/

export const COMPARE_OPS = [
  { label: 'is equal to', value: '==' },
  { label: 'is not equal to', value: '!=' },
  { label: 'is greater than', value: '>' },
  { label: 'is greater than or equal to', value: '>=' },
  { label: 'is less than', value: '<' },
  { label: 'is less than or equal to', value: '<=' },
  { label: 'is in', value: 'in' },
  { label: 'is not in', value: 'not in' },
  { label: 'is', value: 'is' },
  { label: 'is not', value: 'is not' },
]

export const LOG_FUNCS = ['log', 'info', 'warn', 'error', 'debug']

export const KIND_META: Record<BlockKind, { label: string; icon: string; color: string }> = {
  call: { label: 'Action', icon: 'pi pi-bolt', color: '#2563eb' },
  if: { label: 'Condition', icon: 'pi pi-sitemap', color: '#7c3aed' },
  for: { label: 'Apply to each', icon: 'pi pi-replay', color: '#0891b2' },
  set: { label: 'Set variable', icon: 'pi pi-pencil', color: '#ca8a04' },
  log: { label: 'Log', icon: 'pi pi-align-left', color: '#64748b' },
  return: { label: 'Return', icon: 'pi pi-sign-out', color: '#16a34a' },
  break: { label: 'Stop the loop', icon: 'pi pi-stop-circle', color: '#dc2626' },
  continue: { label: 'Next item', icon: 'pi pi-forward', color: '#0891b2' },
  pass: { label: 'Do nothing', icon: 'pi pi-minus', color: '#94a3b8' },
  comment: { label: 'Comment', icon: 'pi pi-comment', color: '#a16207' },
  code: { label: 'Python code', icon: 'pi pi-code', color: '#475569' },
}

export function blankBlock(kind: Exclude<BlockKind, 'call'>): Block {
  const id = uid()
  switch (kind) {
    case 'if': return { id, kind, branches: [{ test: { expr: '', compare: { left: '', op: '==', right: '' } }, body: [] }], else: null }
    case 'for': return { id, kind, target: 'item', iter: '', body: [], parallel: false }
    case 'set': return { id, kind, target: '', value: { expr: '' } }
    case 'log': return { id, kind, func: 'log', args: [{ literal: '' }] }
    case 'return': return { id, kind, mode: 'dict', items: [{ key: 'result', value: { expr: '' } }] }
    case 'comment': return { id, kind, text: '' }
    case 'code': return { id, kind, code: '' }
    default: return { id, kind } as Block
  }
}

/** A name like `base`, `base_2`, … that is not in `taken`. */
export function freshName(base: string, taken: Set<string>): string {
  let b = base.replace(/\W/g, '_').replace(/^(\d)/, '_$1') || 'value'
  if (RESERVED.has(b)) b = `${b}_value`
  if (!taken.has(b)) return b
  for (let i = 2; ; i++) if (!taken.has(`${b}_${i}`)) return `${b}_${i}`
}

/** A new action card for a catalog entry; its required inputs start empty. */
export function actionBlock(callee: string, entry: CatalogEntry | undefined, taken: Set<string>): CallBlock {
  const member = callee.split('.').pop()!
  const outs = entry?.outputs
  const args: Record<string, Arg> = {}
  for (const p of entry?.inputs ?? []) if (!p.optional) args[p.name] = argFor(p.type)
  const target = outs && outs.length === 0 ? [] : [freshName(`${member}_result`, taken)]
  return { id: uid(), kind: 'call', callee, target, args, extra_pos: [] }
}

function argFor(type: string): Arg {
  const k = argKind(type)
  if (k === 'text') return { literal: '' }
  if (k === 'bool') return { literal: false }
  return { expr: '' }
}

/** How a value of this type is edited: a text box (str), a number, a switch, or a Python expression. */
export function argKind(type: string | undefined): 'text' | 'number' | 'bool' | 'expr' {
  const t = (type ?? '').replace(/\s*\|\s*None$/, '').replace(/^Optional\[(.*)\]$/, '$1').trim()
  if (t === 'str') return 'text'
  if (t === 'int' || t === 'float') return 'number'
  if (t === 'bool') return 'bool'
  return 'expr'
}

/** True when the arg is shown as a plain value (not as an expression). */
export function isLiteralArg(a: Arg | undefined): boolean {
  return !!a && !(a.expr && a.expr.trim()) && a.literal !== undefined
}

export function pyString(s: string): string {
  return JSON.stringify(s)
}

/** The Python expression an Arg stands for. */
export function argExpr(a: Arg | undefined): string {
  if (!a) return ''
  if (a.expr && a.expr.trim()) return a.expr
  const v = a.literal
  if (v === undefined) return ''
  if (typeof v === 'string') return pyString(v)
  if (v === null) return 'None'
  if (typeof v === 'boolean') return v ? 'True' : 'False'
  return String(v)
}

/** Insert a dynamic value into an Arg: an empty field takes the value; text becomes an f-string. */
export function insertValue(a: Arg | undefined, expr: string): Arg {
  if (!a || (!(a.expr ?? '').trim() && (a.literal === undefined || a.literal === '' || a.literal === null))) return { expr }
  if (isLiteralArg(a) && typeof a.literal === 'string') {
    const text = a.literal.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\{/g, '{{').replace(/\}/g, '}}')
      .replace(/\n/g, '\\n')
    return { expr: `f"${text}{${expr}}"` }
  }
  const cur = argExpr(a)
  const m = /^f"(.*)"$/s.exec(cur)
  if (m) return { expr: `f"${m[1]}{${expr}}"` }
  return { expr }
}

/** A value offered by the dynamic content picker. */
export interface ScopeVar {
  expr: string        // what gets inserted
  label: string       // shown name
  detail: string      // type or where it comes from
  group: string       // section header
}

function outputVars(names: string[], entry: CatalogEntry | undefined, group: string): ScopeVar[] {
  const outs = entry?.outputs
  const vars: ScopeVar[] = []
  if (names.length > 1) {
    names.forEach((n, i) => vars.push({ expr: n, label: n, detail: outs?.[i]?.type ?? 'Any', group }))
    return vars
  }
  const n = names[0]
  if (!n) return vars
  if (!outs || outs.length === 0 || (outs.length === 1 && outs[0]!.name === 'result')) {
    vars.push({ expr: n, label: n, detail: outs?.[0]?.type ?? 'Any', group })
    return vars
  }
  const tuple = outs.every((o, i) => o.name === `result${i + 1}`)
  vars.push({ expr: n, label: n, detail: tuple ? 'list' : 'dict', group })
  outs.forEach((o, i) => vars.push({
    expr: tuple ? `${n}[${i}]` : `${n}[${pyString(o.name)}]`, label: tuple ? `${n}[${i}]` : `${n} · ${o.name}`,
    detail: o.type, group,
  }))
  return vars
}

function targetNames(text: string): string[] {
  return text.split(',').map(s => s.trim()).filter(s => PY_NAME.test(s))
}

export function calleeLabel(callee: string): string {
  return callee.replace('.', ' · ')
}

/** For every card id: the values available before it (inputs, earlier outputs, variables, loop items). */
export function scopeMap(tree: FlowTree, catalog: Catalog, envKeys: string[] = []): Map<string, ScopeVar[]> {
  const map = new Map<string, ScopeVar[]>()
  const base: ScopeVar[] = tree.params.filter(p => p.name).map(p => ({
    expr: p.name, label: p.name, detail: p.type || 'Any', group: 'Flow inputs',
  }))
  const env: ScopeVar[] = envKeys.map(k => ({ expr: `env.${k}`, label: `env.${k}`, detail: 'environment', group: 'Environment' }))
  const seen: ScopeVar[] = []

  const add = (vars: ScopeVar[]) => {
    for (const v of vars) {
      const i = seen.findIndex(s => s.expr === v.expr)
      if (i >= 0) seen.splice(i, 1)
      seen.push(v)
    }
  }

  const walk = (blocks: Block[], loops: ScopeVar[]) => {
    for (const b of blocks) {
      map.set(b.id, [...loops, ...base, ...seen, ...env])
      switch (b.kind) {
        case 'call':
          add(outputVars(b.target.filter(Boolean), catalog[b.callee], `Outputs of ${calleeLabel(b.callee)}`))
          break
        case 'set':
          if (!b.op || b.op === '=') add(targetNames(b.target).map(n => ({ expr: n, label: n, detail: b.type || 'variable', group: 'Variables' })))
          break
        case 'if':
          for (const br of b.branches) walk(br.body, loops)
          if (b.else) walk(b.else, loops)
          break
        case 'for': {
          const items = targetNames(b.target).map(n => ({ expr: n, label: n, detail: `item of ${b.iter || '…'}`, group: 'Current item' }))
          const before = new Set(seen.map(v => v.expr))
          walk(b.body, [...items, ...loops])
          if (b.parallel) {
            // after a parallel loop, each name set inside it is a list with one value per item
            const added = seen.filter(v => !before.has(v.expr))
            const names = [...new Set(added.map(v => v.expr.split('[')[0]!).filter(n => PY_NAME.test(n)))]
            for (const v of added) seen.splice(seen.indexOf(v), 1)
            add(names.map(n => ({ expr: n, label: n, detail: 'list · one per item', group: 'Collected from parallel loop' })))
          }
          break
        }
      }
    }
  }
  walk(tree.body, [])
  map.set('__end__', [...base, ...seen, ...env])
  return map
}

/** Every name assigned anywhere in the flow (for picking fresh output names). */
export function assignedNames(tree: FlowTree): Set<string> {
  const names = new Set<string>(tree.params.map(p => p.name))
  walkBlocks(tree.body, (b) => {
    if (b.kind === 'call') b.target.forEach(t => names.add(t))
    if (b.kind === 'set' || b.kind === 'for') targetNames(b.target).forEach(t => names.add(t))
  })
  return names
}

export function walkBlocks(blocks: Block[], fn: (b: Block, list: Block[], index: number) => void) {
  blocks.forEach((b, i) => {
    fn(b, blocks, i)
    if (b.kind === 'if') {
      for (const br of b.branches) walkBlocks(br.body, fn)
      if (b.else) walkBlocks(b.else, fn)
    } else if (b.kind === 'for') walkBlocks(b.body, fn)
  })
}

/** The list that holds a card, and its position there. */
export function locate(blocks: Block[], id: string): { list: Block[]; index: number } | null {
  let found: { list: Block[]; index: number } | null = null
  walkBlocks(blocks, (b, list, index) => { if (!found && b.id === id) found = { list, index } })
  return found
}

/** A deep copy with new ids. */
export function cloneBlock<T extends Block>(b: T): T {
  const copy = JSON.parse(JSON.stringify(b)) as T
  walkBlocks([copy], (x) => { x.id = uid() })
  return copy
}

/** Catalog entries for every recipe step, called as `recipe.step`. */
export function recipeCatalog(recipes: Recipe[]): Catalog {
  const cat: Catalog = {}
  for (const r of recipes) {
    for (const s of r.steps) {
      cat[`${r.name}.${s.name}`] = { kind: 'step', inputs: s.inputs, outputs: s.outputs, doc: s.doc ?? '', source: 'recipe',
        recipe: r.name, icon: r.icon || undefined, color: r.color || undefined }
    }
  }
  return cat
}

/** One-line summary of a parameter list. */
export function signatureText(inputs: Param[] | null | undefined): string {
  if (!inputs) return '(…)'
  return `(${inputs.map(p => p.optional ? `${p.name}?` : p.name).join(', ')})`
}

/** First line of a docstring. */
export function firstLine(doc: string | undefined): string {
  return (doc ?? '').trim().split('\n')[0] ?? ''
}

const PALETTE = ['#2563eb', '#7c3aed', '#db2777', '#ea580c', '#0d9488', '#4f46e5', '#0891b2', '#65a30d']

/** Icon and colour for a recipe: its own ICON / COLOR, else a box in a colour picked from its name. */
export function recipeLook(name: string, icon?: string, color?: string): { icon: string; color: string } {
  let h = 0
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return { icon: icon || 'pi pi-box', color: color || PALETTE[h % PALETTE.length]! }
}

/** How an action card looks: recipe icon/colour, sub-flow, or a plain step. */
export function actionLook(entry: CatalogEntry | undefined, callee: string): { icon: string; color: string } {
  if (entry?.source === 'recipe') return recipeLook(entry.recipe ?? callee.split('.')[0]!, entry.icon, entry.color)
  if (entry?.kind === 'flow') return { icon: 'pi pi-share-alt', color: '#0f766e' }
  return { icon: KIND_META.call.icon, color: KIND_META.call.color }
}
