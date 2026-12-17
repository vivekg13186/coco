<script setup lang="ts">
// One card of the visual builder. Cards edit their block in place; the builder turns the tree into code.
import { computed, nextTick, ref, watch } from 'vue'
import type { Arg, Block, CallBlock } from '~/types/visual'
import type { Param } from '~/types/api'
import { COMPARE_OPS, KIND_META, LOG_FUNCS, PY_NAME, actionLook, argExpr, calleeLabel, firstLine, walkBlocks } from '~/utils/visual'
import { statusOf, visibleExecs } from '~/utils/runOverlay'

const props = withDefaults(defineProps<{ block: Block; inLoop?: boolean }>(), { inLoop: false })
const { catalog, errorBlock, remove, duplicate, move, run, iterSel, loopNames } = useFlowBuilder()

const b = computed(() => props.block)
const meta = computed(() => {
  const m = KIND_META[b.value.kind]
  if (b.value.kind !== 'call') return m
  return { ...m, ...actionLook(catalog.value[b.value.callee], b.value.callee) }
})
const collapsed = ref(false)
const root = ref<HTMLElement | null>(null)
const hasError = computed(() => errorBlock.value === b.value.id)
watch(hasError, async (e) => {
  if (!e) return
  collapsed.value = false
  await nextTick()
  root.value?.scrollIntoView({ block: 'center', behavior: 'smooth' })
})

// ---------------------------------------------------------------- call cards
const entry = computed(() => b.value.kind === 'call' ? catalog.value[b.value.callee] : undefined)
const showAll = ref(false)
const params = computed<Param[]>(() => {
  if (b.value.kind !== 'call') return []
  const call = b.value
  const known = entry.value?.inputs ?? []
  const extra = Object.keys(call.args).filter(k => !known.some(p => p.name === k)).map(k => ({ name: k, type: '' }))
  return [...known, ...extra]
})
const visibleParams = computed(() => params.value.filter(p => !p.optional || showAll.value
  || (b.value as CallBlock).args[p.name] !== undefined))
const hiddenCount = computed(() => params.value.length - visibleParams.value.length)
const outputsText = computed(() => {
  const outs = entry.value?.outputs
  if (!outs) return 'unknown'
  if (!outs.length) return 'nothing'
  return outs.map(o => o.name === 'result' ? o.type : `${o.name}: ${o.type}`).join(', ')
})

function setArg(p: Param, v: Arg | undefined) {
  const call = b.value as CallBlock
  const empty = !v || (!(v.expr ?? '').trim() && (v.literal === undefined || (p.optional && v.literal === '')))
  if (empty && p.optional) delete call.args[p.name]
  else call.args[p.name] = v ?? { expr: '' }
}
const targetText = computed({
  get: () => (b.value as CallBlock).target.join(', '),
  set: (v: string) => { (b.value as CallBlock).target = v.split(',').map(s => s.trim()).filter(Boolean) },
})
const targetInvalid = computed(() => b.value.kind === 'call' && b.value.target.some(t => !PY_NAME.test(t)))

// ---------------------------------------------------------------- titles
const title = computed(() => {
  const x = b.value
  switch (x.kind) {
    case 'call': return calleeLabel(x.callee)
    case 'if': return 'Condition'
    case 'for': return x.parallel ? `Apply to each · parallel ×${x.workers || 4}` : 'Apply to each'
    case 'set': return 'Set variable'
    case 'log': return `Log · ${x.func}`
    case 'return': return 'Return'
    default: return meta.value.label
  }
})
const subtitle = computed(() => {
  const x = b.value
  if (x.kind === 'call') {
    const src = entry.value?.source
    return firstLine(entry.value?.doc) || (src === 'recipe' ? 'Recipe step' : src === 'new' ? 'New Python step' : '')
  }
  return ''
})
const simple = computed(() => ['break', 'continue', 'pass'].includes(b.value.kind))

