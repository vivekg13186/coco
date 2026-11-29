import type { Param, Signature } from '~/types/api'
import { pyValue } from '~/utils/format'

/** The Python return hint for a step's outputs. */
function returnHint(outputs: Param[] | null): string {
  if (outputs === null) return ''
  if (!outputs.length) return ' -> None'
  if (outputs.length === 1 && outputs[0]!.name === 'result') return ` -> ${outputs[0]!.type}`
  return ' -> dict'
}

/** How a flow calls a recipe step: `page = confluence.update_page(title, space, html)`. */
export function callLine(recipe: string, step: Signature, target = 'result'): string {
  const args = step.inputs.filter(p => !p.optional).map(p => p.name).join(', ')
  const none = step.outputs !== null && step.outputs.length === 0
  return `${none ? '' : `${target} = `}${recipe}.${step.name}(${args})`
}

/** A small workflow that runs one recipe step, for "Try it". */
export function exampleWorkflow(recipe: string, step: Signature): string {
  const required = step.inputs.filter(p => !p.optional)
  const params = required.map(p => `${p.name}: ${p.type}`).join(', ')
  const none = step.outputs !== null && step.outputs.length === 0
  const optional = step.inputs.filter(p => p.optional)
  const hint = optional.length
    ? `    # optional: ${optional.map(p => `${p.name}=${pyValue(p.default)}`).join(', ')}\n`
    : ''
  return `from coco import flow
from recipes import ${recipe}


@flow
def main(${params})${returnHint(step.outputs)}:
${hint}    ${callLine(recipe, step)}
${none ? '' : '    return result\n'}`
}
