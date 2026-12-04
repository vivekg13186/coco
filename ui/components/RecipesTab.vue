<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useToast } from 'primevue/usetoast'
import type { Recipe, Signature } from '~/types/api'
import { recipeLook } from '~/utils/visual'

// Recipes: ready-made steps from the recipe folders. Pick one to read its steps, copy how to call them,
// open a ready-to-run example workflow, or read its source.
const toast = useToast()
const { openNewWorkflow } = useTabs()

const recipes = ref<Recipe[]>([])
const folders = ref<string[]>([])
const selected = ref<string | null>(null)
const detail = ref<Recipe | null>(null)
const loading = ref(false)
const showSource = ref(false)
const search = ref('')

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return recipes.value
  return recipes.value.filter(r => r.name.toLowerCase().includes(q) || r.doc.toLowerCase().includes(q)
    || r.steps.some(s => s.name.toLowerCase().includes(q)))
})

async function load() {
  loading.value = true
  try {
    const r = await api.listRecipes()
    recipes.value = r.items
    folders.value = r.folders
    if (!selected.value && r.items.length) select(r.items[0]!.name)
  } catch (e: any) {
    toast.add({ severity: 'error', summary: 'Could not load recipes', detail: e.message, life: 5000 })
  } finally {
    loading.value = false
  }
}
onMounted(load)

async function select(name: string) {
  selected.value = name
  showSource.value = false
  try {
    detail.value = await api.getRecipe(name)
  } catch (e: any) {
    toast.add({ severity: 'error', summary: `Could not load ${name}`, detail: e.message, life: 5000 })
  }
}

function summary(doc: string) {
  return doc.split('\n\n')[0]?.replace(/\n/g, ' ') ?? ''
}

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text)
    toast.add({ severity: 'success', summary: `Copied ${what}`, life: 1800 })
  } catch {
    toast.add({ severity: 'warn', summary: 'Copy failed', detail: text, life: 6000 })
  }
}

function tryIt(r: Recipe, s: Signature) {
  openNewWorkflow({ source: exampleWorkflow(r.name, s), name: `use_${r.name}` })
}
</script>

