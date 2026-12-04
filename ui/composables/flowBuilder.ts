import { inject } from 'vue'
import type { ComputedRef, InjectionKey, Ref } from 'vue'
import type { Block, Catalog } from '~/types/visual'
import type { ScopeVar } from '~/utils/visual'
import type { RunOverlay } from '~/utils/runOverlay'

/** What the visual builder's cards share: the action catalog, scopes, and edit commands. */
export interface FlowBuilderContext {
  catalog: ComputedRef<Catalog>
  scope: ComputedRef<Map<string, ScopeVar[]>>
  errorBlock: Ref<string | null>
  openInsert: (list: Block[], index: number, inLoop: boolean, event: Event) => void
  remove: (id: string) => void
  duplicate: (id: string) => void
  move: (id: string, delta: number) => void
  /** Results of the run shown on the cards, or null. */
  run: ComputedRef<RunOverlay | null>
  /** Loop cards narrowed to one iteration (card id -> index; null or missing = all). */
  iterSel: Ref<Record<string, number | null>>
  /** Loop card id -> its item name, for "x #2" labels. */
  loopNames: ComputedRef<Record<string, string>>
}

export const FLOW_BUILDER: InjectionKey<FlowBuilderContext> = Symbol('flow-builder')

export function useFlowBuilder(): FlowBuilderContext {
  const ctx = inject(FLOW_BUILDER)
  if (!ctx) throw new Error('flow builder context missing')
  return ctx
}
