import { reactive } from 'vue'
import type { DockviewApi, IDockviewPanel } from 'dockview-vue'

// The dock: every view is a dockview panel that can be tabbed, split, floated or maximized.
// - views: Workflows, Run History, Schedulers, Environments, Notes (one of each, reopen from the View menu)
// - items: workflow editors (`wf:<id>`), run viewers (`run:<id>`), schedule editors (`sch:<id>`)
// The layout is saved to localStorage and restored on load. Components keep using the item API
// (open / close / setTitle / setDirty / rekey) and never talk to dockview directly.

export type TabKind = 'wf' | 'run' | 'sch'
export type ViewId = 'workflows' | 'runs' | 'schedulers' | 'recipes' | 'environments' | 'notes'

export const VIEWS: { id: ViewId; title: string; icon: string }[] = [
  { id: 'workflows', title: 'Workflows', icon: 'pi pi-sitemap' },
  { id: 'runs', title: 'Run History', icon: 'pi pi-list' },
  { id: 'schedulers', title: 'Schedulers', icon: 'pi pi-calendar-clock' },
  { id: 'recipes', title: 'Recipes', icon: 'pi pi-box' },
  { id: 'environments', title: 'Environments', icon: 'pi pi-sliders-h' },
  { id: 'notes', title: 'Notes', icon: 'pi pi-book' },
]
export const FIXED_TABS = VIEWS.map(v => v.id)

export interface EditorTab {
  key: string       // `wf:<id>`; changes when a new workflow is saved (see rekey)
  panelId: string   // the dockview panel id; never changes
  kind: TabKind
  id: string
  title: string
  dirty: boolean
  params?: Record<string, unknown>
}

interface DockState {
  tabs: EditorTab[]
  active: string        // key of the active item or id of the active view
  ready: boolean
}

const LAYOUT_KEY = 'coco.layout.v1'
const COMPONENT: Record<TabKind, string> = { wf: 'workflow', run: 'run', sch: 'schedule' }
const KIND_ICON: Record<TabKind, string> = { wf: 'pi pi-file-edit', run: 'pi pi-history', sch: 'pi pi-calendar' }

const state = reactive<DockState>({ tabs: [], active: 'workflows', ready: false })
let dock: DockviewApi | null = null
let closeGuard: ((tab: EditorTab) => Promise<boolean>) | null = null
let saveTimer: ReturnType<typeof setTimeout> | null = null
// read once at startup: the URL is rewritten as soon as panels become active
const initialLink = (() => {
  try { return new URL(window.location.href).searchParams.get('tab') } catch { return null }
})()
let pendingOpen: [TabKind, string, string, Record<string, unknown> | undefined][] = []

// ---------------------------------------------------------------- lookups
function find(key: string) {
  return state.tabs.find(t => t.key === key)
}

export function tabForPanel(panelId: string) {
  return state.tabs.find(t => t.panelId === panelId)
}

export function iconFor(panelId: string): string {
  const view = VIEWS.find(v => v.id === panelId)
  if (view) return view.icon
  const t = tabForPanel(panelId)
  return t ? KIND_ICON[t.kind] : 'pi pi-file'
}

function isView(id: string): id is ViewId {
  return (FIXED_TABS as string[]).includes(id)
}

export function isOpen(key: string) {
  return isView(key) ? !!dock?.getPanel(key) : !!find(key)
}

// ---------------------------------------------------------------- placement
/** Where a new item goes: next to items of the same kind, else next to other items, else right of the views. */
function positionFor(kind: TabKind) {
  if (!dock) return undefined
  const active = dock.activePanel
  const items = state.tabs.filter(t => dock!.getPanel(t.panelId))
  const sameKind = items.filter(t => t.kind === kind)
  const activeTab = active ? tabForPanel(active.id) : undefined
  // a run started from an editor opens beside it, in the run group if there is one
  if (kind === 'run' && !sameKind.length && activeTab?.kind === 'wf') {
    return { referencePanel: active!.id, direction: 'right' as const }
  }
  if (activeTab && activeTab.kind === kind) return { referenceGroup: active!.group, direction: 'within' as const }
  const ref = sameKind.at(-1) ?? items.at(-1)
  if (ref) return { referencePanel: ref.panelId, direction: 'within' as const }
  const view = dock.panels.find(p => isView(p.id))
  if (view) return { referencePanel: view.id, direction: 'right' as const }
  return undefined
}

