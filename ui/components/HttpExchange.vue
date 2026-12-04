<script setup lang="ts">
// One HTTP call in detail: general info, request and response headers, bodies, copy as cURL.
import { computed, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import type { HttpCall } from '~/utils/http'
import { contentType, formatMs, formatSize, outcome, prettyBody, splitUrl, toCurl } from '~/utils/http'

const props = withDefaults(defineProps<{ call: HttpCall; compact?: boolean }>(), { compact: false })
const emit = defineEmits<{ locate: [number] }>()
const toast = useToast()

const tab = ref(props.call.error ? 'headers' : 'response')
const raw = ref(false)
const url = computed(() => splitUrl(props.call.url))
const reqCt = computed(() => contentType(props.call.request_headers))
const resCt = computed(() => contentType(props.call.response_headers))
const reqBody = computed(() => raw.value ? (props.call.request_body?.text ?? '') : prettyBody(props.call.request_body, reqCt.value))
const resBody = computed(() => raw.value ? (props.call.response_body?.text ?? '') : prettyBody(props.call.response_body, resCt.value))

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text)
    toast.add({ severity: 'success', summary: `Copied ${what}`, detail: what === 'cURL' ? 'Masked values (***) need filling in.' : undefined, life: 2500 })
  } catch {
    toast.add({ severity: 'warn', summary: 'Could not copy', life: 2500 })
  }
}
</script>

<template>
  <div class="hx" :class="{ compact }">
    <div class="hx-head row">
      <span class="method mono">{{ call.method }}</span>
      <span class="status mono" :class="`o-${outcome(call)}`">{{ call.error ? 'failed' : `${call.status} ${call.reason ?? ''}` }}</span>
      <span class="mono hx-url grow" :title="call.url">{{ call.url }}</span>
      <Button v-tooltip.top="'Copy as cURL'" icon="pi pi-copy" label="cURL" text size="small" @click="copy(toCurl(call), 'cURL')" />
      <Button v-if="!compact" v-tooltip.top="'Show in Events'" icon="pi pi-list" text size="small" aria-label="Show in Events"
              @click="emit('locate', call.seq)" />
    </div>
    <div v-if="call.error" class="hx-error"><i class="pi pi-times-circle" /> {{ call.error }}</div>
    <Tabs v-model:value="tab" class="hx-tabs">
      <TabList>
        <Tab value="headers">Headers</Tab>
        <Tab value="request">Request<span v-if="call.request_body?.size" class="muted small"> · {{ formatSize(call.request_body.size) }}</span></Tab>
        <Tab value="response" :disabled="!call.response_body">Response<span v-if="call.response_body?.size" class="muted small"> · {{ formatSize(call.response_body.size) }}</span></Tab>
      </TabList>
      <TabPanels class="hx-panels">
        <TabPanel value="headers">
          <div class="sec">General</div>
          <table class="kv">
            <tr><th>URL</th><td class="mono">{{ call.url }}</td></tr>
            <tr v-if="call.final_url"><th>Redirected to</th><td class="mono">{{ call.final_url }}</td></tr>
            <tr><th>Method</th><td class="mono">{{ call.method }}</td></tr>
            <tr><th>Status</th><td class="mono">{{ call.error ? '—' : `${call.status} ${call.reason ?? ''}` }}</td></tr>
            <tr><th>Time</th><td>{{ formatMs(call.duration_ms) }}</td></tr>
            <tr v-if="call.step"><th>Step</th><td class="mono">{{ call.step }} <span class="muted">({{ call.path }})</span></td></tr>
          </table>
          <template v-if="url.query.length">
            <div class="sec">Query parameters</div>
            <table class="kv"><tr v-for="([k, v], i) in url.query" :key="i"><th class="mono">{{ k }}</th><td class="mono">{{ v }}</td></tr></table>
          </template>
          <template v-if="call.response_headers">
            <div class="sec">Response headers</div>
            <table class="kv"><tr v-for="(v, k) in call.response_headers" :key="k"><th class="mono">{{ k }}</th><td class="mono">{{ v }}</td></tr></table>
          </template>
          <div class="sec">Request headers</div>
          <table class="kv"><tr v-for="(v, k) in call.request_headers" :key="k"><th class="mono">{{ k }}</th><td class="mono">{{ v }}</td></tr></table>
        </TabPanel>
        <TabPanel value="request">
          <div class="body-bar row">
            <span class="muted small">{{ reqCt || 'no content type' }}</span>
            <span class="grow" />
            <SelectButton v-if="call.request_body?.text" :model-value="raw ? 'Raw' : 'Pretty'" :options="['Pretty', 'Raw']" size="small"
                          :allow-empty="false" @update:model-value="(v: string) => raw = v === 'Raw'" />
            <Button v-if="call.request_body?.text" icon="pi pi-copy" text size="small" aria-label="Copy request body"
                    @click="copy(call.request_body.text!, 'request body')" />
          </div>
          <pre v-if="call.request_body?.text" class="body mono">{{ reqBody }}</pre>
          <div v-else class="muted small pad">{{ call.request_body?.note ?? 'No request body.' }}</div>
          <div v-if="call.request_body?.truncated" class="muted small pad">Cut at the capture limit.</div>
        </TabPanel>
        <TabPanel value="response">
          <div class="body-bar row">
            <span class="muted small">{{ resCt || 'no content type' }}</span>
            <span class="grow" />
            <SelectButton v-if="call.response_body?.text" :model-value="raw ? 'Raw' : 'Pretty'" :options="['Pretty', 'Raw']" size="small"
                          :allow-empty="false" @update:model-value="(v: string) => raw = v === 'Raw'" />
            <Button v-if="call.response_body?.text" icon="pi pi-copy" text size="small" aria-label="Copy response body"
                    @click="copy(call.response_body!.text!, 'response body')" />
          </div>
          <pre v-if="call.response_body?.text" class="body mono">{{ resBody }}</pre>
          <div v-else class="muted small pad">{{ call.response_body?.note ?? 'Empty response.' }}<template v-if="call.response_body?.size"> · {{ formatSize(call.response_body.size) }}</template></div>
          <div v-if="call.response_body?.truncated" class="muted small pad">Cut at the capture limit ({{ formatSize(call.response_body.size) }} in all).</div>
        </TabPanel>
      </TabPanels>
    </Tabs>
  </div>
