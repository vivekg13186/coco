<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { useToast } from 'primevue/usetoast'
import type { EditorTab } from '~/composables/useTabs'
import type { Misfire, Overlap, Run, Schedule, SchedulePreview, Workflow } from '~/types/api'
import type { TriggerParts } from '~/utils/schedule'

// Edit one schedule: what runs (workflow, flow, input, environment), when (cron, interval or once, in a
// time zone, with a live preview of the next runs), what happens on overlap or a missed run, and its history.
const props = defineProps<{ tab: EditorTab }>()
const toast = useToast()
const confirm = useConfirm()
const dock = useTabs()
const envs = useEnvs()
const { signals, bump } = useSignals()

const isNew = computed(() => props.tab.id.startsWith('new-'))
const schedule = ref<Schedule | null>(null)
const workflows = ref<Workflow[]>([])
const zones = ref<string[]>([])
const loading = ref(true)
const saving = ref(false)

// form
const name = ref('')
const description = ref('')
const workflowId = ref<string | null>(null)
const flowName = ref<string | null>(null)
const parts = ref<TriggerParts>(defaultParts())
const timezone = ref(browserZone())
const envChoice = ref<string>(DEFAULT_ENV)
const enabled = ref(true)
const overlap = ref<Overlap>('skip')
const misfire = ref<Misfire>('run_once')
const input = ref<Record<string, any>>({})
const inputMode = ref<'Form' | 'JSON'>('Form')
const jsonText = ref('{}')
const jsonError = ref<string | null>(null)
const formValid = ref(true)
const savedSnapshot = ref('')

const trigger = computed(() => joinTrigger(parts.value))
const workflow = computed(() => workflows.value.find(w => w.id === workflowId.value) ?? null)
const flows = computed(() => workflow.value?.current_version?.flows ?? [])
const classes = computed(() => workflow.value?.current_version?.symbols?.classes ?? [])
const flow = computed(() => flows.value.find(f => f.name === flowName.value) ?? null)
const envOptions = computed(() => envs.options.value)

function envValue(env: string | null): string {
  return env === null ? DEFAULT_ENV : env === '' ? NO_ENV : env
}
function envBody(choice: string): string | null {
  return choice === DEFAULT_ENV ? null : choice === NO_ENV ? '' : choice
}

function snapshot() {
  return JSON.stringify([name.value.trim(), description.value, workflowId.value, flowName.value, trigger.value,
    timezone.value, envChoice.value, enabled.value, overlap.value, misfire.value, input.value])
}
const dirty = computed(() => !loading.value && snapshot() !== savedSnapshot.value)
watch(dirty, d => dock.setDirty(props.tab.key, d))

const problems = computed(() => {
  const out: string[] = []
  if (!name.value.trim()) out.push('Give the schedule a name')
  if (!workflowId.value) out.push('Pick a workflow')
  else if (!flowName.value) out.push('Pick a flow')
  if (preview.value && !preview.value.valid) out.push(preview.value.error ?? 'The trigger is not valid')
  if (inputMode.value === 'JSON' ? jsonError.value : !formValid.value) out.push('Fix the input')
  return out
})
const canSave = computed(() => !saving.value && !problems.value.length && (dirty.value || isNew.value))

// -- loading
async function loadSchedule() {
  if (isNew.value) return
  const s = await api.getSchedule(props.tab.id)
  schedule.value = s
  fill(s)
}

function fill(s: Schedule) {
  name.value = s.name
  description.value = s.description
  workflowId.value = s.workflow_id
  flowName.value = s.flow
  parts.value = splitTrigger(s.trigger, defaultParts())
  timezone.value = s.timezone
  envChoice.value = envValue(s.env)
  enabled.value = s.enabled
  overlap.value = s.overlap
  misfire.value = s.misfire
  input.value = { ...(s.input as Record<string, any>) }
  jsonText.value = JSON.stringify(input.value, null, 2)
  jsonError.value = null
  savedSnapshot.value = snapshot()
  dock.setTitle(props.tab.key, s.name)
}