function addItemPanel(tab: EditorTab, inactive = false) {
  if (!dock) return
  const firstItem = !state.tabs.some(t => t !== tab && dock!.getPanel(t.panelId))
  const position = positionFor(tab.kind)
  const panel = dock.addPanel({
    id: tab.panelId,
    component: COMPONENT[tab.kind],
    title: tab.title,
    params: { kind: tab.kind, id: tab.id, title: tab.title },
    position,
    inactive,
  })
  // first editor next to the views: give it most of the width
  if (firstItem && position && 'direction' in position && position.direction === 'right') {
    const left = dock.getPanel((position as { referencePanel: string }).referencePanel)?.group
    const total = (dock as unknown as { width: number }).width
    if (left && total > 900) left.api.setSize({ width: Math.max(360, Math.round(total * 0.38)) })
  }
  return panel
}

// ---------------------------------------------------------------- item API (used by components)
export function open(kind: TabKind, id: string, title: string, params?: Record<string, unknown>) {
  const key = `${kind}:${id}`
  if (!dock) {
    pendingOpen.push([kind, id, title, params])
    return key
  }
  const existing = find(key)
  if (existing) {
    if (params) existing.params = { ...existing.params, ...params }
    const panel = dock.getPanel(existing.panelId)
    if (panel) {
      panel.api.setActive()
      return key
    }
    addItemPanel(existing)
    return key
  }
  const tab: EditorTab = { key, panelId: key, kind, id, title, dirty: false, params }
  state.tabs.push(tab)
  addItemPanel(tab)
  return key
}

let newCounter = 0
export function openNewWorkflow(params?: Record<string, unknown>) {
  newCounter += 1
  return open('wf', `new-${Date.now()}-${newCounter}`, 'New workflow', params)
}

export function openNewSchedule(params?: Record<string, unknown>) {
  newCounter += 1
  return open('sch', `new-${Date.now()}-${newCounter}`, 'New schedule', params)
}

/** Show a view (Workflows, Run History, ...), reopening it if it was closed. */
export function openView(id: ViewId) {
  if (!dock) return
  const panel = dock.getPanel(id)
  if (panel) {
    panel.api.setActive()
    return
  }
  const view = VIEWS.find(v => v.id === id)!
  const other = dock.panels.find(p => isView(p.id))
  dock.addPanel({
    id,
    component: id,
    title: view.title,
    position: other ? { referencePanel: other.id, direction: 'within' } : { direction: 'left' },
  })
}

export async function close(key: string, force = false) {
  if (isView(key)) {
    dock?.getPanel(key)?.api.close()
    return
  }
  const tab = find(key)
  if (!tab) return
  if (tab.dirty && !force && closeGuard && !(await closeGuard(tab))) return
  const panel = dock?.getPanel(tab.panelId)
  if (panel) panel.api.close()
  else removeTab(tab)
}

/** Close the panel with this dockview id (from a tab's close button). */
export function closePanel(panelId: string) {
  const tab = tabForPanel(panelId)
  return close(tab ? tab.key : panelId)
}

function removeTab(tab: EditorTab) {
  const i = state.tabs.indexOf(tab)
  if (i >= 0) state.tabs.splice(i, 1)
}

export function setTitle(key: string, title: string) {
  const t = find(key)
  if (!t || t.title === title) return
  t.title = title
  const panel = dock?.getPanel(t.panelId)
  if (panel) {
    panel.api.setTitle(title)
    panel.api.updateParameters({ kind: t.kind, id: t.id, title })
  }
}

export function setDirty(key: string, dirty: boolean) {
  const t = find(key)
  if (t && t.dirty !== dirty) t.dirty = dirty
}

/** A new workflow got its id on first save: same panel, new key. */
export function rekey(oldKey: string, kind: TabKind, id: string, title: string) {
  const t = find(oldKey)
  if (!t) return
  const key = `${kind}:${id}`
  const clash = find(key)
  if (clash && clash !== t) {
    dock?.getPanel(clash.panelId)?.api.close()
    removeTab(clash)
  }
  t.key = key
  t.id = id
  if (state.active === oldKey) {
    state.active = key
    syncUrl()
  }
  t.title = ''
  setTitle(key, title)
}

/** Close every open item; items with unsaved changes ask first (one by one). */
export async function closeAll() {
  for (const t of [...state.tabs]) await close(t.key)
}

export function setCloseGuard(fn: (tab: EditorTab) => Promise<boolean>) {
  closeGuard = fn
}

// ---------------------------------------------------------------- layouts
function addViews() {
  if (!dock) return
  let first: string | null = null
  for (const v of VIEWS) {
    if (dock.getPanel(v.id)) continue
    dock.addPanel({
      id: v.id,
      component: v.id,
      title: v.title,
      position: first ? { referencePanel: first, direction: 'within' } : undefined,
      inactive: !!first,
    })
    first ??= v.id
  }
  dock.getPanel('workflows')?.api.setActive()
}

export type LayoutPreset = 'side' | 'tabs'

