<script setup lang="ts">
import { computed } from 'vue'
import type { DockviewPanelApi } from 'dockview-vue'
import { VIEWS } from '~/composables/useTabs'

// One tab in a dock group: icon, title, unsaved dot and a close button (middle-click closes too).
const props = defineProps<{ api: DockviewPanelApi }>()
const dock = useTabs()

const tab = computed(() => dock.tabForPanel(props.api.id))
const view = computed(() => VIEWS.find(v => v.id === props.api.id))
const title = computed(() => tab.value?.title ?? view.value?.title ?? props.api.title ?? '')
const icon = computed(() => (tab.value || view.value) ? dock.iconFor(props.api.id) : 'pi pi-file')
const dirty = computed(() => !!tab.value?.dirty)

function close() {
  dock.closePanel(props.api.id)
}
</script>

<template>
  <div class="dock-tab" :title="title" @mousedown.middle.prevent="close" @auxclick.prevent>
    <i :class="icon" class="dt-icon" />
    <span class="dt-title">{{ title }}</span>
    <button type="button" class="dt-close" :class="{ dirty }" :aria-label="`Close ${title}`"
            :title="dirty ? 'Unsaved changes. Close (Alt+W)' : 'Close (Alt+W)'"
            @pointerdown.stop @mousedown.stop @click.stop="close">
      <span v-if="dirty" class="dt-dot">●</span>
      <i class="pi pi-times" />
    </button>
  </div>
</template>

<style scoped>
.dock-tab {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  height: 100%;
  padding: 0 0.15rem 0 0.35rem;
  max-width: 16rem;
  font-weight: 600;
  user-select: none;
}
.dt-icon {
  font-size: 12px;
  opacity: 0.85;
}
.dt-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dt-close {
  display: inline-grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: 2px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  opacity: 0;
  padding: 0;
}
.dt-close i {
  font-size: 9px;
  grid-area: 1 / 1;
}
.dt-dot {
  grid-area: 1 / 1;
  font-size: 10px;
  color: var(--p-primary-color);
}
.dt-close.dirty { opacity: 1; }
.dt-close.dirty i { opacity: 0; }
.dt-close.dirty:hover .dt-dot { opacity: 0; }
.dt-close.dirty:hover i { opacity: 1; }
.dock-tab:hover .dt-close,
:global(.dv-active-tab) .dt-close { opacity: 1; }
.dt-close:hover { background: var(--p-content-hover-background); }
</style>
