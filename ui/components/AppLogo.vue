<script setup lang="ts">
// Coco's mark: a flow that curves into a "c" — start, a step, and an end on one path.
withDefaults(defineProps<{ size?: number }>(), { size: 24 })
const id = `coco-logo-${Math.random().toString(36).slice(2, 8)}`
</script>

<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" role="img" aria-label="Coco" class="app-logo">
    <defs>
      <linearGradient :id="id" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#34d399" />
        <stop offset="1" stop-color="#047857" />
      </linearGradient>
    </defs>
    <rect width="32" height="32" rx="8" :fill="`url(#${id})`" />
    <path d="M22.3 9.7A8.9 8.9 0 1 0 22.3 22.3" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" />
    <circle cx="22.3" cy="9.7" r="2.7" fill="#fff" />
    <circle cx="7.1" cy="16" r="3.3" fill="#fff" />
    <circle cx="7.1" cy="16" r="1.5" fill="#059669" />
    <circle cx="22.3" cy="22.3" r="2.7" fill="#fff" />
  </svg>
</template>

<style scoped>
.app-logo {
  flex: 0 0 auto;
  display: block;
}
</style>
