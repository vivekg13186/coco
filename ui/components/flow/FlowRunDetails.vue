<script setup lang="ts">
// What one card did in a run: inputs, outputs, error, logs and timing, one execution at a time.
import { computed, ref, watch } from 'vue'
import type { CardExec } from '~/utils/runOverlay'

const props = defineProps<{ execs: CardExec[]; loopNames: Record<string, string> }>()
const i = ref(0)
watch(() => props.execs.length, (n) => { if (i.value >= n) i.value = Math.max(0, n - 1) })
const ex = computed(() => props.execs[i.value] ?? null)
const where = computed(() => {
  const e = ex.value
  if (!e) return ''
  return Object.entries(e.iters).map(([id, n]) => `${props.loopNames[id] ?? 'item'} #${n + 1}`).join(' · ')
})
const json = (v: unknown) => JSON.stringify(v, null, 2)
const hasValue = (v: unknown) => v !== undefined && v !== null && !(typeof v === 'object' && !Object.keys(v as object).length)
</script>

<template>
  <div class="rd">
    <div v-if="!ex" class="muted small">This card did not run in the selected iteration.</div>
    <template v-else>
      <div class="row rd-head">
        <StatusTag :status="ex.status" />
        <span v-if="ex.duration_ms != null" class="muted small">{{ ex.duration_ms }} ms</span>
        <span v-if="where" class="muted small">{{ where }}</span>
        <span class="grow" />
        <template v-if="execs.length > 1">
          <Button icon="pi pi-angle-left" text size="small" :disabled="i === 0" aria-label="Previous run of this card" @click="i--" />
          <span class="small">{{ i + 1 }} / {{ execs.length }}</span>
          <Button icon="pi pi-angle-right" text size="small" :disabled="i >= execs.length - 1" aria-label="Next run of this card" @click="i++" />
        </template>
      </div>
      <div v-if="ex.error" class="rd-error">
        <i class="pi pi-times-circle" /> {{ ex.error.message ?? json(ex.error) }}
      </div>
      <div v-if="hasValue(ex.input)" class="rd-sec">
        <div class="rd-lbl">Inputs</div>
        <pre class="rd-json">{{ json(ex.input) }}</pre>
      </div>
      <div v-if="hasValue(ex.output)" class="rd-sec">
        <div class="rd-lbl">Outputs</div>
        <pre class="rd-json">{{ json(ex.output) }}</pre>
      </div>
      <div v-if="ex.logs.length" class="rd-sec">
        <div class="rd-lbl">Logs</div>
        <div v-for="l in ex.logs" :key="l.seq" class="rd-log" :class="`lv-${l.level}`">
          <span class="lv">{{ l.level }}</span> {{ l.message }}
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.rd {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}
.rd-head {
  gap: 0.5rem;
  min-height: 1.8rem;
}
.grow {
  flex: 1 1 auto;
}
.small {
  font-size: 12px;
}
.rd-lbl {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--p-text-muted-color);
  margin-bottom: 0.15rem;
}
.rd-json {
  margin: 0;
  max-height: 14rem;
  overflow: auto;
  font-size: 12px;
  padding: 0.4rem 0.5rem;
  background: var(--p-content-hover-background);
  border-radius: 2px;
  white-space: pre-wrap;
  word-break: break-word;
}
.rd-error {
  color: var(--p-red-600);
  font-size: 12.5px;
  background: color-mix(in srgb, var(--p-red-500) 8%, transparent);
  padding: 0.4rem 0.5rem;
  border-radius: 2px;
  white-space: pre-wrap;
}
.rd-log {
  font-size: 12px;
  font-family: var(--mono, ui-monospace, monospace);
  white-space: pre-wrap;
}
.lv {
  display: inline-block;
  min-width: 3.5rem;
  color: var(--p-text-muted-color);
}
.lv-warning .lv,
.lv-warn .lv {
  color: var(--p-amber-600);
}
.lv-error .lv {
  color: var(--p-red-600);
}
</style>