onMounted(async () => {
  loading.value = true
  try {
    const [wfs, tz] = await Promise.all([api.listWorkflows(undefined, 1, 500), api.timezones(), envs.load()])
    workflows.value = wfs.items
    zones.value = tz.items.includes(timezone.value) ? tz.items : [timezone.value, ...tz.items]
    await loadSchedule()
    if (isNew.value) {
      const p = (props.tab.params ?? {}) as { workflow?: string; flow?: string }
      const wf = p.workflow ? workflows.value.find(w => w.name === p.workflow || w.id === p.workflow) : undefined
      if (wf) {
        workflowId.value = wf.id
        flowName.value = p.flow ?? null
      }
      envChoice.value = envs.state.selected
      savedSnapshot.value = ''
    }
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Could not load the schedule', detail: e.message, life: 6000 })
  } finally {
    loading.value = false
  }
  await loadHistory()
})

// a flow is picked: start its input from defaults (unless this schedule already has input for it)
watch(flow, (f, old) => {
  if (!f || loading.value && !isNew.value) return
  if (old && old.name === f.name) return
  if (schedule.value && schedule.value.flow === f.name && schedule.value.workflow_id === workflowId.value) {
    input.value = { ...(schedule.value.input as Record<string, any>) }
  } else {
    input.value = defaultInput(f.inputs, classes.value) as Record<string, any>
  }
  jsonText.value = JSON.stringify(input.value, null, 2)
  jsonError.value = null
})
watch(workflowId, (id, old) => {
  if (old && id !== old) flowName.value = flows.value.length === 1 ? flows.value[0]!.name : null
  else if (!flowName.value && flows.value.length === 1) flowName.value = flows.value[0]!.name
})

watch(inputMode, (m) => {
  if (m === 'JSON') jsonText.value = JSON.stringify(input.value, null, 2)
  else if (!jsonError.value) {
    try { input.value = JSON.parse(jsonText.value) } catch { /* keep form */ }
  }
})
function onJsonText(t: string) {
  jsonText.value = t
  try {
    const v = JSON.parse(t)
    if (typeof v !== 'object' || v === null || Array.isArray(v)) throw new Error('input must be a JSON object')
    input.value = v
    jsonError.value = null
  } catch (e: any) {
    jsonError.value = e.message
  }
}

// -- live preview of the trigger
const preview = ref<SchedulePreview | null>(null)
let previewTimer: ReturnType<typeof setTimeout> | null = null
let previewSeq = 0
watch([trigger, timezone], () => {
  if (previewTimer) clearTimeout(previewTimer)
  previewTimer = setTimeout(async () => {
    const mine = ++previewSeq
    try {
      const p = await api.previewSchedule(trigger.value, timezone.value, 5)
      if (mine === previewSeq) preview.value = p
    } catch { /* engine offline */ }
  }, 250)
}, { immediate: true })
onBeforeUnmount(() => previewTimer && clearTimeout(previewTimer))
const showLocal = computed(() => browserZone() !== timezone.value)

const onceDate = computed<Date | null>({
  get: () => wallDate(parts.value.once),
  set: (d) => { if (d) parts.value = { ...parts.value, once: wallText(d) } },
})

// -- history
const history = ref<Run[]>([])
const historyLoading = ref(false)
async function loadHistory() {
  if (isNew.value) return
  historyLoading.value = true
  try {
    history.value = (await api.listRuns({ schedule_id: props.tab.id, size: 25 })).items
  } catch { /* ignore */ } finally {
    historyLoading.value = false
  }
}
// keep the next-run time, last message and history current while the panel is open
async function refresh() {
  if (isNew.value || dirty.value || saving.value) return
  try {
    const s = await api.getSchedule(props.tab.id)
    schedule.value = s
    if (!dirty.value) fill(s)
  } catch { /* deleted or offline */ }
  loadHistory()
}
watch(() => [signals.runs, signals.schedules], refresh)
const tick = ref(Date.now())
const ticker = setInterval(() => {
  tick.value = Date.now()
  const nxt = schedule.value?.next_run_at
  if (nxt && Date.parse(nxt) <= tick.value) setTimeout(refresh, 1500)
}, 15_000)
onBeforeUnmount(() => clearInterval(ticker))

// -- actions
async function save() {
  if (!canSave.value) {
    if (problems.value.length) toast.add({ severity: 'warn', summary: 'Not saved', detail: problems.value[0], life: 4000 })
    return
  }
  saving.value = true
  const body = {
    name: name.value.trim(), description: description.value, workflow: workflowId.value!, flow: flowName.value!,
    trigger: trigger.value, timezone: timezone.value, env: envBody(envChoice.value), enabled: enabled.value,
    overlap: overlap.value, misfire: misfire.value, input: input.value,
  }
  try {
    const s = isNew.value ? await api.createSchedule(body) : await api.updateSchedule(schedule.value!.id, body)
    const wasNew = isNew.value
    schedule.value = s
    if (wasNew) dock.rekey(props.tab.key, 'sch', s.id, s.name)
    fill(s)
    bump('schedules')
    toast.add({ severity: 'success', summary: `Saved ${s.name}`,
      detail: s.enabled && s.next_run_at ? `Next run ${inZone(s.next_run_at, s.timezone)} (${until(s.next_run_at)})` : 'Paused',
      life: 3500 })
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Not saved', detail: e.message, life: 6000 })
  } finally {
    saving.value = false
  }
}

