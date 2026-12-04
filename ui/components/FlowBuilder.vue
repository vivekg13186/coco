<script setup lang="ts">
// Visual flow builder: one flow as a column of cards. Edits go through POST /flows/code, which rewrites only
// that flow function in the source; opening reads the flow with POST /flows/visual.
import { computed, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import { ApiError } from '~/composables/useApi'
import type { Block, Catalog, CatalogEntry, FlowTree, NewStep } from '~/types/visual'
import type { CocoEvent, Run, Schedule } from '~/types/api'
import { TERMINAL } from '~/types/api'
import { buildOverlay } from '~/utils/runOverlay'
import {
  KIND_META, PY_NAME, actionBlock, assignedNames, blankBlock, cloneBlock, freshName, locate, recipeCatalog, scopeMap,
  walkBlocks,
} from '~/utils/visual'

const props = withDefaults(defineProps<{
  source: string
  name: string | null
  workflowId?: string | null   // null until the workflow is saved
  canRun?: boolean
  dirty?: boolean
}>(), { workflowId: null, canRun: false, dirty: false })
const emit = defineEmits<{ 'update:source': [string]; save: []; 'show-code': []; run: [string] }>()

const { effective } = useEnvs()
const { signals } = useSignals()
const { open, openNewSchedule } = useTabs()

const loading = ref(true)
const syntaxError = ref(false)
const flows = ref<string[]>([])
const tree = ref<FlowTree | null>(null)
const original = ref<string | null>(null)       // the flow's name in the source (null: not written yet)
const serverCatalog = ref<Catalog>({})
const recipes = ref<Catalog>({})
const newSteps = ref<Record<string, CatalogEntry>>({})
const pendingSteps = ref<NewStep[]>([])
const status = ref<'synced' | 'pending' | 'saving' | 'error'>('synced')
const problem = ref<{ message: string; block: string | null } | null>(null)
const errorBlock = ref<string | null>(null)
let lastSource = props.source

const catalog = computed<Catalog>(() => ({ ...recipes.value, ...serverCatalog.value, ...newSteps.value }))
const envKeys = computed(() => Object.keys((effective.value?.data ?? {}) as Record<string, unknown>))
const scope = computed(() => tree.value ? scopeMap(tree.value, catalog.value, envKeys.value) : new Map())

// ---------------------------------------------------------------- load
async function load(flow?: string | null) {
  loading.value = true
  try {
    const r = await api.flowVisual(props.source, flow ?? null, props.name)
    lastSource = props.source
    syntaxError.value = r.error === 'syntax'
    flows.value = r.flows.map(f => f.name)
    serverCatalog.value = r.catalog
    setTree(r.flow)
    original.value = r.flow?.name ?? null
    problem.value = null
    errorBlock.value = null
    status.value = 'synced'
  } catch (e: any) {
    if (e instanceof ApiError && e.code === 'flow_not_found') return load(null)
    problem.value = { message: e.message, block: null }
  } finally {
    loading.value = false
  }
}

/** Replace the whole tree (a load); only edits inside the tree are written back. */
function setTree(t: FlowTree | null) {
  tree.value = t
}

onMounted(async () => {
  load(sessionFlow())
  try { recipes.value = recipeCatalog((await api.listRecipes()).items) } catch { /* engine offline */ }
})

// the flow last opened in this editor, so switching Code <-> Visual keeps it
const flowKey = computed(() => `coco.visual.flow.${props.name ?? ''}`)
function sessionFlow(): string | null {
  try { return sessionStorage.getItem(flowKey.value) } catch { return null }
}
watch(() => tree.value?.name, (n) => { try { if (n && original.value) sessionStorage.setItem(flowKey.value, original.value) } catch { /* ignore */ } })

// the source changed outside the builder (Code view, a loaded version): read it again
watch(() => props.source, (src) => {
  if (src === lastSource) return
  load(original.value)
})

// ---------------------------------------------------------------- write back
let timer: ReturnType<typeof setTimeout> | null = null
let chain: Promise<void> = Promise.resolve()

watch(tree, (now, before) => {
  if (now !== before || !now) return  // a new tree was loaded, not edited
  status.value = 'pending'
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => { timer = null; chain = chain.then(convert) }, 400)
}, { deep: true })

