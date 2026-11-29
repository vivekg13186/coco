<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { useToast } from 'primevue/usetoast'
import type { Schedule } from '~/types/api'

// All schedules: what runs, when (in plain English), the next and the last run, an enabled switch.
const toast = useToast()
const confirm = useConfirm()
const { open, openNewSchedule } = useTabs()
const { signals, bump } = useSignals()

const rows = ref<Schedule[]>([])
const loading = ref(false)
const search = ref('')
const schedulerOn = ref(true)
const now = ref(Date.now())
let timer: ReturnType<typeof setInterval> | null = null

const filtered = computed(() => {
  const s = search.value.trim().toLowerCase()
  if (!s) return rows.value
  return rows.value.filter(x => [x.name, x.description, x.workflow, x.flow, x.summary, x.trigger]
    .some(v => v.toLowerCase().includes(s)))
})

async function load() {
  loading.value = true
  try {
    const r = await api.listSchedules()
    rows.value = r.items
    schedulerOn.value = r.scheduler
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Could not load schedules', detail: e.message, life: 5000 })
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  load()
  // keep "in 5 min" fresh, and pick up runs the scheduler started
  timer = setInterval(() => {
    now.value = Date.now()
    if (rows.value.some(r => r.enabled && r.next_run_at && Date.parse(r.next_run_at) <= now.value)) load()
  }, 15_000)
})
onBeforeUnmount(() => timer && clearInterval(timer))
watch(() => [signals.schedules, signals.runs], load)

function edit(s: Schedule) {
  open('sch', s.id, s.name)
}

async function toggle(s: Schedule, enabled: boolean) {
  try {
    const u = await api.updateSchedule(s.id, { enabled })
    Object.assign(s, u)
    bump('schedules')
  } catch (e: any) {
    toast.add({ severity: 'error', summary: enabled ? 'Could not enable' : 'Could not disable', detail: e.message, life: 6000 })
    s.enabled = !enabled
  }
}

async function runNow(s: Schedule) {
  try {
    const r = await api.runSchedule(s.id)
    bump('runs')
    open('run', r.id, `Run · ${s.workflow}.${s.flow} · ${clock(r.queued_at)}`)
    load()
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Run not started', detail: e.message, life: 6000 })
  }
}

function remove(s: Schedule) {
  confirm.require({
    header: `Delete ${s.name}?`,
    message: 'The schedule stops and is removed. Its past runs stay in Run History.',
    icon: 'pi pi-trash',
    acceptProps: { label: 'Delete', severity: 'danger' },
    rejectProps: { label: 'Cancel', severity: 'secondary', text: true },
    accept: async () => {
      try {
        await api.deleteSchedule(s.id)
        useTabs().close(`sch:${s.id}`, true)
        bump('schedules')
        load()
      } catch (e: any) {
        toast.add({ severity: 'error', summary: 'Could not delete', detail: e.message, life: 6000 })
      }
    },
  })
}

function openRun(s: Schedule) {
  if (s.last_run_id) open('run', s.last_run_id, `Run · ${s.workflow}.${s.flow}`)
}
</script>

