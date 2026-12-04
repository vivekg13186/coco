<script setup lang="ts">
// "Add an action": this workflow's steps and flows, imported workflows, and every recipe step. Or a new Python step.
import { computed, ref, watch } from 'vue'
import type { Catalog, CatalogEntry, NewStep } from '~/types/visual'
import { PY_NAME, RESERVED, actionLook, firstLine, signatureText } from '~/utils/visual'

const props = defineProps<{ visible: boolean; catalog: Catalog; currentFlow: string; taken: Set<string> }>()
const emit = defineEmits<{ 'update:visible': [boolean]; pick: [string]; newStep: [NewStep] }>()

const search = ref('')
const mode = ref<'pick' | 'new'>('pick')
watch(() => props.visible, (v) => { if (v) { search.value = ''; mode.value = 'pick' } })

interface Item { callee: string; member: string; entry: CatalogEntry }
const groups = computed(() => {
  const q = search.value.trim().toLowerCase()
  const out = new Map<string, Item[]>()
  for (const [callee, entry] of Object.entries(props.catalog)) {
    if (callee === props.currentFlow) continue
    const [alias, member] = callee.includes('.') ? callee.split('.') as [string, string] : ['', callee]
    if (q && !callee.toLowerCase().includes(q) && !(entry.doc ?? '').toLowerCase().includes(q)) continue
    const g = !alias ? 'This workflow' : entry.source === 'recipe' ? `Recipe · ${alias}` : `Workflow · ${alias}`
    out.set(g, [...(out.get(g) ?? []), { callee, member, entry }])
  }
  return [...out.entries()].sort(([a], [b]) => order(a) - order(b) || a.localeCompare(b))
})
function order(g: string) {
  return g === 'This workflow' ? 0 : g.startsWith('Workflow') ? 1 : 2
}

function pick(callee: string) {
  emit('pick', callee)
  emit('update:visible', false)
}

// ---------------------------------------------------------------- new Python step
const stepName = ref('')
const stepInputs = ref('')
const stepReturns = ref('')
const stepDoc = ref('')
const nameError = computed(() => {
  const n = stepName.value.trim()
  if (!n) return 'Give the step a name'
  if (!PY_NAME.test(n) || RESERVED.has(n)) return 'Use a Python name like resize_image'
  if (props.taken.has(n) || props.catalog[n]) return `\`${n}\` is already used`
  return null
})
const parsedInputs = computed(() => stepInputs.value.split(',').map(s => s.trim()).filter(Boolean).map((s) => {
  const [n, t] = s.split(':').map(x => x.trim())
  return { name: n ?? '', type: t ?? '' }
}))
const inputsError = computed(() => parsedInputs.value.find(p => !PY_NAME.test(p.name)) ? 'Write inputs like: path: str, width: int' : null)
function createStep() {
  if (nameError.value || inputsError.value) return
  emit('newStep', { name: stepName.value.trim(), params: parsedInputs.value, returns: stepReturns.value.trim(),
    doc: stepDoc.value.trim() || undefined })
  stepName.value = ''; stepInputs.value = ''; stepReturns.value = ''; stepDoc.value = ''
  emit('update:visible', false)
}
</script>

<template>
  <Dialog :visible="visible" modal header="Add an action" :style="{ width: '38rem' }" :dismissable-mask="true"
          @update:visible="v => emit('update:visible', v)">
    <SelectButton v-model="mode" :options="[{ label: 'Choose an action', value: 'pick' }, { label: 'New Python step', value: 'new' }]"
                  option-label="label" option-value="value" :allow-empty="false" size="small" class="mode" />
    <template v-if="mode === 'pick'">
      <IconField class="search">
        <InputIcon class="pi pi-search" />
        <InputText v-model="search" placeholder="Search steps, flows and recipes" size="small" class="w-full" autofocus />
      </IconField>
      <div class="list">
        <template v-for="[g, items] in groups" :key="g">
          <div class="group">{{ g }}</div>
          <button v-for="it in items" :key="it.callee" type="button" class="item" :data-callee="it.callee"
                  @click="pick(it.callee)">
            <div class="row gap">
              <span class="ic" :style="{ background: actionLook(it.entry, it.callee).color }"><i :class="actionLook(it.entry, it.callee).icon" /></span>
              <span class="name">{{ it.member }}</span>
              <span class="mono muted sig">{{ signatureText(it.entry.inputs) }}</span>
              <Tag v-if="it.entry.kind === 'flow'" value="flow" severity="secondary" class="mini" />
            </div>
            <div v-if="firstLine(it.entry.doc)" class="doc">{{ firstLine(it.entry.doc) }}</div>
          </button>
        </template>
        <div v-if="!groups.length" class="muted pad">Nothing matches “{{ search }}”.</div>
      </div>
    </template>
    <div v-else class="new">
      <p class="muted small">Adds a <code>@step</code> function with your inputs to the code, and a card that calls it.
        Write its body in Code view.</p>
      <label class="lbl">Name</label>
      <InputText v-model="stepName" size="small" class="mono" placeholder="resize_image" :invalid="!!stepName && !!nameError" />
      <label class="lbl">Inputs</label>
      <InputText v-model="stepInputs" size="small" class="mono" placeholder="path: str, width: int" :invalid="!!inputsError" />
      <label class="lbl">Returns</label>
      <InputText v-model="stepReturns" size="small" class="mono" placeholder='str   or   {"path": str, "size": int}' />
      <label class="lbl">What it does</label>
      <InputText v-model="stepDoc" size="small" placeholder="Resize an image to a width" />
      <small v-if="stepName && (nameError || inputsError)" class="err">{{ nameError || inputsError }}</small>
      <div class="row end">
        <Button label="Create step" icon="pi pi-plus" size="small" :disabled="!!nameError || !!inputsError" @click="createStep" />
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.mode {
  margin-bottom: 0.75rem;
}
.search {
  margin-bottom: 0.5rem;
}
.w-full {
  width: 100%;
}
.list {
  max-height: 55vh;
  overflow: auto;
}
.group {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--p-text-muted-color);
  padding: 0.65rem 0.25rem 0.2rem;
}
.item {
  display: block;
  width: 100%;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  padding: 0.4rem 0.5rem;
  border-radius: 2px;
  cursor: pointer;
}
.item:hover,
.item:focus-visible {
  background: var(--p-content-hover-background);
}
.gap {
  gap: 0.5rem;
}
.ic {
  width: 1.3rem;
  height: 1.3rem;
  border-radius: 2px;
  display: inline-grid;
  place-items: center;
  color: #fff;
  flex: 0 0 auto;
}
.ic i {
  font-size: 0.65rem;
}
.name {
  font-weight: 600;
}
.sig {
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.doc {
  font-size: 12px;
  color: var(--p-text-muted-color);
  margin-left: 1.8rem;
}
.mini {
  font-size: 10px;
  padding: 0 0.3rem;
}
.new {
  display: flex;
  flex-direction: column;
  gap: 0.3rem;
}
.lbl {
  font-size: 12px;
  font-weight: 600;
  margin-top: 0.3rem;
}
.end {
  justify-content: flex-end;
  margin-top: 0.6rem;
}
.err {
  color: var(--p-red-500);
}
.pad {
  padding: 0.75rem;
}
.small {
  font-size: 12.5px;
}
</style>