async function runNow() {
  if (!schedule.value) return
  try {
    const r = await api.runSchedule(schedule.value.id)
    bump('runs')
    bump('schedules')
    dock.open('run', r.id, `Run · ${schedule.value.workflow}.${schedule.value.flow} · ${clock(r.queued_at)}`)
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Run not started', detail: e.message, life: 6000 })
  }
}

function remove() {
  if (!schedule.value) return
  const s = schedule.value
  confirm.require({
    header: `Delete ${s.name}?`,
    message: 'The schedule stops and is removed. Its past runs stay in Run History.',
    icon: 'pi pi-trash',
    acceptProps: { label: 'Delete', severity: 'danger' },
    rejectProps: { label: 'Cancel', severity: 'secondary', text: true },
    accept: async () => {
      try {
        await api.deleteSchedule(s.id)
        bump('schedules')
        dock.close(props.tab.key, true)
      } catch (e: any) {
        toast.add({ severity: 'error', summary: 'Could not delete', detail: e.message, life: 6000 })
      }
    },
  })
}

function onKey(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    save()
  }
}

function openRun(r: Run) {
  dock.open('run', r.id, `Run · ${r.workflow_name}.${r.flow_name} · ${clock(r.queued_at)}`)
}

const MODES = [
  { label: 'Cron', value: 'cron', icon: 'pi pi-calendar' },
  { label: 'Interval', value: 'every', icon: 'pi pi-replay' },
  { label: 'Once', value: 'once', icon: 'pi pi-clock' },
]
const UNITS = [{ label: 'minutes', value: 'm' }, { label: 'hours', value: 'h' }, { label: 'days', value: 'd' }]
const OVERLAPS = [
  { label: 'Skip it', value: 'skip', help: 'If the previous run of this schedule is still going, this one is skipped.' },
  { label: 'Run anyway', value: 'allow', help: 'Runs may overlap.' },
]
const MISFIRES = [
  { label: 'Run once to catch up', value: 'run_once', help: 'One run as soon as the engine is back, however many were missed.' },
  { label: 'Skip missed runs', value: 'skip', help: 'Wait for the next planned time.' },
]
</script>

