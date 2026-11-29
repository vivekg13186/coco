<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import type { DockviewApi, DockviewGroupPanel } from 'dockview-vue'

// Buttons at the right of each group's tab strip: float / dock back, maximize / restore.
const props = defineProps<{ group: DockviewGroupPanel; containerApi: DockviewApi }>()

const tick = ref(0)
const subs = [
  props.containerApi.onDidMaximizedGroupChange(() => tick.value++),
  props.group.api.onDidLocationChange(() => tick.value++),
]
onBeforeUnmount(() => subs.forEach(s => s.dispose()))

const maximized = computed(() => (tick.value, props.group.api.isMaximized()))
const floating = computed(() => (tick.value, props.group.api.location.type === 'floating'))

function toggleMax() {
  if (maximized.value) props.group.api.exitMaximized()
  else props.group.api.maximize()
}

function toggleFloat() {
  if (floating.value) {
    props.group.api.moveTo({ position: 'right' })
  } else {
    props.containerApi.addFloatingGroup(props.group, { width: 760, height: 520, x: 80, y: 60 })
  }
}
</script>

<template>
  <div class="group-actions">
    <button v-if="!maximized" type="button" class="ga-btn" :title="floating ? 'Dock this group' : 'Float this group'"
            :aria-label="floating ? 'Dock this group' : 'Float this group'" @click="toggleFloat">
      <i :class="floating ? 'pi pi-sign-in' : 'pi pi-clone'" />
    </button>
    <button v-if="!floating" type="button" class="ga-btn" :title="maximized ? 'Restore (Alt+M)' : 'Maximize (Alt+M)'"
            :aria-label="maximized ? 'Restore group' : 'Maximize group'" @click="toggleMax">
      <i :class="maximized ? 'pi pi-window-minimize' : 'pi pi-window-maximize'" />
    </button>
  </div>
</template>

<style scoped>
.group-actions {
  display: flex;
  align-items: center;
  gap: 2px;
  height: 100%;
  padding: 0 6px;
}
.ga-btn {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 2px;
  background: transparent;
  color: var(--p-text-muted-color);
  cursor: pointer;
}
.ga-btn:hover {
  background: var(--p-content-hover-background);
  color: var(--p-text-color);
}
.ga-btn i { font-size: 12px; }
</style>