<template>
  <div class="recipes">
    <aside class="list">
      <div class="list-head">
        <IconField>
          <InputIcon class="pi pi-search" />
          <InputText v-model="search" placeholder="Search recipes" size="small" class="w-full" />
        </IconField>
        <Button v-tooltip.bottom="'Reload'" icon="pi pi-refresh" text rounded size="small" aria-label="Reload recipes"
                :loading="loading" @click="load" />
      </div>
      <div v-if="!filtered.length && !loading" class="muted pad small">No recipes found.</div>
      <button v-for="r in filtered" :key="r.name" type="button" class="recipe-item" :class="{ active: r.name === selected }"
              @click="select(r.name)">
        <div class="row">
          <span class="r-icon" :style="{ background: recipeLook(r.name, r.icon, r.color).color }"><i :class="recipeLook(r.name, r.icon, r.color).icon" /></span>
          <b class="grow">{{ r.name }}</b>
          <i v-if="!r.is_valid" v-tooltip.right="'This recipe has errors'" class="pi pi-times-circle err" />
          <span class="muted small">{{ r.steps.length }} step{{ r.steps.length === 1 ? '' : 's' }}</span>
        </div>
        <div class="muted small clamp">{{ summary(r.doc) }}</div>
      </button>
      <div class="folders muted small">
        <div><b>Recipe folders</b> (first match wins)</div>
        <div v-for="f in folders" :key="f" class="mono">{{ f }}</div>
        <div>Add your own as <code>~/.coco/recipes/name.py</code>.</div>
      </div>
    </aside>

    <section v-if="detail" class="detail">
      <header class="row d-head">
        <span class="r-icon big" :style="{ background: recipeLook(detail.name, detail.icon, detail.color).color }"><i :class="recipeLook(detail.name, detail.icon, detail.color).icon" /></span>
        <h2 class="grow">{{ detail.name }}</h2>
        <Tag :value="detail.is_valid ? 'valid' : 'has errors'" :severity="detail.is_valid ? 'success' : 'danger'" />
        <Button :label="showSource ? 'Hide source' : 'View source'" icon="pi pi-code" size="small" text
                @click="showSource = !showSource" />
      </header>

      <div class="usage row">
        <code class="mono grow">{{ detail.usage }}</code>
        <Button icon="pi pi-copy" text rounded size="small" aria-label="Copy import" v-tooltip.left="'Copy import'"
                @click="copy(detail.usage, 'import')" />
      </div>

      <pre class="doc">{{ detail.doc }}</pre>

      <Message v-if="!detail.is_valid" severity="error" size="small">
        {{ detail.diagnostics.filter(d => d.severity === 'error').map(d => `line ${d.line}: ${d.message}`).join(' · ') }}
      </Message>

      <h3>Steps</h3>
      <div v-for="s in detail.steps" :key="s.name" class="step-card">
        <div class="row">
          <span class="mono step-name grow">{{ detail.name }}.{{ s.name }}</span>
          <Button label="Copy call" icon="pi pi-copy" size="small" text @click="copy(callLine(detail.name, s), 'call')" />
          <Button label="Try it" icon="pi pi-file-edit" size="small" severity="secondary" outlined
                  v-tooltip.left="'Open a new workflow that calls this step'" @click="tryIt(detail, s)" />
        </div>
        <div class="mono muted sig">{{ signature(s) }}</div>
        <pre v-if="s.doc" class="doc step-doc">{{ s.doc }}</pre>
        <table class="params">
          <tbody>
            <tr v-for="p in s.inputs" :key="p.name">
              <td class="mono">{{ p.name }}</td>
              <td><Tag :value="p.type" severity="secondary" class="small-tag" /></td>
              <td class="muted small">{{ p.optional ? `optional, default ${pyValue(p.default)}` : 'required' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="!detail.steps.length" class="muted small">This recipe has no steps.</div>

      <div v-if="showSource" class="source">
        <div class="muted small mono">{{ detail.path }}</div>
        <CocoEditor :model-value="detail.source ?? ''" read-only class="src-editor" />
      </div>
    </section>
    <section v-else class="detail muted pad">Pick a recipe.</section>
  </div>
</template>

<style scoped>
.r-icon {
  width: 1.4rem;
  height: 1.4rem;
  border-radius: 2px;
  display: inline-grid;
  place-items: center;
  color: #fff;
  flex: 0 0 auto;
}
.r-icon i {
  font-size: 0.7rem;
}
.r-icon.big {
  width: 2rem;
  height: 2rem;
}
.r-icon.big i {
  font-size: 1rem;
}
.recipes {
  height: 100%;
  display: flex;
  min-height: 0;
  container-type: inline-size;
}
/* in a narrow panel, the list goes on top */
@container (max-width: 640px) {
  .recipes {
    flex-direction: column;
  }
  .list {
    flex: 0 0 auto;
    max-height: 35%;
    border-right: 0;
    border-bottom: 1px solid var(--p-content-border-color);
  }
  .folders {
    display: none;
  }
}
.list {
  flex: 0 0 17rem;
  border-right: 1px solid var(--p-content-border-color);
  overflow: auto;
  display: flex;
  flex-direction: column;
}
.list-head {
  display: flex;
  gap: 0.25rem;
  padding: 0.6rem;
  border-bottom: 1px solid var(--p-content-border-color);
}
.w-full {
  width: 100%;
}
.recipe-item {
  text-align: left;
  border: 0;
  border-bottom: 1px solid var(--p-content-border-color);
  background: transparent;
  color: inherit;
  font: inherit;
  padding: 0.6rem 0.8rem;
  cursor: pointer;
}
.recipe-item:hover {
  background: var(--p-content-hover-background);
}
.recipe-item.active {
  background: color-mix(in srgb, var(--p-primary-color) 10%, transparent);
  box-shadow: inset 3px 0 0 var(--p-primary-color);
}
.clamp {
  margin-top: 0.2rem;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.folders {
  margin-top: auto;
  padding: 0.75rem;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  word-break: break-all;
}
.detail {
  flex: 1 1 auto;
  min-width: 0;
  overflow: auto;
  padding: 1rem 1.25rem 2rem;
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
}
.d-head {
  flex-wrap: wrap;
}
.d-head h2 {
  margin: 0;
  font-size: 18px;
}
.head-icon {
  color: var(--p-primary-color);
  font-size: 18px;
}
.usage {
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  padding: 0.25rem 0.25rem 0.25rem 0.75rem;
  background: var(--p-surface-50);
}
.app-dark .usage {
  background: var(--p-surface-900);
}
.doc {
  white-space: pre-wrap;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  margin: 0;
}
h3 {
  margin: 0.5rem 0 0;
  font-size: 13px;
}
.step-card {
  border: 1px solid var(--p-content-border-color);
  border-radius: 2px;
  padding: 0.75rem 0.9rem;
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}
.step-name {
  font-weight: 700;
}
.sig {
  font-size: 12.5px;
  word-break: break-word;
}
.step-doc {
  color: var(--p-text-color);
}
.params {
  border-collapse: collapse;
  font-size: 13px;
}
.params td {
  padding: 0.2rem 0.75rem 0.2rem 0;
}
.source {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}
.src-editor {
  height: 480px;
  border: 1px solid var(--p-content-border-color);
}
.err {
  color: var(--p-red-500);
}
.small {
  font-size: 12px;
}
.pad {
  padding: 1rem;
}
</style>