/** Rearrange without closing anything: `side` = views on the left, items on the right; `tabs` = one tab strip. */
export function applyPreset(preset: LayoutPreset) {
  if (!dock) return
  if (dock.hasMaximizedGroup()) dock.exitMaximizedGroup()
  const activeId = dock.activePanel?.id
  addViews()
  const home = dock.getPanel('workflows')!.group
  for (const v of VIEWS) {
    const p = dock.getPanel(v.id)
    if (p && p.group !== home) p.api.moveTo({ group: home, position: 'center', skipSetActive: true })
  }
  const items = state.tabs.map(t => dock!.getPanel(t.panelId)).filter((p): p is IDockviewPanel => !!p)
  if (preset === 'tabs') {
    for (const p of items) if (p.group !== home) p.api.moveTo({ group: home, position: 'center', skipSetActive: true })
  } else if (items.length) {
    const [first, ...rest] = items
    first!.api.moveTo({ group: home, position: 'right', skipSetActive: true })
    const right = first!.group
    for (const p of rest) if (p.group !== right) p.api.moveTo({ group: right, position: 'center', skipSetActive: true })
    const total = (dock as unknown as { width: number }).width
    if (total > 900) home.api.setSize({ width: Math.max(360, Math.round(total * 0.38)) })
  }
  if (activeId) dock.getPanel(activeId)?.api.setActive()
  saveNow()
}

export function resetLayout() {
  applyPreset('side')
}

export function toggleMaximize() {
  if (!dock) return
  if (dock.hasMaximizedGroup()) dock.exitMaximizedGroup()
  else if (dock.activePanel) dock.maximizeGroup(dock.activePanel)
}

export function floatActive() {
  if (!dock?.activePanel) return
  dock.addFloatingGroup(dock.activePanel, { width: 720, height: 480 })
}

function saveNow() {
  if (!dock) return
  try {
    localStorage.setItem(LAYOUT_KEY, JSON.stringify(dock.toJSON()))
  } catch { /* storage unavailable or layout not serializable */ }
}

function scheduleSave() {
  if (saveTimer) clearTimeout(saveTimer)
  saveTimer = setTimeout(saveNow, 250)
}

function syncUrl() {
  try {
    const url = new URL(window.location.href)
    if (state.active === 'workflows') url.searchParams.delete('tab')
    else url.searchParams.set('tab', state.active)
    window.history.replaceState(null, '', url.toString())
  } catch { /* not in a browser */ }
}


/** Rebuild the item list from the panels dockview restored. */
function adoptPanels() {
  state.tabs = []
  for (const p of dock!.panels) {
    if (isView(p.id)) continue
    const prm = (p.params ?? {}) as { kind?: TabKind; id?: string; title?: string }
    if (!prm.kind || !prm.id || prm.id.startsWith('new-')) {
      p.api.close() // unsaved new workflows and unknown panels do not survive a reload
      continue
    }
    state.tabs.push({ key: `${prm.kind}:${prm.id}`, panelId: p.id, kind: prm.kind, id: prm.id, title: prm.title ?? p.title ?? prm.id, dirty: false })
  }
}

function onActive(panel: IDockviewPanel | undefined) {
  if (!panel) return
  state.active = tabForPanel(panel.id)?.key ?? panel.id
  syncUrl()
}

/** Called once by the page when dockview is ready. */
export function attach(api: DockviewApi) {
  dock = api
  let restored = false
  try {
    const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY) || 'null')
    if (saved) {
      api.fromJSON(saved)
      adoptPanels()
      restored = api.panels.length > 0
    }
  } catch {
    api.clear()
    state.tabs = []
  }
  if (!restored) addViews()

  api.onDidActivePanelChange(e => onActive(e.panel))
  api.onDidRemovePanel((panel) => {
    const t = tabForPanel(panel.id)
    if (t) removeTab(t)
  })
  api.onDidLayoutChange(scheduleSave)
  window.addEventListener('beforeunload', saveNow)

  // deep link: ?tab=wf:<id> | run:<id> | <view> (after dockview has settled the restored layout)
  setTimeout(() => openDeepLink(initialLink), 0)
  for (const args of pendingOpen) open(...args)
  pendingOpen = []
  onActive(api.activePanel)
  state.ready = true
}

function openDeepLink(want: string | null) {
  if (!dock) return
  try {
    if (want) {
      const [kind, ...rest] = want.split(':')
      const id = rest.join(':')
      if (isView(want)) openView(want)
      else if ((kind === 'wf' || kind === 'run' || kind === 'sch') && id && !find(want)) open(kind, id, id)
      else if (find(want)) dock.getPanel(find(want)!.panelId)?.api.setActive()
    }
  } catch { /* ignore */ }
}

export function useTabs() {
  return {
    state, open, openNewWorkflow, openNewSchedule, openView, close, closePanel, closeAll, setTitle, setDirty, rekey, setCloseGuard,
    isOpen, applyPreset, resetLayout, toggleMaximize, floatActive, tabForPanel, iconFor,
  }
}

export const useDock = useTabs