// ---------------------------------------------------------------- run results
const cardRun = computed(() => run.value?.cards.get(b.value.id) ?? null)
const shown = computed(() => cardRun.value ? visibleExecs(cardRun.value.execs, iterSel.value) : [])
const runStatus = computed(() => {
  const c = cardRun.value
  if (!c) return null
  const own = statusOf(c, shown.value)
  const x = b.value
  if (x.kind !== 'if' && x.kind !== 'for') return own
  // conditions and loops also show what happened inside them (in the selected iterations)
  const inner: string[] = []
  const lists = x.kind === 'if' ? [...x.branches.map(br => br.body), x.else ?? []] : [x.body]
  for (const list of lists) {
    walkBlocks(list, (y) => {
      const r = run.value?.cards.get(y.id)
      if (r) inner.push(...visibleExecs(r.execs, iterSel.value).map(e => e.status))
    })
  }
  if (run.value?.flowError?.card === x.id) return 'failed'
  if (inner.includes('failed')) return 'failed'
  if (own === 'skipped' && inner.length === 0) return 'skipped'
  if (inner.includes('running')) return 'running'
  return own
})
const showDetails = ref(false)
watch(runStatus, (s) => { if (s === 'failed' && b.value.kind === 'call') showDetails.value = true })
const RUN_ICON: Record<string, string> = {
  succeeded: 'pi pi-check-circle', failed: 'pi pi-times-circle', running: 'pi pi-spin pi-spinner',
  cancelled: 'pi pi-ban', skipped: 'pi pi-minus-circle',
}
const runLabel = computed(() => {
  const s = runStatus.value
  if (!s) return ''
  if (s === 'skipped') return 'Not run'
  const ex = shown.value
  if (b.value.kind === 'for') {
    const n = ex.reduce((a, e) => a + (e.items?.length ?? 0), 0)
    return `${n} item${n === 1 ? '' : 's'}`
  }
  if (b.value.kind === 'if') {
    const arms = [...new Set(ex.map(e => armLabel(e.arm)))]
    return arms.length === 1 ? arms[0]! : `${ex.length} decisions`
  }
  const ms = ex.reduce((a, e) => a + (e.duration_ms ?? 0), 0)
  const time = ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`
  return ex.length > 1 ? `×${ex.length} · ${time}` : time
})
function armLabel(arm?: string) {
  if (arm === 'then') return 'Yes'
  if (arm === 'else') return 'Otherwise'
  if (arm?.startsWith('elif')) return `Else if ${arm.slice(4)}`
  return arm ?? ''
}
/** Was this branch (index, or -1 for else) taken in the shown runs? */
function taken(i: number) {
  const arm = i === -1 ? 'else' : i === 0 ? 'then' : `elif${i}`
  return shown.value.some(e => e.arm === arm)
}
// loop cards: step through the iterations
const items = computed(() => shown.value.flatMap(e => e.items ?? []))
const iter = computed({
  get: () => iterSel.value[b.value.id] ?? null,
  set: (v: number | null) => { iterSel.value = { ...iterSel.value, [b.value.id]: v } },
})
function stepIter(d: number) {
  const n = items.value.length
  if (!n) return
  const cur = iter.value
  iter.value = cur === null ? (d > 0 ? 0 : n - 1) : Math.min(n - 1, Math.max(0, cur + d))
}
const iterValue = computed(() => iter.value === null ? null : JSON.stringify(items.value[iter.value]))
const failedIters = computed(() => {
  if (b.value.kind !== 'for' || !run.value) return [] as number[]
  const out = new Set<number>()
  walkBlocks(b.value.body, (x) => {
    for (const e of run.value!.cards.get(x.id)?.execs ?? []) {
      if (e.status === 'failed' && e.iters[b.value.id] !== undefined) out.add(e.iters[b.value.id]!)
    }
  })
  return [...out].sort((x, y) => x - y)
})

// ---------------------------------------------------------------- condition helpers
function useCompare(i: number, on: boolean) {
  if (b.value.kind !== 'if') return
  const t = b.value.branches[i]!.test
  if (on) {
    t.compare = { left: t.expr, op: '==', right: '' }
  } else {
    const c = t.compare
    t.expr = c ? [c.left, c.op, c.right].filter(s => s.trim()).join(' ') : t.expr
    t.compare = null
  }
}
function addElif() {
  if (b.value.kind === 'if') b.value.branches.push({ test: { expr: '', compare: { left: '', op: '==', right: '' } }, body: [] })
}
function removeBranch(i: number) {
  if (b.value.kind === 'if' && b.value.branches.length > 1) b.value.branches.splice(i, 1)
}
const exprArg = (s: string): Arg => ({ expr: s })

// ---------------------------------------------------------------- menu
const menu = ref<{ toggle: (e: Event) => void } | null>(null)
const menuItems = computed(() => [
  { label: 'Move up', icon: 'pi pi-arrow-up', command: () => move(b.value.id, -1) },
  { label: 'Move down', icon: 'pi pi-arrow-down', command: () => move(b.value.id, 1) },
  { label: 'Duplicate', icon: 'pi pi-copy', command: () => duplicate(b.value.id) },
  ...(simple.value || b.value.kind === 'comment' ? [] : [{
    label: b.value.note === undefined ? 'Add a note' : 'Remove the note', icon: 'pi pi-comment',
    command: () => { if (b.value.note === undefined) b.value.note = ''; else delete b.value.note },
  }]),
  { separator: true },
  { label: 'Delete', icon: 'pi pi-trash', class: 'danger-item', command: () => remove(b.value.id) },
])

const returnModes = [
  { label: 'Named outputs', value: 'dict' },
  { label: 'One value', value: 'value' },
  { label: 'Nothing', value: 'none' },
]
const setOps = [{ label: '=', value: '=' }, { label: '+=', value: '+=' }, { label: '-=', value: '-=' }]
</script>

<template>
  <div ref="root" class="card" :class="[`k-${block.kind}`, runStatus ? `run-${runStatus}` : '', { simple, error: hasError, collapsed }]"
       :style="{ '--accent': meta.color }" :data-card="block.id">
    <div class="card-head row" @dblclick="collapsed = !collapsed">
      <i class="pi pi-bars drag-handle" v-tooltip.top="'Drag to move'" />
      <span class="badge"><i :class="meta.icon" /></span>
      <div class="titles grow">
        <div class="title">{{ title }}</div>
        <div v-if="subtitle && !collapsed" class="subtitle">{{ subtitle }}</div>
      </div>
      <button v-if="runStatus" type="button" class="run-chip" :class="`rs-${runStatus}`"
              :aria-label="`Run result: ${runStatus}`" @click.stop="showDetails = !showDetails">
        <i :class="RUN_ICON[runStatus]" /> <span>{{ runLabel }}</span>
      </button>
      <Button v-if="!simple" :icon="collapsed ? 'pi pi-chevron-down' : 'pi pi-chevron-up'" text rounded size="small"
              severity="secondary" class="head-btn" :aria-label="collapsed ? 'Expand' : 'Collapse'"
              @click="collapsed = !collapsed" />
      <Button icon="pi pi-ellipsis-h" text rounded size="small" severity="secondary" class="head-btn"
              aria-label="Card menu" @click="menu?.toggle($event)" />
      <Menu ref="menu" :model="menuItems" popup />
    </div>

    <div v-if="showDetails && cardRun && block.kind === 'call'" class="card-run">
      <FlowRunDetails :execs="shown" :loop-names="loopNames" />
    </div>
    <div v-if="runStatus && block.kind === 'for' && items.length" class="card-run iter-bar row">
      <span class="small muted">Iteration</span>
      <Button icon="pi pi-angle-left" text size="small" aria-label="Previous iteration" @click="stepIter(-1)" />
      <span class="small iter-pos">{{ iter === null ? 'All' : `${iter + 1} of ${items.length}` }}</span>
      <Button icon="pi pi-angle-right" text size="small" aria-label="Next iteration" @click="stepIter(1)" />
      <Button v-if="iter !== null" label="All" text size="small" @click="iter = null" />
      <span v-if="iterValue !== null" class="mono small iter-val" :title="iterValue">{{ iterValue }}</span>
      <span class="grow" />
      <Button v-for="f in failedIters.slice(0, 3)" :key="f" :label="`#${f + 1} failed`" text size="small"
              severity="danger" @click="iter = f" />
    </div>
    <div v-if="!collapsed && !simple" class="card-body">
      <!-- action -->
      <template v-if="block.kind === 'call'">
        <div v-if="!entry" class="hint warn-text"><i class="pi pi-exclamation-triangle" /> Unknown action: its inputs are shown as written.</div>
        <div v-for="p in visibleParams" :key="p.name" class="field">
          <label class="lbl">
            {{ p.name }}<span v-if="entry && !p.optional" class="req">*</span>
            <span class="type mono">{{ p.type }}</span>
          </label>
          <FlowValueField :model-value="block.args[p.name]" :type="p.type" :scope-id="block.id"
                          @update:model-value="v => setArg(p, v)" />
        </div>
        <div v-for="(a, i) in block.extra_pos" :key="`x${i}`" class="field">
          <label class="lbl">value {{ i + 1 }}</label>
          <FlowValueField :model-value="a" :scope-id="block.id" expr-only
                          @update:model-value="v => (block as CallBlock).extra_pos[i] = v ?? { expr: '' }" />
        </div>
        <Button v-if="hiddenCount" :label="`Show ${hiddenCount} optional input${hiddenCount > 1 ? 's' : ''}`" text
                size="small" icon="pi pi-angle-down" class="more" @click="showAll = true" />
        <Button v-else-if="showAll && params.some(p => p.optional)" label="Hide empty optional inputs" text size="small"
                icon="pi pi-angle-up" class="more" @click="showAll = false" />
        <div class="field out-row">
          <label class="lbl">Save output as</label>
          <InputText v-model="targetText" size="small" class="mono" placeholder="(not saved)" :invalid="targetInvalid" />
          <span class="muted small">returns {{ outputsText }}</span>
        </div>
      </template>

      <!-- condition -->
      <template v-else-if="block.kind === 'if'">
        <div v-for="(br, i) in block.branches" :key="i" class="branch">
          <div class="branch-head row">
            <span class="branch-tag">{{ i === 0 ? 'If' : 'Else if' }}</span>
            <i v-if="runStatus && taken(i)" v-tooltip.top="'Taken in this run'" class="pi pi-check-circle taken" />
            <template v-if="br.test.compare">
              <FlowValueField :model-value="exprArg(br.test.compare.left)" :scope-id="block.id" expr-only class="grow"
                              placeholder="value" @update:model-value="v => br.test.compare!.left = argExpr(v)" />
              <Select v-model="br.test.compare.op" :options="COMPARE_OPS" option-label="label" option-value="value"
                      size="small" class="op" />
              <FlowValueField :model-value="exprArg(br.test.compare.right)" :scope-id="block.id" expr-only class="grow"
                              placeholder="value" @update:model-value="v => br.test.compare!.right = argExpr(v)" />
            </template>
            <FlowValueField v-else :model-value="exprArg(br.test.expr)" :scope-id="block.id" expr-only class="grow"
                            placeholder="condition, e.g. len(items) > 0 and ok"
                            @update:model-value="v => br.test.expr = argExpr(v)" />
            <Button v-tooltip.top="br.test.compare ? 'Write the condition as an expression' : 'Compare two values'"
                    :icon="br.test.compare ? 'pi pi-code' : 'pi pi-sliders-h'" text size="small" class="tiny"
                    @click="useCompare(i, !br.test.compare)" />
            <Button v-if="i > 0" icon="pi pi-times" text size="small" severity="secondary" class="tiny"
                    aria-label="Remove this branch" @click="removeBranch(i)" />
          </div>
          <div class="lane yes" :class="{ dim: runStatus && !taken(i) }">
            <div class="lane-label">{{ i === 0 ? 'If yes' : 'Then' }}</div>
            <FlowBlockList :blocks="br.body" :in-loop="inLoop" />
          </div>
        </div>
        <div v-if="block.else" class="lane no" :class="{ dim: runStatus && !taken(-1) }">
          <div class="lane-label row">
            <span class="grow">Otherwise <i v-if="runStatus && taken(-1)" class="pi pi-check-circle taken" /></span>
            <Button label="Remove" text size="small" severity="secondary" class="tiny" @click="block.else = null" />
          </div>
          <FlowBlockList :blocks="block.else" :in-loop="inLoop" />
        </div>
        <div class="row gap-s">
          <Button label="Add else if" icon="pi pi-plus" text size="small" @click="addElif" />
          <Button v-if="!block.else" label="Add otherwise" icon="pi pi-plus" text size="small" @click="block.else = []" />
        </div>
      </template>

      <!-- loop -->
      <template v-else-if="block.kind === 'for'">
        <div class="field">
          <label class="lbl">For each item in</label>
          <FlowValueField :model-value="exprArg(block.iter)" :scope-id="block.id" expr-only
                          placeholder="a list, e.g. files or enumerate(files)"
                          @update:model-value="v => (block as any).iter = argExpr(v)" />
        </div>
        <div class="field">
          <label class="lbl">Name each item</label>
          <InputText v-model="block.target" size="small" class="mono" placeholder="item" />
        </div>
        <div class="row par-row">
          <ToggleSwitch :model-value="!!block.parallel" input-id="par-toggle" :aria-label="'Run items in parallel'"
                        @update:model-value="(v: boolean) => (block as any).parallel = v" />
          <label class="small">Run items in parallel</label>
          <template v-if="block.parallel">
            <span class="small muted">workers</span>
            <InputNumber :model-value="block.workers && /^\d+$/.test(block.workers) ? Number(block.workers) : 4"
                         :min="1" :max="64" show-buttons size="small" class="workers" input-class="mono"
                         @update:model-value="(v: number | null) => (block as any).workers = v && v !== 4 ? String(v) : ''" />
          </template>
        </div>
        <div v-if="block.parallel" class="hint muted">
          Items run at the same time, each with its own copy of the variables. Values set inside become lists
          (one per item) after the loop; it cannot change variables from before it, and cannot `break`.
        </div>
        <div class="lane loop">
          <FlowBlockList :blocks="block.body" in-loop />
        </div>
      </template>

      <!-- variable -->
      <template v-else-if="block.kind === 'set'">
        <div class="row gap-s set-row">
          <InputText v-model="block.target" size="small" class="mono set-target" placeholder="name" />
          <Select :model-value="block.op || '='" :options="setOps" option-label="label" option-value="value" size="small"
                  class="set-op" @update:model-value="(v: string) => (block as any).op = v === '=' ? undefined : v" />
          <FlowValueField :model-value="block.value" :type="block.type" :scope-id="block.id" class="grow"
                          @update:model-value="v => (block as any).value = v ?? { expr: '' }" />
        </div>
      </template>

      <!-- log -->
      <template v-else-if="block.kind === 'log'">
        <div class="row gap-s">
          <Select v-model="block.func" :options="LOG_FUNCS" size="small" class="log-func" />
          <span class="muted small">Values are joined with spaces.</span>
        </div>
        <div v-for="(a, i) in block.args" :key="i" class="row gap-s arg-row">
          <FlowValueField :model-value="a" type="str" :scope-id="block.id" class="grow"
                          @update:model-value="v => (block as any).args[i] = v ?? { literal: '' }" />
          <Button icon="pi pi-times" text size="small" severity="secondary" class="tiny" aria-label="Remove value"
                  @click="block.args.splice(i, 1)" />
        </div>
        <Button label="Add a value" icon="pi pi-plus" text size="small" @click="block.args.push({ literal: '' })" />
      </template>

      <!-- return -->
      <template v-else-if="block.kind === 'return'">
        <SelectButton :model-value="block.mode" :options="returnModes" option-label="label" option-value="value"
                      size="small" :allow-empty="false"
                      @update:model-value="(m: any) => { (block as any).mode = m; if (m === 'dict' && !(block as any).items) (block as any).items = []; if (m === 'value' && !(block as any).value) (block as any).value = { expr: '' } }" />
        <template v-if="block.mode === 'dict'">
          <div v-for="(it, i) in block.items ?? []" :key="i" class="row gap-s arg-row">
            <InputText v-model="it.key" size="small" class="mono key" placeholder="name" />
            <FlowValueField :model-value="it.value" :scope-id="block.id" class="grow" expr-only
                            @update:model-value="v => it.value = v ?? { expr: '' }" />
            <Button icon="pi pi-times" text size="small" severity="secondary" class="tiny" aria-label="Remove output"
                    @click="block.items!.splice(i, 1)" />
          </div>
          <Button label="Add an output" icon="pi pi-plus" text size="small"
                  @click="(block.items ??= []).push({ key: '', value: { expr: '' } })" />
        </template>
        <FlowValueField v-else-if="block.mode === 'value'" :model-value="block.value" :scope-id="block.id" expr-only
                        @update:model-value="v => (block as any).value = v ?? { expr: '' }" />
      </template>

      <template v-else-if="block.kind === 'comment'">
        <Textarea v-model="block.text" auto-resize rows="1" class="w-full note-text" placeholder="Write a comment" />
      </template>

      <template v-else-if="block.kind === 'code'">
        <Textarea v-model="block.code" auto-resize rows="2" class="w-full mono code-text" spellcheck="false"
                  placeholder="Any Python statement allowed in a flow" />
      </template>

      <div v-if="block.note !== undefined && block.kind !== 'comment'" class="note row">
        <i class="pi pi-comment muted" />
        <InputText v-model="block.note" size="small" class="grow" placeholder="Note (written as a # comment)" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.run-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  border: 1px solid currentColor;
  background: color-mix(in srgb, currentColor 8%, transparent);
  border-radius: 2px;
  font: inherit;
  font-size: 11.5px;
  padding: 0.1rem 0.4rem;
  cursor: pointer;
  white-space: nowrap;
}
.run-chip i {
  font-size: 0.75rem;
}
.rs-succeeded { color: var(--p-green-600); }
.rs-failed { color: var(--p-red-600); }
.rs-running { color: var(--p-blue-600); }
.rs-cancelled { color: var(--p-amber-600); }
.rs-skipped { color: var(--p-text-muted-color); }
.card.run-succeeded { box-shadow: inset 3px 0 0 var(--p-green-500), 0 1px 2px rgb(0 0 0 / 6%); }
.card.run-failed { box-shadow: inset 3px 0 0 var(--p-red-500), 0 1px 2px rgb(0 0 0 / 6%); }
.card.run-running { box-shadow: inset 3px 0 0 var(--p-blue-500), 0 1px 2px rgb(0 0 0 / 6%); }
.card.run-skipped { opacity: 0.6; }
.card-run {
  border-top: 1px solid var(--p-content-border-color);
  padding: 0.5rem 0.75rem;
  background: color-mix(in srgb, var(--p-content-hover-background) 60%, transparent);
}
.iter-bar {
  gap: 0.25rem;
  padding: 0.25rem 0.5rem;
}
.iter-pos {
  min-width: 3.5rem;
  text-align: center;
}
.iter-val {
  max-width: 14rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--p-text-muted-color);
}
.taken {
  color: var(--p-green-600);
  font-size: 0.8rem;
}
.lane.dim {
  opacity: 0.55;
}
.card {
  background: var(--p-content-background);
  border: 1px solid var(--p-content-border-color);
  border-top: 3px solid var(--accent);
  border-radius: 2px;
  box-shadow: 0 1px 2px rgb(0 0 0 / 6%);
}
.card.error {
  border-color: var(--p-red-500);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--p-red-500) 25%, transparent);
}
.card.simple {
  align-self: center;
  min-width: 12rem;
}
.card-head {
  gap: 0.5rem;
  padding: 0.35rem 0.4rem 0.35rem 0.5rem;
  min-height: 2.3rem;
}
.drag-handle {
  cursor: grab;
  color: var(--p-text-muted-color);
  font-size: 0.75rem;
  opacity: 0.6;
}
.drag-handle:hover {
  opacity: 1;
}
.badge {
  width: 1.5rem;
  height: 1.5rem;
  border-radius: 2px;
  display: grid;
  place-items: center;
  background: var(--accent);
  color: #fff;
  flex: 0 0 auto;
}
.badge i {
  font-size: 0.75rem;
}
.titles {
  min-width: 0;
}
.title {
  font-weight: 600;
  font-size: 13.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.subtitle {
  font-size: 11.5px;
  color: var(--p-text-muted-color);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.grow {
  flex: 1 1 auto;
  min-width: 0;
}
.head-btn {
  width: 1.75rem;
  height: 1.75rem;
}
.card-body {
  padding: 0.25rem 0.75rem 0.65rem;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  border-top: 1px solid var(--p-content-border-color);
  padding-top: 0.6rem;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}
.lbl {
  font-size: 12px;
  font-weight: 600;
  display: flex;
  gap: 0.35rem;
  align-items: baseline;
}
.req {
  color: var(--p-red-500);
  margin-left: -0.25rem;
}
.type {
  font-weight: 400;
  font-size: 11px;
  color: var(--p-text-muted-color);
}
.more {
  align-self: flex-start;
  padding-left: 0;
}
.out-row {
  border-top: 1px dashed var(--p-content-border-color);
  padding-top: 0.45rem;
}
.hint {
  font-size: 12px;
}
.warn-text {
  color: var(--p-amber-600);
}
.branch {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.branch-head {
  gap: 0.3rem;
  flex-wrap: nowrap;
}
.branch-tag {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  color: var(--accent);
  min-width: 3.6rem;
}
.op {
  width: 9.5rem;
  flex: 0 0 auto;
}
.lane {
  border-left: 3px solid var(--lane, var(--p-content-border-color));
  background: color-mix(in srgb, var(--lane, transparent) 5%, transparent);
  padding: 0.35rem 0.5rem 0.25rem;
  border-radius: 2px;
}
.lane.yes {
  --lane: #16a34a;
}
.lane.no {
  --lane: #dc2626;
}
.lane.loop {
  --lane: var(--accent);
}
.lane-label {
  font-size: 11px;
  font-weight: 700;
  color: var(--lane);
  text-transform: uppercase;
  letter-spacing: 0.03em;
}
.tiny {
  width: auto;
  padding: 0.2rem 0.4rem;
}
.gap-s {
  gap: 0.35rem;
}
.par-row {
  gap: 0.5rem;
}
.workers {
  width: 6.5rem;
}
:deep(.workers input) {
  width: 3rem;
}
.set-target {
  width: 9rem;
}
.set-op {
  width: 4.75rem;
}
.log-func {
  width: 7rem;
}
.key {
  width: 9rem;
}
.w-full {
  width: 100%;
}
.code-text {
  font-size: 12.5px;
}
.note {
  gap: 0.4rem;
}
.small {
  font-size: 11.5px;
}
.card.k-comment {
  background: color-mix(in srgb, #fbbf24 10%, var(--p-content-background));
}
</style>