</template>

<style scoped>
.hx {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
}
.hx.compact {
  height: auto;
}
.hx-head {
  gap: 0.5rem;
  padding: 0.35rem 0.6rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.grow {
  flex: 1 1 auto;
  min-width: 0;
}
.method {
  font-weight: 700;
  font-size: 12px;
}
.status {
  white-space: nowrap;
  font-size: 12px;
  font-weight: 600;
}
.o-ok { color: var(--p-green-600); }
.o-redirect { color: var(--p-blue-600); }
.o-client { color: var(--p-amber-600); }
.o-server, .o-error { color: var(--p-red-600); }
.hx-url {
  font-size: 12px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hx-error {
  color: var(--p-red-600);
  background: color-mix(in srgb, var(--p-red-500) 8%, transparent);
  padding: 0.4rem 0.6rem;
  font-size: 12.5px;
}
.hx-tabs {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.hx-panels {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 0.25rem 0.6rem 0.6rem;
}
.compact .hx-panels {
  max-height: 22rem;
}
:deep(.hx-tabs .p-tab) {
  padding: 0.35rem 0.7rem;
  font-size: 12.5px;
}
.sec {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--p-text-muted-color);
  margin: 0.6rem 0 0.2rem;
}
.kv {
  border-collapse: collapse;
  width: 100%;
  font-size: 12px;
}
.kv th {
  text-align: left;
  font-weight: 600;
  vertical-align: top;
  padding: 0.15rem 0.75rem 0.15rem 0;
  white-space: nowrap;
  width: 1%;
  color: var(--p-text-muted-color);
}
.kv td {
  padding: 0.15rem 0;
  word-break: break-all;
}
.body-bar {
  gap: 0.4rem;
  margin: 0.35rem 0;
}
.body {
  margin: 0;
  padding: 0.5rem 0.6rem;
  font-size: 12px;
  background: var(--p-content-hover-background);
  border-radius: 2px;
  white-space: pre-wrap;
  word-break: break-word;
}
.small {
  font-size: 12px;
}
.pad {
  padding: 0.5rem 0;
}
</style>
