<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { DockviewVue, themeLightSpaced } from 'dockview-vue'
import type { DockviewReadyEvent } from 'dockview-vue'
import { VIEWS, attach } from '~/composables/useTabs'
import type { Health } from '~/types/api'

const tabs = { ...useTabs(), attach }
const dark = useDark()
const envs = useEnvs()
const confirm = useConfirm()
const health = ref<Health | null>(null)
const offline = ref(false)
let timer: ReturnType<typeof setInterval> | null = null
const { signals } = useSignals()
watch(() => signals.runs, () => setTimeout(ping, 300))

// closing a tab with unsaved changes asks first
tabs.setCloseGuard(tab => new Promise<boolean>((resolve) => {
  confirm.require({
    group: 'close-tab',
    header: `Close ${tab.title}?`,
    message: 'It has unsaved changes that will be lost.',
    icon: 'pi pi-exclamation-triangle',
    acceptProps: { label: 'Discard changes', severity: 'danger' },
    rejectProps: { label: 'Keep editing', severity: 'secondary', text: true },
    accept: () => resolve(true),
    reject: () => resolve(false),
    onHide: () => resolve(false),
  })
}))

async function ping() {
  try {
    health.value = await api.health()
    offline.value = false
  } catch {
    offline.value = true
  }
}

function onKey(e: KeyboardEvent) {
  // Alt+W closes the active panel (Ctrl/Cmd+W belongs to the browser); Alt+M maximizes / restores its group
  if (!e.altKey || e.ctrlKey || e.metaKey) return
  if (e.code === 'KeyW') {
    e.preventDefault()
    e.stopPropagation()
    tabs.close(tabs.state.active)
  } else if (e.code === 'KeyM') {
    e.preventDefault()
    e.stopPropagation()
    tabs.toggleMaximize()
  }
}

onMounted(() => {
  ping()
  timer = setInterval(ping, 10_000)
  window.addEventListener('keydown', onKey, true)
  window.addEventListener('beforeunload', beforeUnload)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  window.removeEventListener('keydown', onKey, true)
  window.removeEventListener('beforeunload', beforeUnload)
})

function beforeUnload(e: BeforeUnloadEvent) {
  if (tabs.state.tabs.some(t => t.dirty)) {
    e.preventDefault()
    e.returnValue = ''
  }
}

// ---------------------------------------------------------------- dock
const theme = computed(() => ({ ...themeLightSpaced, colorScheme: dark.value ? 'dark' as const : 'light' as const, gap: 6 }))

function onReady(e: DockviewReadyEvent) {
  tabs.attach(e.api)
}

const viewMenu = ref<any>(null)
const viewItems = computed(() => [
  { label: 'Views', items: VIEWS.map(v => ({ label: v.title, icon: v.icon, command: () => tabs.openView(v.id) })) },
  {
    label: 'Layout',
    items: [
      { label: 'Side by side', icon: 'pi pi-pause', command: () => tabs.applyPreset('side') },
      { label: 'All in one tab strip', icon: 'pi pi-folder', command: () => tabs.applyPreset('tabs') },
      { label: 'Maximize / restore group', icon: 'pi pi-window-maximize', command: () => tabs.toggleMaximize() },
      { label: 'Float active panel', icon: 'pi pi-clone', command: () => tabs.floatActive() },
      { label: 'Reset layout', icon: 'pi pi-refresh', command: () => tabs.resetLayout() },
    ],
  },
  {
    label: 'Open items',
    items: [
      { label: 'New workflow', icon: 'pi pi-plus', command: () => tabs.openNewWorkflow() },
      { label: 'New schedule', icon: 'pi pi-calendar-plus', command: () => tabs.openNewSchedule() },
      { label: 'Close all items', icon: 'pi pi-times', disabled: !tabs.state.tabs.length, command: () => tabs.closeAll() },
    ],
  },
])
</script>

