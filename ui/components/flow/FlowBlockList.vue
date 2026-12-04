<script setup lang="ts">
// A column of cards with ⊕ between them. Cards can be dragged (by their grip) within and between lists.
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import Sortable from 'sortablejs'
import type { Block } from '~/types/visual'

const props = withDefaults(defineProps<{ blocks: Block[]; inLoop?: boolean; emptyText?: string }>(),
  { inLoop: false, emptyText: 'Add an action' })
const { openInsert } = useFlowBuilder()

type ListEl = HTMLElement & { __blocks?: Block[] }
const el = ref<ListEl | null>(null)
let sortable: Sortable | null = null

watch(() => props.blocks, (b) => { if (el.value) el.value.__blocks = b }, { immediate: false })

onMounted(() => {
  const root = el.value!
  root.__blocks = props.blocks
  sortable = Sortable.create(root, {
    group: 'coco-flow-cards',
    handle: '.drag-handle',
    draggable: '.card-wrap',
    animation: 120,
    forceFallback: true,
    fallbackOnBody: true,
    swapThreshold: 0.6,
    emptyInsertThreshold: 24,
    onEnd(evt) {
      const from = evt.from as ListEl
      const to = evt.to as ListEl
      const oldI = evt.oldDraggableIndex
      const newI = evt.newDraggableIndex
      if (oldI === undefined || newI === undefined || (from === to && oldI === newI)) return
      // put the DOM back as it was; Vue re-renders from the arrays
      const item = evt.item
      item.parentElement?.removeChild(item)
      const siblings = from.querySelectorAll(':scope > .card-wrap')
      from.insertBefore(item, siblings[oldI] ?? from.querySelector(':scope > .list-end'))
      const src = from.__blocks
      const dst = to.__blocks
      if (!src || !dst) return
      const [moved] = src.splice(oldI, 1)
      if (moved) dst.splice(newI, 0, moved)
    },
  })
})
onBeforeUnmount(() => sortable?.destroy())
</script>

<template>
  <div ref="el" class="block-list" :class="{ empty: !blocks.length }">
    <div v-for="(b, i) in blocks" :key="b.id" class="card-wrap">
      <div class="connector">
        <button type="button" class="add-btn" :aria-label="`Insert before card ${i + 1}`"
                @click="openInsert(blocks, i, inLoop, $event)"><i class="pi pi-plus" /></button>
      </div>
      <FlowBlockCard :block="b" :in-loop="inLoop" />
    </div>
    <div class="list-end connector" :class="{ solo: !blocks.length }">
      <button v-if="blocks.length" type="button" class="add-btn" aria-label="Add a card at the end"
              @click="openInsert(blocks, blocks.length, inLoop, $event)"><i class="pi pi-plus" /></button>
      <Button v-else :label="emptyText" icon="pi pi-plus" size="small" outlined class="empty-add"
              @click="openInsert(blocks, 0, inLoop, $event)" />
    </div>
  </div>
</template>

<style scoped>
.block-list {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  min-height: 2.5rem;
}
.connector {
  position: relative;
  display: flex;
  justify-content: center;
  height: 2rem;
}
.connector::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 50%;
  border-left: 1.5px solid var(--p-content-border-color);
}
.list-end.solo {
  height: auto;
  padding: 0.5rem 0;
}
.list-end.solo::before {
  display: none;
}
.card-wrap:first-child > .connector {
  height: 1.4rem;
}
.add-btn {
  position: relative;
  z-index: 1;
  align-self: center;
  width: 1.35rem;
  height: 1.35rem;
  border-radius: 50%;
  border: 1px solid var(--p-content-border-color);
  background: var(--p-content-background);
  color: var(--p-text-muted-color);
  display: grid;
  place-items: center;
  cursor: pointer;
  padding: 0;
  opacity: 0.75;
}
.add-btn i {
  font-size: 0.6rem;
}
.add-btn:hover,
.add-btn:focus-visible {
  opacity: 1;
  color: var(--p-primary-color);
  border-color: var(--p-primary-color);
}
.empty-add {
  border-style: dashed;
}
:deep(.sortable-ghost) {
  opacity: 0.35;
}
</style>
