<script setup lang="ts">
// One value on a card: a plain text / on-off value, or a Python expression, with the dynamic content picker.
import { computed, ref } from 'vue'
import type { Arg } from '~/types/visual'
import { argExpr, argKind, insertValue, isLiteralArg } from '~/utils/visual'
import type { ScopeVar } from '~/utils/visual'

const props = withDefaults(defineProps<{
  modelValue: Arg | undefined
  type?: string
  scopeId: string
  placeholder?: string
  exprOnly?: boolean
  invalid?: boolean
}>(), { type: '', placeholder: '', exprOnly: false, invalid: false })
const emit = defineEmits<{ 'update:modelValue': [Arg | undefined] }>()

const { scope } = useFlowBuilder()
const kind = computed(() => props.exprOnly ? 'expr' : argKind(props.type))
const literal = computed(() => !props.exprOnly && kind.value !== 'expr' && (props.modelValue === undefined
  || isLiteralArg(props.modelValue) || !(props.modelValue.expr ?? '').trim()))

const text = computed({
  get: () => {
    const a = props.modelValue
    if (!a) return ''
    if (literal.value && typeof a.literal === 'string') return a.literal
    return argExpr(a)
  },
  set: (v: string) => emit('update:modelValue', literal.value ? { literal: v } : { expr: v }),
})
const bool = computed({
  get: () => props.modelValue?.literal === true,
  set: (v: boolean) => emit('update:modelValue', { literal: v }),
})

/** Switch between a plain value and a Python expression. */
function toggleMode() {
  const a = props.modelValue
  if (literal.value) {
    emit('update:modelValue', { expr: argExpr(a) })
    return
  }
  const e = (a?.expr ?? '').trim()
  if (kind.value === 'bool') {
    emit('update:modelValue', { literal: e === 'True' })
    return
  }
  let lit = e
  if (/^"(?:[^"\\]|\\.)*"$/.test(e)) {
    try { lit = JSON.parse(e) } catch { /* keep the text */ }
  } else if (/^'(?:[^'\\]|\\.)*'$/.test(e)) lit = e.slice(1, -1)
  emit('update:modelValue', { literal: lit })
}

const pop = ref<{ toggle: (e: Event) => void; hide: () => void } | null>(null)
const search = ref('')
const vars = computed<ScopeVar[]>(() => scope.value.get(props.scopeId) ?? [])
const groups = computed(() => {
  const q = search.value.trim().toLowerCase()
  const out = new Map<string, ScopeVar[]>()
  for (const v of vars.value) {
    if (q && !v.label.toLowerCase().includes(q) && !v.expr.toLowerCase().includes(q)) continue
    out.set(v.group, [...(out.get(v.group) ?? []), v])
  }
  return [...out.entries()]
})

function pick(v: ScopeVar) {
  emit('update:modelValue', insertValue(props.modelValue, v.expr))
  pop.value?.hide()
}
function openPicker(e: Event) {
  search.value = ''
  pop.value?.toggle(e)
}
</script>

<template>
  <div class="vf row" :class="{ invalid }">
    <ToggleSwitch v-if="literal && kind === 'bool'" v-model="bool" class="vf-switch" />
    <InputText v-else v-model="text" size="small" class="vf-input grow" :class="{ mono: !literal }"
               :placeholder="placeholder || (literal ? 'Enter a value' : 'Python expression')" :invalid="invalid" />
    <Button v-if="!exprOnly && kind !== 'expr'" v-tooltip.top="literal ? 'Use an expression' : 'Use a plain value'"
            :label="literal ? 'fx' : 'Aa'" text size="small" class="vf-btn mono" @click="toggleMode" />
    <Button v-tooltip.top="'Dynamic content'" icon="pi pi-bolt" text size="small" class="vf-btn"
            aria-label="Insert dynamic content" :disabled="!vars.length" @click="openPicker" />
    <Popover ref="pop" class="vf-pop">
      <div class="vf-pop-body">
        <InputText v-model="search" size="small" placeholder="Search dynamic content" class="w-full" autofocus />
        <div class="vf-list">
          <template v-for="[g, items] in groups" :key="g">
            <div class="vf-group">{{ g }}</div>
            <button v-for="v in items" :key="v.expr" type="button" class="vf-item" @click="pick(v)">
              <span class="vf-label">{{ v.label }}</span>
              <span class="vf-detail mono">{{ v.detail }}</span>
            </button>
          </template>
          <div v-if="!groups.length" class="muted small pad-s">Nothing to insert here.</div>
        </div>
      </div>
    </Popover>
  </div>
</template>

<style scoped>
.vf {
  gap: 0.15rem;
  align-items: center;
  min-width: 0;
}
.vf-input {
  min-width: 0;
  flex: 1 1 auto;
}
.vf-switch {
  margin: 0.25rem 0.5rem 0.25rem 0;
}
.grow {
  flex: 1 1 auto;
}
.vf-btn {
  flex: 0 0 auto;
  width: 1.9rem;
  padding: 0.25rem;
  font-size: 11.5px;
}
.vf-pop-body {
  width: 19rem;
}
.vf-list {
  max-height: 18rem;
  overflow: auto;
  margin-top: 0.4rem;
}
.vf-group {
  font-size: 10.5px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--p-text-muted-color);
  padding: 0.45rem 0.35rem 0.15rem;
}
.vf-item {
  display: flex;
  width: 100%;
  gap: 0.5rem;
  align-items: baseline;
  border: 0;
  background: none;
  color: inherit;
  text-align: left;
  padding: 0.3rem 0.4rem;
  border-radius: 2px;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
}
.vf-item:hover {
  background: var(--p-content-hover-background);
}
.vf-label {
  flex: 1 1 auto;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.vf-detail {
  font-size: 11px;
  color: var(--p-text-muted-color);
}
.w-full {
  width: 100%;
}
.pad-s {
  padding: 0.5rem;
}
.small {
  font-size: 12px;
}
</style>