async function convert() {
  if (!tree.value) return
  const snapshot = JSON.parse(JSON.stringify(tree.value)) as FlowTree
  const steps = pendingSteps.value.slice()
  status.value = 'saving'
  try {
    const r = await api.flowCode(lastSource, snapshot, { flow: original.value, name: props.name, add_steps: steps })
    lastSource = r.source
    original.value = snapshot.name
    pendingSteps.value = pendingSteps.value.filter(s => !steps.includes(s))
    flows.value = (r.symbols?.flows ?? []).map(f => f.name)
    problem.value = null
    errorBlock.value = null
    status.value = timer ? 'pending' : 'synced'
    emit('update:source', r.source)
  } catch (e: any) {
    const block = (e?.details as { block?: string } | undefined)?.block ?? null
    problem.value = { message: e.message ?? String(e), block }
    errorBlock.value = block
    status.value = 'error'
  }
}

/** Write any pending edits to the source now (before saving or switching views). */
async function flush() {
  if (timer) {
    clearTimeout(timer)
    timer = null
    chain = chain.then(convert)
  }
  await chain
}
defineExpose({ flush, openFlow: (n: string) => selectFlow(n), showRun })
onBeforeUnmount(() => { if (timer) { clearTimeout(timer); chain = chain.then(convert) } })

// ---------------------------------------------------------------- flows
async function selectFlow(name: string) {
  if (name === original.value) return
  await flush()
  load(name)
}
async function newFlow() {
  await flush()
  const taken = new Set([...flows.value, ...Object.keys(serverCatalog.value)])
  setTree(null)
  tree.value = { name: freshName('new_flow', taken), params: [], returns: null, doc: '', body: [] }
  original.value = null
  status.value = 'pending'
  chain = chain.then(convert)
}

// ---------------------------------------------------------------- editing commands
const insertMenu = ref<{ show: (e: Event) => void; hide: () => void } | null>(null)
const insertAt = ref<{ list: Block[]; index: number; inLoop: boolean } | null>(null)
const addVisible = ref(false)

function openInsert(list: Block[], index: number, inLoop: boolean, event: Event) {
  insertAt.value = { list, index, inLoop }
  insertMenu.value?.show(event)
}
function insert(block: Block) {
  const at = insertAt.value
  if (!at) return
  at.list.splice(at.index, 0, block)
}
// a fixed list, so the open menu is not re-rendered when it targets another place
const inLoopNow = () => !!insertAt.value?.inLoop
const k = (kind: Exclude<keyof typeof KIND_META, 'call'>, visible?: () => boolean) => ({
  label: KIND_META[kind].label, icon: KIND_META[kind].icon, visible, command: () => insert(blankBlock(kind)),
})
const insertItems = [
  { label: 'Action…', icon: 'pi pi-bolt', command: () => { addVisible.value = true } },
  k('if'), k('for'), k('set'), k('log'), k('return'), k('continue', inLoopNow), k('break', inLoopNow),
  { separator: true },
  k('code'), k('comment'),
]

