// Run results on the visual builder's cards. Run events carry paths in the flow's structure
// (`main/for#0[2]/if#1.then/pdf.merge`), so each event can be traced back to the card it came from.
// `if#N` / `for#N` count conditions and loops of the flow in source order, as the checker numbers them.
import type { CocoEvent } from '~/types/api'
import type { Block, CallBlock, FlowTree, ForBlock, IfBlock } from '~/types/visual'
import { walkBlocks } from '~/utils/visual'
import type { HttpCall } from '~/utils/http'
import { httpCalls } from '~/utils/http'

export type CardStatus = 'running' | 'succeeded' | 'failed' | 'cancelled' | 'skipped'

export interface RunLog { level: string; message: string; seq: number }

/** One time a card ran: a step call, a sub-flow call, a branch decision or a loop pass. */
export interface CardExec {
  key: string
  path: string
  iters: Record<string, number>          // index of each enclosing loop card (by card id)
  status: CardStatus
  input?: Record<string, unknown>
  output?: Record<string, unknown>
  error?: { message?: string; type?: string; code?: string; [k: string]: unknown } | null
  duration_ms?: number | null
  logs: RunLog[]
  http: HttpCall[]                       // HTTP calls the step made
  arm?: string                           // condition cards: the branch taken
  items?: unknown[]                      // loop cards: the item of each iteration
}

export interface CardRun { status: CardStatus; execs: CardExec[] }

export interface RunOverlay {
  cards: Map<string, CardRun>
  /** A failure in flow code itself (an expression), with the card that holds it when known. */
  flowError: { message: string; card: string | null } | null
  /** Events that could not be placed on a card (the cards changed since the run). */
  unplaced: number
}

interface Resolved { block: Block; iters: Record<string, number>; depth: number; inner: boolean }

/** Conditions and loops in the order the checker numbers them. */
export function numberBlocks(tree: FlowTree): { ifs: IfBlock[]; fors: ForBlock[] } {
  const ifs: IfBlock[] = []
  const fors: ForBlock[] = []
  walkBlocks(tree.body, (b) => {
    if (b.kind === 'if') ifs.push(b)
    else if (b.kind === 'for') fors.push(b)
  })
  return { ifs, fors }
}

const IF_ARM = /^if#(\d+)\.(then|elif(\d+)|else)$/
const IF = /^if#(\d+)$/
const FOR_ITER = /^for#(\d+)\[(\d+)\]$/
const FOR = /^for#(\d+)$/

/**
 * The card an event path belongs to. `occurrence(prefix)` says which call it is when the same action is
 * called more than once in one list. `inner` is true when the path goes deeper than the card (inside a
 * sub-flow, or the step's own path for logs).
 */
export function resolvePath(tree: FlowTree, nums: { ifs: IfBlock[]; fors: ForBlock[] }, path: string,
  occurrence: (prefix: string) => number): Resolved | null {
  const segs = path.split('/')
  if (segs[0] !== tree.name) return null
  let list: Block[] = tree.body
  let block: Block | null = null
  const iters: Record<string, number> = {}
  for (let i = 1; i < segs.length; i++) {
    const seg = segs[i]!
    let m: RegExpExecArray | null
    if ((m = IF_ARM.exec(seg))) {
      const b = nums.ifs[Number(m[1])]
      if (!b || !list.includes(b)) return null
      const arm = m[2]!
      const body = arm === 'then' ? b.branches[0]?.body : arm === 'else' ? b.else : b.branches[Number(m[3])]?.body
      if (!body) return null
      block = b
      list = body
      continue
    }
    if ((m = IF.exec(seg))) {
      const b = nums.ifs[Number(m[1])]
      if (!b || !list.includes(b)) return null
      return { block: b, iters, depth: i, inner: i < segs.length - 1 }
    }
    if ((m = FOR_ITER.exec(seg))) {
      const b = nums.fors[Number(m[1])]
      if (!b || !list.includes(b)) return null
      iters[b.id] = Number(m[2])
      block = b
      list = b.body
      continue
    }
    if ((m = FOR.exec(seg))) {
      const b = nums.fors[Number(m[1])]
      if (!b || !list.includes(b)) return null
      return { block: b, iters, depth: i, inner: i < segs.length - 1 }
    }
    // an action: the n-th card calling it in this list
    const calls = list.filter((x): x is CallBlock => x.kind === 'call' && x.callee === seg)
    if (!calls.length) return null
    const n = occurrence(segs.slice(0, i + 1).join('/'))
    const b = calls[Math.min(n, calls.length) - 1]!
    return { block: b, iters, depth: i, inner: i < segs.length - 1 }
  }
  return block ? { block, iters, depth: segs.length - 1, inner: false } : null
}