<template>
  <div class="tab-root">
    <Toolbar class="tab-toolbar">
      <template #start>
        <div class="row">
          <Button label="New schedule" icon="pi pi-plus" size="small" @click="openNewSchedule()" />
          <Button v-tooltip.bottom="'Refresh'" icon="pi pi-refresh" size="small" text :loading="loading" @click="load" />
        </div>
      </template>
      <template #end>
        <IconField>
          <InputIcon class="pi pi-search" />
          <InputText v-model="search" placeholder="Search schedules" size="small" />
        </IconField>
      </template>
    </Toolbar>
    <Message v-if="!schedulerOn" severity="warn" class="off-msg" icon="pi pi-pause-circle">
      The scheduler is off in this engine (started with <code>--no-scheduler</code> or <code>COCO_SCHEDULER=0</code>),
      so schedules will not start runs. <b>Run now</b> still works.
    </Message>

    <DataTable :value="filtered" data-key="id" size="small" striped-rows scrollable scroll-height="flex"
               :loading="loading" class="grow-table" @row-dblclick="e => edit(e.data)">
      <template #empty>
        <div class="empty">
          No schedules yet. Click <b>New schedule</b> to run a flow on a timetable: every few minutes, daily at
          09:00, on weekdays, or once at a set time.
        </div>
      </template>
      <Column header="On" style="width: 4.5rem">
        <template #body="{ data }">
          <ToggleSwitch :model-value="data.enabled" :aria-label="`Enable ${data.name}`"
                        @update:model-value="v => toggle(data, v)" @click.stop />
        </template>
      </Column>
      <Column field="name" header="Name" sortable style="min-width: 11rem">
        <template #body="{ data }">
          <a class="link" @click="edit(data)">{{ data.name }}</a>
          <div v-if="data.description" class="muted small ellipsis">{{ data.description }}</div>
        </template>
      </Column>
      <Column header="Runs" style="min-width: 10rem">
        <template #body="{ data }">
          <span class="mono small">{{ data.workflow }}<span class="muted">.</span>{{ data.flow }}</span>
          <div class="muted small">
            <i class="pi pi-sliders-h tiny" />
            {{ data.env === null ? 'default environment' : data.env === '' ? 'no environment' : data.env }}
            <i v-if="data.env_missing" v-tooltip.bottom="'This environment was deleted'" class="pi pi-exclamation-triangle warn" />
          </div>
        </template>
      </Column>
      <Column header="When" style="min-width: 14rem">
        <template #body="{ data }">
          <div>{{ data.summary }}</div>
          <div class="muted small mono">{{ data.trigger }} · {{ data.timezone }}</div>
        </template>
      </Column>
      <Column header="Next run" sortable sort-field="next_run_at" style="min-width: 10rem">
        <template #body="{ data }">
          <template v-if="data.enabled && data.next_run_at">
            <div>{{ inZone(data.next_run_at, data.timezone) }}</div>
            <div class="muted small">{{ until(data.next_run_at, now) }}</div>
          </template>
          <span v-else class="muted">{{ data.enabled ? '—' : 'paused' }}</span>
        </template>
      </Column>
      <Column header="Last run" style="min-width: 10rem">
        <template #body="{ data }">
          <div class="row">
            <a v-if="data.last_run_id && data.last_run_status" class="plain" @click="openRun(data)">
              <StatusTag :status="data.last_run_status" />
            </a>
            <span v-if="data.last_run_at" class="muted small">{{ ago(data.last_run_at, now) }}</span>
            <span v-else class="muted">never</span>
            <i v-if="data.last_message" v-tooltip.bottom="data.last_message" class="pi pi-info-circle note"
               :aria-label="data.last_message" />
          </div>
        </template>
      </Column>
      <Column header="" style="width: 9rem" body-class="actions">
        <template #body="{ data }">
          <Button v-tooltip.bottom="'Edit'" icon="pi pi-pencil" text rounded size="small" :aria-label="`Edit ${data.name}`" @click.stop="edit(data)" />
          <Button v-tooltip.bottom="'Run now'" icon="pi pi-play" text rounded size="small" severity="success"
                  :aria-label="`Run ${data.name} now`" @click.stop="runNow(data)" />
          <Button v-tooltip.bottom="'Delete'" icon="pi pi-trash" text rounded size="small" severity="danger"
                  :aria-label="`Delete ${data.name}`" @click.stop="remove(data)" />
        </template>
      </Column>
    </DataTable>
  </div>
</template>

<style scoped>
.tab-root {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.tab-toolbar {
  border: 0;
  border-bottom: 1px solid var(--p-content-border-color);
  border-radius: 0;
  padding: 0.5rem 1rem;
}
.off-msg {
  margin: 0.75rem 1rem 0;
}
.grow-table {
  flex: 1 1 auto;
  min-height: 0;
}
.link {
  font-weight: 600;
  cursor: pointer;
  color: var(--p-primary-color);
}
.plain {
  cursor: pointer;
}
.small {
  font-size: 12px;
}
.tiny {
  font-size: 10px;
}
.warn {
  color: var(--p-orange-500);
}
.note {
  color: var(--p-text-muted-color);
  cursor: help;
}
.empty {
  padding: 2rem 1rem;
  text-align: center;
  color: var(--p-text-muted-color);
}
.ellipsis {
  max-width: 22rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
:deep(.actions) {
  text-align: right;
  white-space: nowrap;
}
</style>