<template>
  <div class="sch-editor" tabindex="-1" @keydown="onKey">
    <header class="sch-head row">
      <i class="pi pi-calendar-clock head-icon" />
      <InputText v-model="name" size="small" class="name-input" placeholder="Schedule name" aria-label="Schedule name"
                 :invalid="!name.trim() && !loading" />
      <ToggleSwitch v-model="enabled" input-id="sch-enabled" />
      <label for="sch-enabled" class="small">{{ enabled ? 'Enabled' : 'Paused' }}</label>
      <Tag v-if="schedule?.enabled && schedule.next_run_at && !dirty" severity="info" class="next-tag"
           :value="`Next ${inZone(schedule.next_run_at, schedule.timezone)} · ${until(schedule.next_run_at, tick)}`" />
      <span class="grow" />
      <Button v-if="!isNew" icon="pi pi-trash" text size="small" severity="danger" aria-label="Delete schedule"
              v-tooltip.bottom="'Delete'" @click="remove" />
      <Button v-if="!isNew" label="Run now" icon="pi pi-play" size="small" severity="secondary" outlined
              :disabled="dirty" v-tooltip.bottom="dirty ? 'Save first' : 'Start a run now with this input'" @click="runNow" />
      <Button label="Save" icon="pi pi-save" size="small" :loading="saving" :disabled="!canSave"
              v-tooltip.bottom="problems[0] ?? 'Save (Ctrl/Cmd+S)'" @click="save" />
    </header>

    <div v-if="loading" class="pad muted"><i class="pi pi-spin pi-spinner" /> Loading…</div>
    <div v-else class="sch-body">
      <Message v-if="schedule?.last_message" severity="secondary" icon="pi pi-info-circle" class="span-all" size="small">
        {{ schedule.last_message }}
      </Message>

      <!-- WHEN -->
      <section class="card">
        <h3>When</h3>
        <SelectButton v-model="parts.mode" :options="MODES" option-label="label" option-value="value" :allow-empty="false"
                      size="small" aria-label="Trigger type">
          <template #option="{ option }"><i :class="option.icon" /> {{ option.label }}</template>
        </SelectButton>

        <div v-if="parts.mode === 'cron'" class="field">
          <label for="sch-cron">Cron expression <span class="muted">(minute hour day month weekday)</span></label>
          <InputText id="sch-cron" v-model="parts.cron" class="mono" placeholder="0 9 * * 1-5"
                     :invalid="!!preview && !preview.valid" />
          <div class="presets">
            <Button v-for="p in CRON_PRESETS" :key="p.cron" :label="p.label" size="small" text
                    :severity="parts.cron === p.cron ? 'primary' : 'secondary'" class="preset"
                    @click="parts = { ...parts, cron: p.cron }" />
          </div>
        </div>
        <div v-else-if="parts.mode === 'every'" class="field">
          <label for="sch-every">Every</label>
          <div class="row">
            <InputNumber v-model="parts.everyN" input-id="sch-every" :min="1" :max="100000" show-buttons size="small"
                         class="every-n" />
            <Select v-model="parts.everyUnit" :options="UNITS" option-label="label" option-value="value" size="small" />
          </div>
          <small class="muted">Counted from when the schedule was saved, then from each planned run.</small>
        </div>
        <div v-else class="field">
          <label for="sch-once">On</label>
          <DatePicker v-model="onceDate" input-id="sch-once" show-time hour-format="24" date-format="yy-mm-dd" show-icon
                      size="small" />
          <small class="muted">Runs once, then the schedule pauses itself.</small>
        </div>

        <div class="field">
          <label for="sch-tz">Time zone</label>
          <Select v-model="timezone" input-id="sch-tz" :options="zones" filter size="small" class="tz"
                  :virtual-scroller-options="{ itemSize: 34 }" />
        </div>

        <div class="preview" aria-live="polite">
          <template v-if="preview?.valid">
            <div class="summary"><i class="pi pi-check-circle ok" /> {{ preview.summary }}</div>
            <ol v-if="preview.next.length" class="next">
              <li v-for="t in preview.next" :key="t">
                <span>{{ inZone(t, timezone) }}</span>
                <span v-if="showLocal" class="muted small"> · {{ inZone(t, browserZone()) }} your time</span>
                <span class="muted small"> · {{ until(t) }}</span>
              </li>
            </ol>
            <div v-else class="muted small">No upcoming runs: this time is in the past.</div>
          </template>
          <div v-else-if="preview" class="err"><i class="pi pi-times-circle" /> {{ preview.error }}</div>
        </div>
      </section>

      <!-- WHAT -->
      <section class="card">
        <h3>What runs</h3>
        <div class="grid2">
          <div class="field">
            <label for="sch-wf">Workflow</label>
            <Select v-model="workflowId" input-id="sch-wf" :options="workflows" option-label="name" option-value="id"
                    placeholder="Workflow" filter size="small" />
          </div>
          <div class="field">
            <label for="sch-flow">Flow</label>
            <Select v-model="flowName" input-id="sch-flow" :options="flows" option-label="name" option-value="name"
                    placeholder="Flow" size="small" :disabled="!workflow" />
          </div>
        </div>
        <Message v-if="workflow && !workflow.current_version?.is_valid" severity="warn" size="small">
          This workflow has errors; scheduled runs won't start until they are fixed.
        </Message>
        <div class="field">
          <label for="sch-env">Environment</label>
          <Select v-model="envChoice" input-id="sch-env" :options="envOptions" option-label="label" option-value="value"
                  size="small" />
          <small v-if="schedule?.env_missing" class="warn-text">The environment this schedule used was deleted.</small>
        </div>
        <div class="field">
          <div class="row">
            <label class="grow">Input</label>
            <SelectButton v-model="inputMode" :options="['Form', 'JSON']" :allow-empty="false" size="small" />
          </div>
          <div v-if="!flow" class="muted small">Pick a flow to set its input.</div>
          <FlowInputForm v-else-if="inputMode === 'Form'" v-model="input" :params="flow.inputs" :classes="classes"
                         @update:valid="v => formValid = v" />
          <template v-else>
            <JsonView editable :text="jsonText" title="Input (JSON)" min-height="180px" @update:text="onJsonText" />
            <small v-if="jsonError" class="warn-text">{{ jsonError }}</small>
          </template>
        </div>
      </section>

      <!-- OPTIONS -->
      <section class="card">
        <h3>If a run is due while the previous one is still running</h3>
        <div v-for="o in OVERLAPS" :key="o.value" class="radio">
          <RadioButton v-model="overlap" :input-id="`ov-${o.value}`" :value="o.value" name="overlap" />
          <label :for="`ov-${o.value}`"><b>{{ o.label }}</b> <span class="muted">{{ o.help }}</span></label>
        </div>
        <h3>If runs were missed while the engine was stopped</h3>
        <div v-for="o in MISFIRES" :key="o.value" class="radio">
          <RadioButton v-model="misfire" :input-id="`mf-${o.value}`" :value="o.value" name="misfire" />
          <label :for="`mf-${o.value}`"><b>{{ o.label }}</b> <span class="muted">{{ o.help }}</span></label>
        </div>
        <div class="field">
          <label for="sch-desc">Description</label>
          <Textarea id="sch-desc" v-model="description" auto-resize rows="2" placeholder="What this schedule is for" />
        </div>
      </section>

      <!-- HISTORY -->
      <section v-if="!isNew" class="card span-all">
        <div class="row">
          <h3 class="grow">Recent runs</h3>
          <Button icon="pi pi-refresh" text rounded size="small" aria-label="Refresh runs" :loading="historyLoading" @click="loadHistory" />
        </div>
        <DataTable :value="history" size="small" data-key="id" class="history" @row-click="e => openRun(e.data)">
          <template #empty><span class="muted">No runs yet.</span></template>
          <Column header="Started">
            <template #body="{ data }">{{ dateTime(data.queued_at) }} <span class="muted small">· {{ ago(data.queued_at) }}</span></template>
          </Column>
          <Column header="Trigger"><template #body="{ data }"><Tag :value="data.trigger" severity="secondary" class="small-tag" /></template></Column>
          <Column header="Status"><template #body="{ data }"><StatusTag :status="data.status" /></template></Column>
          <Column header="Duration"><template #body="{ data }">{{ duration(data.duration_ms) }}</template></Column>
          <Column header="Env"><template #body="{ data }"><span class="muted">{{ data.env_name ?? '—' }}</span></template></Column>
        </DataTable>
      </section>
    </div>
  </div>