function logMessage(ev: CocoEvent): string {
  const p = ev.payload ?? {}
  if (ev.type === 'log.table') return `table (${(p.rows as unknown[] | undefined)?.length ?? 0} rows)`
  if (typeof p.message === 'string') return p.message
  return JSON.stringify(p.value ?? p)
}

/** Card states for a run's events (`flowName` is the flow the run started). */
export function buildOverlay(tree: FlowTree, events: CocoEvent[], terminal: boolean): RunOverlay {
  const nums = numberBlocks(tree)
  const cards = new Map<string, CardRun>()
  const counts = new Map<string, number>()       // call path -> how many times it started
  const execs = new Map<string, CardExec>()      // `${callPath}#${n}` -> exec
  let flowError: RunOverlay['flowError'] = null
  let unplaced = 0

  const occ = (prefix: string) => counts.get(prefix) ?? 1
  const card = (b: Block): CardRun => {
    let c = cards.get(b.id)
    if (!c) cards.set(b.id, c = { status: 'succeeded', execs: [] })
    return c
  }
  const callPath = (path: string, depth: number) => path.split('/').slice(0, depth + 1).join('/')
  const execFor = (r: Resolved, path: string): CardExec | undefined => {
    const cp = callPath(path, r.depth)
    return execs.get(`${cp}#${occ(cp)}`)
  }

  for (const ev of events) {
    const path = ev.path
    if (!path) continue
    const p = ev.payload ?? {}
    switch (ev.type) {
      case 'step.started':
      case 'subflow.started': {
        // only calls made by this flow's cards; calls inside a sub-flow belong to the sub-flow card
        const r0 = resolvePath(tree, nums, path, occ)
        if (!r0) { unplaced++; break }
        if (r0.inner) break
        counts.set(path, (counts.get(path) ?? 0) + 1)
        const r = resolvePath(tree, nums, path, occ)!
        const ex: CardExec = { key: `${path}#${occ(path)}`, path, iters: r.iters, status: 'running',
          input: p.input as Record<string, unknown>, logs: [], http: [] }
        execs.set(ex.key, ex)
        card(r.block).execs.push(ex)
        break
      }
      case 'step.completed':
      case 'subflow.completed':
      case 'step.failed': {
        const r = resolvePath(tree, nums, path, occ)
        if (!r) { unplaced++; break }
        const ex = execFor(r, path)
        if (!ex) break
        if (r.inner) {  // a step inside a sub-flow failed: the sub-flow card shows it
          if (ev.type === 'step.failed') { ex.error = p.error as CardExec['error']; ex.status = 'failed' }
          break
        }
        ex.status = ev.type === 'step.failed' ? 'failed' : 'succeeded'
        ex.duration_ms = (p.duration_ms as number | undefined) ?? null
        if (ev.type === 'step.failed') ex.error = p.error as CardExec['error']
        else ex.output = p.output as Record<string, unknown>
        break
      }
      case 'log':
      case 'log.table': {
        const r = resolvePath(tree, nums, path, occ)
        if (!r || r.block.kind !== 'call') break  // flow-level logs have no card of their own
        const ex = execFor(r, path)
        ex?.logs.push({ level: String(p.level ?? 'info'), message: logMessage(ev), seq: ev.seq })
        break
      }
      case 'http': {
        const r = resolvePath(tree, nums, path, occ)
        if (!r || r.block.kind !== 'call') break
        const ex = execFor(r, path)
        const call = httpCalls([ev])[0]
        if (ex && call) ex.http.push(call)
        break
      }
      case 'branch.taken': {
        const r = resolvePath(tree, nums, path, occ)
        if (!r || r.block.kind !== 'if') { unplaced++; break }
        card(r.block).execs.push({ key: `${path}@${ev.seq}`, path, iters: r.iters, status: 'succeeded',
          arm: String(p.arm ?? ''), logs: [], http: [] })
        break
      }
      case 'loop.iteration': {
        const r = resolvePath(tree, nums, path, occ)
        if (!r || r.block.kind !== 'for') { unplaced++; break }
        const c = card(r.block)
        // one exec per pass over the loop (per enclosing iteration); items collect inside it
        const key = `${path}|${JSON.stringify(r.iters)}`
        let ex = c.execs.find(e => e.key === key)
        if (!ex) c.execs.push(ex = { key, path, iters: r.iters, status: 'succeeded', items: [], logs: [], http: [] })
        const idx = typeof p.index === 'number' ? p.index : ex.items!.length
        ex.items![idx] = p.value  // parallel loops report items out of order
        break
      }
      case 'flow.failed': {
        const fp = String(p.failed_path ?? path)
        const r = resolvePath(tree, nums, fp, occ)
        const message = String((p.error as { message?: string } | undefined)?.message ?? 'failed')
        if (r && r.block.kind === 'call' && !r.inner) {
          const ex = execFor(r, fp)
          if (ex && ex.status === 'running') { ex.status = 'failed'; ex.error = p.error as CardExec['error'] }
          break
        }
        flowError = { message, card: r?.block.id ?? null }
        break
      }
      case 'flow.cancelled':
        for (const ex of execs.values()) if (ex.status === 'running') ex.status = 'cancelled'
        break
    }
  }

  // card status: own executions, then what happened inside conditions and loops
  const settle = (blocks: Block[]): { failed: boolean; ran: boolean; running: boolean } => {
    let failed = false
    let ran = false
    let running = false
    for (const b of blocks) {
      let inner = { failed: false, ran: false, running: false }
      if (b.kind === 'if') {
        for (const br of b.branches) inner = merge(inner, settle(br.body))
        if (b.else) inner = merge(inner, settle(b.else))
      } else if (b.kind === 'for') inner = settle(b.body)
      const c = cards.get(b.id)
      const own = c?.execs ?? []
      const ownFailed = own.some(e => e.status === 'failed') || (flowError?.card === b.id)
      const ownRunning = own.some(e => e.status === 'running')
      const ownCancelled = own.some(e => e.status === 'cancelled')
      const anyRan = own.length > 0 || inner.ran
      if (['call', 'if', 'for'].includes(b.kind)) {
        const status: CardStatus = ownFailed || inner.failed ? 'failed' : ownRunning || inner.running ? 'running'
          : ownCancelled ? 'cancelled' : anyRan ? 'succeeded' : terminal ? 'skipped' : 'running'
        if (anyRan || terminal) cards.set(b.id, { status, execs: own })
      }
      failed ||= ownFailed || inner.failed
      ran ||= anyRan
      running ||= ownRunning || inner.running
    }
    return { failed, ran, running }
  }
  settle(tree.body)
  return { cards, flowError, unplaced }
}

function merge(a: { failed: boolean; ran: boolean; running: boolean }, b: typeof a) {
  return { failed: a.failed || b.failed, ran: a.ran || b.ran, running: a.running || b.running }
}

/** The executions to show when some loops are narrowed to one iteration (null = all iterations). */
export function visibleExecs(execs: CardExec[], selected: Record<string, number | null>): CardExec[] {
  return execs.filter(e => Object.entries(selected).every(([loop, i]) => i === null || i === undefined
    || e.iters[loop] === undefined || e.iters[loop] === i))
}

/** The status of a card when looking at the selected iterations only. */
export function statusOf(run: CardRun, execs: CardExec[]): CardStatus {
  if (!execs.length) return run.execs.length ? 'skipped' : run.status
  if (execs.some(e => e.status === 'failed')) return 'failed'
  if (execs.some(e => e.status === 'running')) return 'running'
  if (execs.some(e => e.status === 'cancelled')) return 'cancelled'
  return 'succeeded'
}
