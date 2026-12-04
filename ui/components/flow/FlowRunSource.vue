<script setup lang="ts">
// Loads a run and follows its events; renders nothing. Keyed by run id in the builder.
import { onMounted, watch } from 'vue'
import type { CocoEvent, Run } from '~/types/api'

const props = defineProps<{ runId: string }>()
const emit = defineEmits<{ update: [{ run: Run | null; events: CocoEvent[]; error: string | null }] }>()
const { run, events, error, load } = useRunStream(props.runId)
onMounted(load)
watch([run, events, error], () => emit('update', { run: run.value, events: events.value, error: error.value }),
  { immediate: true })
</script>

<template><span hidden /></template>