</template>

<style scoped>
.sch-editor {
  height: 100%;
  display: flex;
  flex-direction: column;
  outline: none;
}
.sch-head {
  flex-wrap: wrap;
  row-gap: 0.4rem;
  padding: 0.5rem 1rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.head-icon {
  color: var(--p-primary-color);
}
.name-input {
  font-weight: 700;
  flex: 0 1 15rem;
  min-width: 8rem;
}
.next-tag {
  font-weight: 500;
  min-width: 0;
  max-width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sch-body {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 1rem;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: 1rem;
  align-content: start;
}
.span-all {
  grid-column: 1 / -1;
}
.card {
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  padding: 0.9rem 1rem 1rem;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  min-width: 0;
}
h3 {
  margin: 0;
  font-size: 13px;
  font-weight: 700;
  text-transform: none;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  min-width: 0;
}
.field label {
  font-size: 12.5px;
  font-weight: 600;
}
.grid2 {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.75rem;
}
.presets {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
}
.preset {
  padding: 0.2rem 0.5rem;
  font-size: 12px;
}
.every-n {
  width: 9rem;
}
.tz {
  max-width: 22rem;
}
.preview {
  background: var(--p-surface-50);
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  padding: 0.6rem 0.8rem;
  min-height: 3rem;
}
.app-dark .preview {
  background: var(--p-surface-900);
}
.summary {
  font-weight: 600;
  margin-bottom: 0.35rem;
}
.ok {
  color: var(--p-green-500);
}
.err,
.warn-text {
  color: var(--p-red-500);
}
.err {
  font-size: 13px;
}
.next {
  margin: 0;
  padding-left: 1.25rem;
  font-size: 13px;
  line-height: 1.7;
  font-variant-numeric: tabular-nums;
}
.radio {
  display: flex;
  gap: 0.5rem;
  align-items: baseline;
  font-size: 13px;
}
.small {
  font-size: 12px;
}
.pad {
  padding: 1rem;
}
.history :deep(tr) {
  cursor: pointer;
}
</style>
