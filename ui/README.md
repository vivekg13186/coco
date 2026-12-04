# coco-ui

The Coco UI: a Nuxt 3 single-page app with a dockable layout ([dockview](https://dockview.dev)), PrimeVue 4
(Aura theme) and Monaco.

## The built UI lives in git

You do not need Node.js to use Coco: the built UI is committed at `server/coco_server/ui/` and ships inside
the `coco-server` package, so `pip install` plus `coco-server` is enough.

When you change anything in `ui/`, rebuild and commit the result together with your source change:

```bash
cd ui
npm install            # once
npm run build          # nuxt generate, then copies .output/public to server/coco_server/ui/
cd .. && git add ui server/coco_server/ui
```

`.gitattributes` marks `server/coco_server/ui/` as generated, so its minified files stay out of `git diff`
and GitHub's language stats. `COCO_UI_DIR` points the engine at another build if you need to.

## Develop it

```bash
coco-server            # engine on :8765
cd ui && npm run dev   # UI on http://localhost:3000 with hot reload; /api is proxied to :8765
npm test               # vitest: event formatting, steps tree, durations
npx vue-tsc --noEmit   # type check
```

## What is where

| Path | Job |
| --- | --- |
| `pages/index.vue` | The shell: top bar (View menu, new workflow, environment picker, engine status, dark mode) and the dock with every panel registered as a slot |
| `components/DockTab.vue`, `DockGroupActions.vue`, `assets/main.css` | Dock tabs (icon, title, unsaved dot, close), per-group float and maximize buttons, and the dock theme (dockview's spaced theme recoloured with PrimeVue tokens, light and dark) |
| `components/NotesTab.vue` | Plain-text notes: list with search, autosave, download as .txt, delete |
| `components/EnvironmentsTab.vue`, `composables/useEnvs.ts` | Environments: list, JSON editor, default flag; the environment selected for new runs |
| `composables/useTabs.ts` | The dock controller: views and items (`wf:`, `run:`, `sch:`) as dockview panels, placement (a run opens beside its editor), dirty flags, close guard, layout presets, maximize / float, layout saved to `localStorage`, `?tab=` in the URL |
| `components/WorkflowsTab.vue`, `RunHistoryTab.vue`, `SchedulersTab.vue` | Overview tables |
| `components/RecipesTab.vue`, `utils/recipes.ts` | Recipes view: recipe list, steps with signatures and docs, copy call, *Try it* (a new workflow calling the step), source |
| `components/ScheduleEditor.vue`, `utils/schedule.ts` | Schedule editor: cron / interval / once trigger with presets, time zone, live preview of the next runs, input, environment, overlap and missed-run options, recent runs |
| `components/HttpInspector.vue`, `components/HttpExchange.vue`, `utils/http.ts` | HTTP inspector: the run viewer's Network tab (calls a run's steps made: status, time, size; headers, query, request and response bodies pretty or raw; copy as cURL), also on visual builder cards |
| `components/WorkflowEditor.vue` | Code / Visual switch, Monaco editor, live `/validate`, Flows / Problems / Versions panel, Save, Run |
| `components/FlowBuilder.vue`, `components/flow/*`, `utils/visual.ts`, `types/visual.ts` | Visual flow builder: a flow as cards (action, condition, apply to each, set variable, log, return, Python code, comment), *Add an action* (this workflow, imported workflows, recipes, new Python step), dynamic content picker, drag and drop (SortableJS). Edits are written back through `/flows/code`. Run results on the cards (`utils/runOverlay.ts`: event paths such as `main/for#0[2]/if#1.then/pdf.merge` traced to cards; status, inputs, outputs, logs, timing; loop cards step through iterations), the flow's schedules on the trigger card, recipe icons and colours |
| `components/RunDialog.vue`, `FlowInputForm.vue` | Flow input as a generated form or JSON |
| `components/RunViewer.vue` | Events in order with a Log or JSON view, Console (every log, filter by level and text), Steps tree, Input / Output |
| `components/LogEntry.vue`, `LogArgs.vue`, `ValueTree.vue`, `LogTable.vue` | Console rendering: values like console.log, objects as expandable trees, `log_table` with text filter and sortable columns |
| `composables/useRunStream.ts` | Loads stored events, then follows the SSE stream with `after_seq` |
| `monaco/coco-language.ts` | The `coco` language: highlighting, indentation rules, completion, hover, markers |
| `utils/` | Event categories and one-line details, steps tree builder, formatting |

## Keys

- Ctrl/Cmd+S saves the workflow in the active editor tab.
- Every panel can be dragged by its tab: onto another tab strip to join that group, or onto an edge of a
  group to split it. Sizes, groups and open items are saved and restored on reload.
- Alt+W closes the active panel (Ctrl/Cmd+W belongs to the browser); × or a middle-click on a tab closes it.
  Closing an editor with unsaved changes asks first. Alt+M maximizes or restores the active group.
- **View** menu: reopen a closed view, switch layout (side by side, one tab strip), float the active panel,
  reset the layout.
- Ctrl/Cmd+S in a note saves it at once (notes also save on their own 0.8 s after you stop typing).
- In the event list: arrow keys, Home and End move the selection; Enter (or a double-click) shows that call in the Steps tree.

## Differences from the design

- Workflow files are plain Python, so the `coco` language in Monaco is a Python tokenizer that also marks
  `@step` / `@flow` and the coco globals (`log`, `env`, `context`, ...); completion and hover come from the
  engine's symbols.
- State lives in small reactive stores (`useTabs`, `useSignals`) instead of Pinia, and API types are written
  by hand in `types/api.ts`: the API returns plain JSON objects, so a generated OpenAPI client would have no
  response types.
- Ctrl+W is replaced by Alt+W, because browsers do not let a page take Ctrl/Cmd+W.
