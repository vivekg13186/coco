// The visual builder's card tree: the JSON that POST /flows/visual returns and POST /flows/code accepts.
import type { Diagnostic, Param, Symbols } from './api'

/** A value: a Python expression, or (when `expr` is empty) a plain literal. */
export interface Arg {
  expr?: string
  literal?: string | number | boolean | null
}

export interface Test {
  expr: string
  compare?: { left: string; op: string; right: string } | null
}

interface Base { id: string; note?: string }

export interface CallBlock extends Base {
  kind: 'call'
  target: string[]
  type?: string
  callee: string
  args: Record<string, Arg>
  extra_pos: Arg[]
}
export interface IfBlock extends Base {
  kind: 'if'
  branches: { test: Test; body: Block[] }[]
  else: Block[] | null
}
export interface ForBlock extends Base {
  kind: 'for'
  target: string
  iter: string
  body: Block[]
  parallel?: boolean      // for x in parallel(iter, workers=...)
  workers?: string        // an expression; empty: the default (4)
}
export interface SetBlock extends Base { kind: 'set'; target: string; type?: string; op?: string; value: Arg }
export interface LogBlock extends Base { kind: 'log'; func: string; args: Arg[] }
export interface ReturnBlock extends Base {
  kind: 'return'
  mode: 'dict' | 'value' | 'none'
  items?: { key: string; value: Arg }[]
  value?: Arg
}
export interface SimpleBlock extends Base { kind: 'break' | 'continue' | 'pass' }
export interface CommentBlock extends Base { kind: 'comment'; text: string }
export interface CodeBlock extends Base { kind: 'code'; code: string }

export type Block = CallBlock | IfBlock | ForBlock | SetBlock | LogBlock | ReturnBlock | SimpleBlock | CommentBlock
  | CodeBlock
export type BlockKind = Block['kind']

export interface FlowParam { name: string; type: string; default?: string }

export interface FlowTree {
  name: string
  params: FlowParam[]
  returns: string | null
  doc: string
  decorator?: string
  body: Block[]
}

/** Something a flow can call, keyed by how it is called: `step` or `alias.member`. */
export interface CatalogEntry {
  kind: 'step' | 'flow'
  inputs: Param[] | null
  outputs: Param[] | null
  doc: string
  source: 'workflow' | 'import' | 'recipe' | 'new'
  recipe?: string         // the recipe's name, for recipe steps (the alias may differ)
  icon?: string
  color?: string
}
export type Catalog = Record<string, CatalogEntry>

export interface VisualResult {
  flows: { name: string; line: number }[]
  flow: FlowTree | null
  catalog: Catalog
  symbols: Symbols
  diagnostics: Diagnostic[]
  is_valid: boolean
  error?: 'syntax' | 'flow_not_found'
}

export interface NewStep { name: string; params: { name: string; type: string }[]; returns: string; doc?: string }

export interface CodeResult {
  source: string
  is_valid: boolean
  diagnostics: Diagnostic[]
  flows: unknown[]
  symbols: Symbols
}