<template>
  <div class="shell">
    <header class="topbar row">
      <span class="logo"><span class="dot" />coco</span>
      <span class="muted small">workflow engine</span>
      <Button label="View" icon="pi pi-th-large" text size="small" severity="secondary" class="view-btn"
              aria-haspopup="true" aria-controls="view-menu" @click="viewMenu?.toggle($event)" />
      <Menu id="view-menu" ref="viewMenu" :model="viewItems" popup />
      <Button v-tooltip.bottom="'New workflow'" icon="pi pi-plus" text rounded size="small" severity="secondary"
              aria-label="New workflow" @click="tabs.openNewWorkflow()" />
      <span class="grow" />
      <label class="row small muted env-pick" for="env-select">
        <i class="pi pi-sliders-h" /> Environment
        <Select v-model="envs.state.selected" input-id="env-select" :options="envs.options.value" option-label="label"
                option-value="value" size="small" class="env-select" />
      </label>
      <span v-if="offline" class="row small engine down"><i class="pi pi-circle-fill" /> engine offline</span>
      <span v-else-if="health" class="row small engine up" :title="`coco-server ${health.version} · core ${health.coco_core}`">
        <i class="pi pi-circle-fill" /> {{ health.active_runs }}/{{ health.max_runs }} running
      </span>
      <Button v-tooltip.bottom="dark ? 'Light mode' : 'Dark mode'" :icon="dark ? 'pi pi-sun' : 'pi pi-moon'" text rounded
              size="small" @click="dark = !dark" />
    </header>

    <div class="coco-dock">
      <DockviewVue :theme="theme" class="dock" style="position: absolute; inset: 0; height: auto" @ready="onReady">
        <template #panel-workflows><div class="dock-pane"><WorkflowsTab /></div></template>
        <template #panel-runs><div class="dock-pane"><RunHistoryTab /></div></template>
        <template #panel-schedulers><div class="dock-pane"><SchedulersTab /></div></template>
        <template #panel-recipes><div class="dock-pane"><RecipesTab /></div></template>
        <template #panel-environments><div class="dock-pane"><EnvironmentsTab /></div></template>
        <template #panel-notes><div class="dock-pane"><NotesTab /></div></template>
        <template #panel-workflow="{ api }">
          <div class="dock-pane">
            <WorkflowEditor v-if="tabs.tabForPanel(api.id)" :key="tabs.tabForPanel(api.id)!.panelId" :tab="tabs.tabForPanel(api.id)!" />
          </div>
        </template>
        <template #panel-run="{ api }">
          <div class="dock-pane">
            <RunViewer v-if="tabs.tabForPanel(api.id)" :key="tabs.tabForPanel(api.id)!.id" :tab="tabs.tabForPanel(api.id)!" />
          </div>
        </template>
        <template #panel-schedule="{ api }">
          <div class="dock-pane">
            <ScheduleEditor v-if="tabs.tabForPanel(api.id)" :key="tabs.tabForPanel(api.id)!.panelId" :tab="tabs.tabForPanel(api.id)!" />
          </div>
        </template>
        <template #defaultTab="{ api }"><DockTab :api="api" /></template>
        <template #rightHeaderActions="{ group, containerApi }">
          <DockGroupActions :group="group" :container-api="containerApi" />
        </template>
        <template #watermark>
          <div class="watermark">
            <div class="wm-logo"><span class="dot" />coco</div>
            <p class="muted">Everything is closed. Open a view:</p>
            <div class="wm-actions">
              <Button v-for="v in VIEWS" :key="v.id" :label="v.title" :icon="v.icon" size="small" severity="secondary" outlined
                      @click="tabs.openView(v.id)" />
            </div>
            <Button label="Reset layout" icon="pi pi-refresh" text size="small" @click="tabs.resetLayout()" />
          </div>
        </template>
      </DockviewVue>
    </div>

    <Toast position="bottom-right" />
    <ConfirmDialog />
    <ConfirmDialog group="close-tab" />
  </div>
</template>

<style scoped>
.shell {
  height: 100%;
  display: flex;
  flex-direction: column;
}
/* title bar: a dark band in both themes, like a desktop app's title bar */
.topbar {
  --tb-bg: var(--p-surface-800);
  --tb-fg: var(--p-surface-0);
  --tb-muted: var(--p-surface-400);
  --tb-hover: rgba(255, 255, 255, 0.1);
  --tb-border: rgba(255, 255, 255, 0.14);
  /* PrimeVue controls inside the bar follow its colours */
  --p-button-text-secondary-color: var(--tb-fg);
  --p-button-text-secondary-hover-background: var(--tb-hover);
  --p-button-text-secondary-active-background: rgba(255, 255, 255, 0.16);
  --p-button-text-primary-color: var(--tb-fg);
  --p-button-text-primary-hover-background: var(--tb-hover);
  --p-button-text-primary-active-background: rgba(255, 255, 255, 0.16);
  --p-select-background: rgba(255, 255, 255, 0.06);
  --p-select-border-color: var(--tb-border);
  --p-select-hover-border-color: rgba(255, 255, 255, 0.3);
  --p-select-color: var(--tb-fg);
  --p-select-dropdown-color: var(--tb-muted);
  --p-text-muted-color: var(--tb-muted);
  padding: 0.35rem 1rem;
  min-height: 46px;
  box-sizing: border-box;
  background: var(--tb-bg);
  color: var(--tb-fg);
  border-bottom: 1px solid var(--p-surface-950);
  position: relative;
  z-index: 3;
}
.app-dark .topbar {
  --tb-bg: color-mix(in srgb, var(--p-primary-color) 14%, var(--p-surface-900));
  border-bottom-color: var(--p-surface-700);
}
.topbar .muted {
  color: var(--tb-muted);
}
.logo {
  font-weight: 800;
  font-size: 16px;
  letter-spacing: -0.02em;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--p-primary-color);
}
.view-btn { margin-left: 0.75rem; }
.small { font-size: 12px; }
.engine i { font-size: 8px; }
.env-pick { margin-right: 0.75rem; }
.env-select { min-width: 11rem; }
.engine.up i { color: var(--p-green-400); }
.engine.up { color: var(--tb-fg); }
.engine.down { color: var(--p-red-300); }
.logo { color: var(--tb-fg); }
.coco-dock {
  flex: 1 1 auto;
  min-height: 0;
  position: relative;
}
.dock {
  position: absolute;
  inset: 0;
}
.watermark {
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.75rem;
  background: var(--p-content-background);
}
.wm-logo {
  font-weight: 800;
  font-size: 22px;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.wm-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  justify-content: center;
}
.panel-pad { padding: 1rem; }
</style>
