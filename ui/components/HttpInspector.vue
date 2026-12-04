<script setup lang="ts">
// The run's Network tab: every HTTP call its steps made, like a browser's network panel.
import { computed, ref, watch } from 'vue'
import type { CocoEvent } from '~/types/api'
import type { HttpCall } from '~/utils/http'
import { formatMs, formatSize, httpCalls, isFailure, outcome, splitUrl } from '~/utils/http'

const props = defineProps<{ events: CocoEvent[]; live?: boolean }>()
const emit = defineEmits<{ locate: [number] }>()

const calls = computed(() => httpCalls(props.events))
const search = ref('')
const onlyFailed = ref(false)
const methods = computed(() => [...new Set(calls.value.map(c => c.method))].sort())
const method = ref<string | null>(null)
const shown = computed(() => {
  const q = search.value.trim().toLowerCase()
  return calls.value.filter(c => (!onlyFailed.value || isFailure(c)) && (!method.value || c.method === method.value)
    && (!q || c.url.toLowerCase().includes(q) || (c.step ?? '').toLowerCase().includes(q)
      || String(c.status ?? '').includes(q)))
})
const failed = computed(() => calls.value.filter(isFailure).length)
const totalMs = computed(() => calls.value.reduce((a, c) => a + c.duration_ms, 0))
const selectedSeq = ref<number | null>(null)
const selected = computed<HttpCall | null>(() => shown.value.find(c => c.seq === selectedSeq.value) ?? null)
watch(shown, (list) => {
  if (selectedSeq.value === null || !list.some(c => c.seq === selectedSeq.value)) {
    selectedSeq.value = (list.find(isFailure) ?? list[0])?.seq ?? null
  }
}, { immediate: true })

function onKey(e: KeyboardEvent) {
  const i = shown.value.findIndex(c => c.seq === selectedSeq.value)
  if (e.key === 'ArrowDown' && i < shown.value.length - 1) { selectedSeq.value = shown.value[i + 1]!.seq; e.preventDefault() }
  if (e.key === 'ArrowUp' && i > 0) { selectedSeq.value = shown.value[i - 1]!.seq; e.preventDefault() }
}
</script>

<template>
  <div class="hi">
    <div class="hi-bar row">
      <IconField>
        <InputIcon class="pi pi-search" />
        <InputText v-model="search" placeholder="Filter by URL, step or status" size="small" />
      </IconField>
      <Select v-model="method" :options="methods" placeholder="All methods" show-clear size="small" class="hi-method" />
      <label class="row small" for="hi-failed"><ToggleSwitch v-model="onlyFailed" input-id="hi-failed" /> Failed only</label>
      <span class="grow" />
      <span class="small muted">{{ calls.length }} call{{ calls.length === 1 ? '' : 's' }}<template v-if="failed"> · <span class="bad">{{ failed }} failed</span></template> · {{ formatMs(totalMs) }}</span>
    </div>
    <Splitter class="hi-split" :gutter-size="4">
      <SplitterPanel :size="50" :min-size="30" class="hi-left">
        <div class="hi-head row mono">
          <span class="c-method">method</span><span class="c-status">status</span><span class="grow path-h">path</span>
          <span class="c-step">step</span><span class="c-size">size</span><span class="c-time">time</span>
        </div>
        <div class="hi-list" tabindex="0" @keydown="onKey">
          <div v-for="c in shown" :key="c.seq" class="hi-row row" :class="{ sel: c.seq === selectedSeq, bad: isFailure(c) }"
               :title="c.url" @click="selectedSeq = c.seq">
            <span class="c-method mono">{{ c.method }}</span>
            <span class="c-status mono" :class="`o-${outcome(c)}`">{{ c.error ? 'error' : c.status }}</span>
            <span class="grow ellipsis mono">{{ splitUrl(c.url).path }}<span class="muted">{{ splitUrl(c.url).query.length ? '?…' : '' }}</span></span>
            <span class="c-step ellipsis muted">{{ c.step }}</span>
            <span class="c-size muted">{{ formatSize(c.response_body?.size) }}</span>
            <span class="c-time muted">{{ formatMs(c.duration_ms) }}</span>
          </div>
          <div v-if="!calls.length" class="muted pad">
            {{ live ? 'No HTTP calls yet.' : 'This run made no HTTP calls.' }} Requests that steps make with
            <code>requests</code> show up here, with secrets masked.
          </div>
          <div v-else-if="!shown.length" class="muted pad">No calls match the filters.</div>
        </div>
      </SplitterPanel>
      <SplitterPanel :size="50" :min-size="30" class="hi-right">
        <HttpExchange v-if="selected" :key="selected.seq" :call="selected" @locate="s => emit('locate', s)" />
        <div v-else class="muted pad">Select a call to see its headers and bodies.</div>
      </SplitterPanel>
    </Splitter>
  </div>
</template>

<style scoped>
.hi {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.hi-bar {
  gap: 0.6rem;
  padding: 0.4rem 0.75rem;
  border-bottom: 1px solid var(--p-content-border-color);
  flex-wrap: wrap;
}
.hi-method {
  width: 9rem;
}
.grow {
  flex: 1 1 auto;
  min-width: 0;
}
.hi-split {
  flex: 1 1 auto;
  min-height: 0;
  border: 0;
  border-radius: 0;
}
.hi-left,
.hi-right {
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.path-h {
  min-width: 6rem;
}
.hi-head {
  gap: 0.5rem;
  padding: 0.3rem 1rem 0.3rem 0.6rem;
  font-size: 11px;
  color: var(--p-text-muted-color);
  border-bottom: 1px solid var(--p-content-border-color);
}
.hi-list {
  flex: 1 1 auto;
  overflow: auto;
  outline: none;
}
.grow.ellipsis {
  min-width: 6rem;
}
.hi-row {
  gap: 0.5rem;
  padding: 0.3rem 1rem 0.3rem 0.6rem;
  font-size: 12.5px;
  cursor: pointer;
  border-bottom: 1px solid color-mix(in srgb, var(--p-content-border-color) 60%, transparent);
}
.hi-row:hover {
  background: var(--p-content-hover-background);
}
.hi-row.sel {
  background: color-mix(in srgb, var(--p-primary-color) 12%, transparent);
}
.hi-row.bad .c-method,
.hi-row.bad .grow {
  color: var(--p-red-600);
}
.c-method {
  width: 3.2rem;
  flex: 0 0 auto;
  font-weight: 600;
}
.c-status {
  width: 2.6rem;
  flex: 0 0 auto;
  font-weight: 600;
}
.c-step {
  width: 6.5rem;
  flex: 0 0 auto;
}
.c-size {
  width: 3.8rem;
  flex: 0 0 auto;
  text-align: right;
}
.c-time {
  width: 3.8rem;
  white-space: nowrap;
  flex: 0 0 auto;
  text-align: right;
}
.o-ok { color: var(--p-green-600); }
.o-redirect { color: var(--p-blue-600); }
.o-client { color: var(--p-amber-600); }
.o-server, .o-error { color: var(--p-red-600); }
.bad {
  color: var(--p-red-600);
}
.ellipsis {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.small {
  font-size: 12px;
}
.pad {
  padding: 0.85rem;
}
</style>