function pickAction(callee: string) {
  if (!tree.value) return
  insert(actionBlock(callee, catalog.value[callee], assignedNames(tree.value)))
}
function outputsOf(ret: string): CatalogEntry['outputs'] {
  const r = ret.trim()
  if (!r) return null
  if (r === 'None') return []
  if (r.startsWith('{')) return [...r.matchAll(/["'](\w+)["']\s*:\s*([^,}]+)/g)].map(m => ({ name: m[1]!, type: m[2]!.trim() }))
  return [{ name: 'result', type: r }]
}
function addNewStep(spec: NewStep) {
  pendingSteps.value.push(spec)
  newSteps.value = { ...newSteps.value, [spec.name]: {
    kind: 'step', inputs: spec.params.map(p => ({ name: p.name, type: p.type || 'Any' })), outputs: outputsOf(spec.returns),
    doc: spec.doc ?? '', source: 'new',
  } }
  pickAction(spec.name)
}

// ---------------------------------------------------------------- run results on the cards
const runId = ref<string | null>(null)
const runData = ref<{ run: Run | null; events: CocoEvent[]; error: string | null }>({ run: null, events: [], error: null })
const iterSel = ref<Record<string, number | null>>({})
const recentRuns = ref<Run[]>([])
const runTerminal = computed(() => !!runData.value.run && TERMINAL.includes(runData.value.run.status))
const runMismatch = computed(() => !!runData.value.run && !!tree.value && runData.value.run.flow_name !== original.value)
const overlay = computed(() => {
  if (!runId.value || !tree.value || !runData.value.run || runMismatch.value) return null
  return buildOverlay(tree.value, runData.value.events, runTerminal.value)
})
const loopNames = computed(() => {
  const out: Record<string, string> = {}
  if (tree.value) walkBlocks(tree.value.body, (b) => { if (b.kind === 'for') out[b.id] = b.target })
  return out
})

function showRun(id: string | null) {
  runId.value = id
  runData.value = { run: null, events: [], error: null }
  iterSel.value = {}
}
async function loadRecentRuns() {
  if (!props.workflowId || !original.value) { recentRuns.value = []; return }
  try {
    recentRuns.value = (await api.listRuns({ workflow_id: props.workflowId, flow: original.value, size: 15 })).items
  } catch { /* engine offline */ }
}
watch([() => props.workflowId, original, () => signals.runs], loadRecentRuns, { immediate: true })
watch(original, (n, o) => { if (o && n !== o && runData.value.run?.flow_name !== n) showRun(null) })
const runOptions = computed(() => {
  const items = recentRuns.value.map(r => ({ label: `${clock(r.queued_at)} · ${r.status} · v${r.version}`, value: r.id }))
  if (runId.value && !items.some(i => i.value === runId.value)) items.unshift({ label: 'Selected run', value: runId.value })
  return items
})
const runSummary = computed(() => {
  const r = runData.value.run
  if (!r) return ''
  return r.duration_ms != null ? duration(r.duration_ms) : ''
})

// ---------------------------------------------------------------- trigger card: schedules
const schedules = ref<Schedule[]>([])
async function loadSchedules() {
  if (!props.workflowId || !props.name) { schedules.value = []; return }
  try { schedules.value = (await api.listSchedules(props.name)).items } catch { schedules.value = [] }
}
watch([() => props.workflowId, () => signals.schedules], loadSchedules, { immediate: true })
const flowSchedules = computed(() => schedules.value.filter(s => s.flow === original.value))
function openSchedule(s: Schedule) { open('sch', s.id, s.name) }
function addSchedule() {
  if (props.name && original.value) openNewSchedule({ workflow: props.name, flow: original.value })
}

provide(FLOW_BUILDER, {
  catalog, scope, errorBlock, openInsert, run: overlay, iterSel, loopNames,
  remove: (id: string) => {
    if (!tree.value) return
    const at = locate(tree.value.body, id)
    at?.list.splice(at.index, 1)
  },
  duplicate: (id: string) => {
    if (!tree.value) return
    const at = locate(tree.value.body, id)
    if (at) at.list.splice(at.index + 1, 0, cloneBlock(at.list[at.index]!))
  },
  move: (id: string, delta: number) => {
    if (!tree.value) return
    const at = locate(tree.value.body, id)
    if (!at) return
    const to = at.index + delta
    if (to < 0 || to >= at.list.length) return
    const [b] = at.list.splice(at.index, 1)
    at.list.splice(to, 0, b!)
  },
})

// ---------------------------------------------------------------- trigger card (flow inputs)
const flowNameInvalid = computed(() => !!tree.value && !PY_NAME.test(tree.value.name))
function addParam() {
  if (!tree.value) return
  tree.value.params.push({ name: freshName('input', assignedNames(tree.value)), type: 'str' })
}
const TYPES = ['str', 'int', 'float', 'bool', 'dict', 'list', 'list[str]', 'Any']
const taken = computed(() => tree.value ? assignedNames(tree.value) : new Set<string>())

function onKey(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    emit('save')
  }
}
const statusText = computed(() => ({ synced: 'Code is up to date', pending: 'Editing…', saving: 'Writing code…',
  error: 'Not written to code' })[status.value])
</script>

<template>
  <div class="fb" @keydown="onKey">
    <div class="fb-bar row">
      <i class="pi pi-sitemap muted" />
      <Select v-if="flows.length || tree" :model-value="original ?? tree?.name" :options="original ? flows : [...flows, tree?.name]"
              size="small" class="flow-select mono" aria-label="Flow" @update:model-value="selectFlow" />
      <Button label="New flow" icon="pi pi-plus" size="small" text :disabled="syntaxError" @click="newFlow" />
      <span class="grow" />
      <span v-tooltip.bottom="canRun ? `Run ${original ?? ''} and show the results on the cards` : (dirty ? 'Save before running' : 'Save a valid version first')">
        <Button label="Run" icon="pi pi-play" size="small" severity="success" text :disabled="!canRun || !original"
                @click="original && emit('run', original)" />
      </span>
      <Select v-if="workflowId && original" :model-value="runId" :options="runOptions" option-label="label" option-value="value"
              size="small" class="run-select" placeholder="Show a run…" show-clear aria-label="Run shown on the cards"
              :empty-message="'No runs of this flow yet'" @update:model-value="(v: string | null) => showRun(v ?? null)" />
      <span class="status small" :class="status">
        <i :class="{ synced: 'pi pi-check', pending: 'pi pi-pencil', saving: 'pi pi-spin pi-spinner', error: 'pi pi-exclamation-circle' }[status]" />
        {{ statusText }}
      </span>
    </div>
    <Message v-if="problem" severity="error" size="small" class="fb-msg" :closable="false">
      {{ problem.message }}
    </Message>
    <div v-if="runId" class="run-bar row" :class="`rb-${runData.run?.status ?? 'queued'}`">
      <FlowRunSource :key="runId" :run-id="runId" @update="d => runData = d" />
      <i class="pi pi-play-circle" />
      <span class="small"><b>Run results</b> {{ runData.run ? `${clock(runData.run.queued_at)} · v${runData.run.version}` : 'loading…' }}</span>
      <StatusTag v-if="runData.run" :status="runData.run.status" />
      <span class="small muted">{{ runSummary }}</span>
      <span v-if="runMismatch" class="small warn-text">This run is of flow `{{ runData.run?.flow_name }}`.</span>
      <span v-else-if="dirty" class="small muted">Unsaved changes: cards may not match the run.</span>
      <span v-else-if="overlay?.unplaced" class="small muted">{{ overlay.unplaced }} event(s) do not match the current cards.</span>
      <span class="grow" />
      <Button label="Open run" icon="pi pi-external-link" text size="small"
              @click="open('run', runId!, `Run · ${runData.run?.workflow_name ?? ''}.${runData.run?.flow_name ?? ''}`)" />
      <Button icon="pi pi-times" text size="small" severity="secondary" aria-label="Hide run results" @click="showRun(null)" />
    </div>
    <Message v-if="overlay?.flowError" severity="error" size="small" class="fb-msg" :closable="false">
      The flow failed: {{ overlay.flowError.message }}
    </Message>

    <div class="fb-canvas">
      <div v-if="loading" class="center"><ProgressSpinner style="width: 2rem; height: 2rem" /></div>
      <div v-else-if="syntaxError" class="center empty">
        <i class="pi pi-exclamation-triangle big warn" />
        <p>The code has syntax errors, so it cannot be shown as cards.</p>
        <Button label="Fix it in Code view" icon="pi pi-code" size="small" @click="emit('show-code')" />
      </div>
      <div v-else-if="!tree" class="center empty">
        <i class="pi pi-sitemap big muted" />
        <p>This workflow has no flows yet.</p>
        <Button label="Create a flow" icon="pi pi-plus" size="small" @click="newFlow" />
      </div>
      <div v-else class="column">
        <!-- trigger -->
        <div class="card trigger" data-card="trigger">
          <div class="t-head row">
            <span class="badge"><i class="pi pi-play" /></span>
            <div class="grow">
              <div class="t-title">When this flow runs</div>
              <div class="muted small">Manually, from another flow, or on a schedule</div>
            </div>
            <span v-if="overlay && runData.run" v-tooltip.left="JSON.stringify(runData.run.input ?? {})" class="muted small trig-run">
              {{ runData.run.trigger === 'schedule' ? `scheduled${runData.run.schedule_name ? ` · ${runData.run.schedule_name}` : ''}` : runData.run.trigger }}
            </span>
          </div>
          <div class="t-body">
            <div class="row gap">
              <label class="lbl">Flow name</label>
              <InputText v-model="tree.name" size="small" class="mono t-name" :invalid="flowNameInvalid" />
            </div>
            <Textarea v-model="tree.doc" auto-resize rows="1" class="w-full" placeholder="What this flow does (docstring)" />
            <div class="lbl">Inputs</div>
            <div v-for="(p, i) in tree.params" :key="i" class="row gap param">
              <InputText v-model="p.name" size="small" class="mono p-name" placeholder="name" :invalid="!PY_NAME.test(p.name)" />
              <Select v-model="p.type" :options="TYPES" editable size="small" class="p-type mono" placeholder="type" />
              <InputText :model-value="p.default ?? ''" size="small" class="mono grow" placeholder="default (optional)"
                         @update:model-value="(v?: string) => { if (v) p.default = v; else delete p.default }" />
              <Button icon="pi pi-times" text size="small" severity="secondary" aria-label="Remove input"
                      @click="tree.params.splice(i, 1)" />
            </div>
            <div class="row gap">
              <Button label="Add an input" icon="pi pi-plus" text size="small" @click="addParam" />
              <span class="grow" />
              <label class="lbl">Returns</label>
              <InputText :model-value="tree.returns ?? ''" size="small" class="mono t-ret" placeholder="e.g. dict"
                         @update:model-value="(v?: string) => tree!.returns = v || null" />
            </div>
            <div class="lbl row">
              <span class="grow">Schedules</span>
              <Button v-if="workflowId && original" label="Add a schedule" icon="pi pi-calendar-plus" text size="small"
                      @click="addSchedule" />
            </div>
            <div v-if="!workflowId" class="muted small">Save the workflow to schedule this flow.</div>
            <div v-else-if="!flowSchedules.length" class="muted small">Runs only when started by hand or from another flow.</div>
            <button v-for="sc in flowSchedules" :key="sc.id" type="button" class="sched row" @click="openSchedule(sc)">
              <i class="pi pi-calendar" :class="sc.enabled ? 'on' : 'off'" />
              <span class="sched-name">{{ sc.name }}</span>
              <span class="muted small grow sched-sum">{{ sc.summary }}</span>
              <Tag v-if="!sc.enabled" value="paused" severity="secondary" class="mini" />
              <span v-else-if="sc.next_run_at" class="muted small">next {{ dateTime(sc.next_run_at) }}</span>
            </button>
          </div>
        </div>
        <FlowBlockList :blocks="tree.body" empty-text="Add the first action" />
      </div>
    </div>

    <Menu ref="insertMenu" :model="insertItems" popup />
    <FlowAddAction v-model:visible="addVisible" :catalog="catalog" :current-flow="tree?.name ?? ''" :taken="taken"
                   @pick="pickAction" @new-step="addNewStep" />
  </div>
</template>

<style scoped>
.fb {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.fb-bar {
  gap: 0.5rem;
  padding: 0.35rem 0.75rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.run-select {
  width: 15rem;
}
.run-bar {
  gap: 0.5rem;
  padding: 0.3rem 0.75rem;
  border-bottom: 1px solid var(--p-content-border-color);
  background: color-mix(in srgb, var(--p-blue-500) 6%, var(--p-content-background));
}
.run-bar.rb-failed {
  background: color-mix(in srgb, var(--p-red-500) 7%, var(--p-content-background));
}
.run-bar.rb-succeeded {
  background: color-mix(in srgb, var(--p-green-500) 7%, var(--p-content-background));
}
.warn-text {
  color: var(--p-amber-600);
}
.sched {
  gap: 0.5rem;
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  padding: 0.35rem 0.5rem;
  cursor: pointer;
}
.sched:hover {
  background: var(--p-content-hover-background);
}
.sched .on {
  color: #10b981;
}
.sched .off {
  color: var(--p-text-muted-color);
}
.sched-name {
  font-weight: 600;
  font-size: 13px;
}
.sched-sum {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.mini {
  font-size: 10px;
  padding: 0 0.3rem;
}
.flow-select {
  min-width: 11rem;
}
.grow {
  flex: 1 1 auto;
  min-width: 0;
}
.status {
  display: inline-flex;
  gap: 0.35rem;
  align-items: center;
  color: var(--p-text-muted-color);
}
.status.error {
  color: var(--p-red-500);
}
.fb-msg {
  margin: 0.4rem 0.75rem 0;
}
.fb-canvas {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  background:
    radial-gradient(circle, color-mix(in srgb, var(--p-text-muted-color) 22%, transparent) 1px, transparent 1px) 0 0 / 18px 18px,
    var(--p-content-hover-background);
}
.column {
  max-width: 660px;
  margin: 0 auto;
  padding: 1.25rem 1rem 3rem;
  display: flex;
  flex-direction: column;
}
.center {
  display: grid;
  place-items: center;
  height: 100%;
}
.empty {
  align-content: center;
  gap: 0.5rem;
  text-align: center;
}
.big {
  font-size: 2rem;
}
.warn {
  color: var(--p-amber-500);
}
.card {
  background: var(--p-content-background);
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  box-shadow: 0 1px 2px rgb(0 0 0 / 6%);
}
.trigger {
  border-top: 3px solid #10b981;
}
.t-head {
  gap: 0.5rem;
  padding: 0.45rem 0.6rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.badge {
  width: 1.5rem;
  height: 1.5rem;
  border-radius: 2px;
  display: grid;
  place-items: center;
  background: #10b981;
  color: #fff;
}
.badge i {
  font-size: 0.7rem;
}
.trig-run {
  max-width: 14rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.t-title {
  font-weight: 600;
  font-size: 13.5px;
}
.t-body {
  padding: 0.6rem 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
}
.gap {
  gap: 0.4rem;
}
.lbl {
  font-size: 12px;
  font-weight: 600;
}
.t-name {
  flex: 1 1 auto;
}
.p-name {
  width: 9rem;
}
.p-type {
  width: 8rem;
}
.t-ret {
  width: 9rem;
}
.w-full {
  width: 100%;
}
.small {
  font-size: 12px;
}
</style>
