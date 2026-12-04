// Shapes returned by the Coco engine API (/api/v1). Kept in step with server/coco_server/store.py.

export type Severity = 'error' | 'warning'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Diagnostic {
  line: number
  col: number
  message: string
  severity: Severity
  code: string
  end_col?: number | null
}

export interface Param {
  name: string
  type: string            // Python-style: str, int, float, bool, dict, Any, list[T], T | None, or a class
  default?: unknown
  optional?: boolean      // has a default
}

export interface Signature {
  name: string
  line: number
  inputs: Param[]
  outputs: Param[] | null // null: a step without `->` (returns whatever it returns)
}

export interface ClassSymbol {
  name: string
  line: number
  fields: Param[]
}

export interface ImportMembers {
  steps?: (Signature & { doc?: string })[]
  flows?: (Signature & { doc?: string })[]
  classes?: { name: string; fields: { name: string; type: string }[] }[]
}

export interface Recipe {
  name: string
  doc: string
  icon?: string           // PrimeIcons class from the recipe's ICON constant ('' when not set)
  color?: string          // #rgb / #rrggbb from COLOR ('' when not set)
  path: string
  usage: string
  steps: (Signature & { doc?: string })[]
  flows: (Signature & { doc?: string })[]
  classes: ClassSymbol[]
  is_valid: boolean
  diagnostics: Diagnostic[]
  source?: string
}

export interface Symbols {
  workflow: string
  classes: ClassSymbol[]
  steps: Signature[]
  flows: Signature[]
  imports: ({ module: string; alias: string | null; names: string[]; kind: 'coco' | 'recipe' | 'python' } & ImportMembers)[]
  helpers: string[]
  globals: string[]
}

export interface Version {
  id: string
  version: number
  checksum: string
  is_valid: boolean
  diagnostics: Diagnostic[]
  flows: Signature[]
  created_at: string
  source?: string
  symbols?: Symbols
  is_current?: boolean
}

export interface RunSummary {
  id: string
  status: RunStatus
  flow_name: string
  queued_at: string
  finished_at: string | null
}

export interface Workflow {
  id: string
  name: string
  description: string
  created_at: string
  updated_at: string
  current_version: Version | null
  last_run: RunSummary | null
}

export interface RunError {
  code: string
  message: string
  traceback?: string
  [k: string]: unknown
}

export interface Run {
  id: string
  workflow_id: string
  workflow_name: string
  version_id: string
  version: number
  flow_name: string
  status: RunStatus
  trigger: string
  schedule_id: string | null
  schedule_name?: string | null
  input?: Record<string, unknown>
  output?: Record<string, unknown> | null
  error?: RunError | null
  queued_at: string
  started_at: string | null
  finished_at: string | null
  duration_ms: number | null
  event_count: number
  env_id?: string | null
  env_name?: string | null
  stream_url?: string
}

export interface Environment {
  id: string
  name: string
  description: string
  data: Record<string, unknown>
  is_default: boolean
  keys: string[]
  created_at: string
  updated_at: string
}

export interface CocoEvent {
  run_id: string
  seq: number
  type: string
  ts: string
  path: string | null
  step: string | null
  payload: Record<string, any>
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  size: number
}

export interface EventPage {
  items: CocoEvent[]
  has_more: boolean
  next_after_seq: number
}

export interface ValidateResult {
  is_valid: boolean
  diagnostics: Diagnostic[]
  flows: Signature[]
  symbols: Symbols
}

export interface Health {
  ok: boolean
  version: string
  coco_core: string
  active_runs: number
  max_runs: number
  scheduler?: boolean
  timezone?: string
}

export type Overlap = 'skip' | 'allow'
export type Misfire = 'run_once' | 'skip'

export interface Schedule {
  id: string
  name: string
  description: string
  workflow_id: string
  workflow: string
  flow: string
  trigger: string           // cron, @daily, @every 15m, @once 2026-12-24 18:00
  summary: string           // plain-English trigger
  timezone: string
  input: Record<string, unknown>
  env: string | null        // null: default environment, "": none, else a name
  env_missing: boolean
  enabled: boolean
  overlap: Overlap
  misfire: Misfire
  next_run_at: string | null
  last_run_at: string | null
  last_run_id: string | null
  last_run_status: RunStatus | null
  last_message: string | null
  created_at: string
  updated_at: string
}

export interface ScheduleBody {
  name?: string
  description?: string
  workflow?: string
  flow?: string
  trigger?: string
  timezone?: string
  input?: Record<string, unknown>
  env?: string | null
  enabled?: boolean
  overlap?: Overlap
  misfire?: Misfire
}

export interface SchedulePreview {
  valid: boolean
  summary?: string
  error?: string
  timezone: string
  next: string[]
}

export const TERMINAL: RunStatus[] = ['succeeded', 'failed', 'cancelled']

export interface Note {
  id: string
  title: string
  body?: string
  preview: string
  chars: number
  created_at: string
  updated_at: string
}
