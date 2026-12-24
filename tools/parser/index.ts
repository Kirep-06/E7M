import type { ParserConfig, PropSelector, PropSelectorResult } from '@nekosu/maa-tools/pm'
import { tryAddTask, tryAddTaskArray, tryAddTemplate } from './utils'

type ParserNode = Parameters<PropSelector>[1]
type ParserUtils = Parameters<PropSelector>[2]
type MissingPolicy = PropSelectorResult['missingPolicy']

const tryAddTemplateRef = (
  node: ParserNode,
  utils: ParserUtils,
  result: PropSelectorResult[],
  prefixes: readonly string[] = [],
) => {
  if (!utils.isString(node)) {
    return
  }

  const prefix = prefixes.find((item) => node.value.startsWith(item))
  tryAddTemplate(utils, result, prefix ? { ...node, value: node.value.slice(prefix.length) } : node)
}

const tryAddTemplateArray = (
  node: ParserNode,
  utils: ParserUtils,
  result: PropSelectorResult[],
  prefixes: readonly string[] = [],
) => {
  for (const template of utils.parseArray(node)) {
    tryAddTemplateRef(template, utils, result, prefixes)
  }
}

const tryAddPipelineOverrideTemplates = (param: ParserNode, utils: ParserUtils, result: PropSelectorResult[]) => {
  for (const [key, obj] of utils.parseObject(param)) {
    if (key === 'template') {
      tryAddTemplateRef(obj, utils, result)
      tryAddTemplateArray(obj, utils, result)
    } else {
      tryAddPipelineOverrideTemplates(obj, utils, result)
    }
  }

  for (const obj of utils.parseArray(param)) {
    tryAddPipelineOverrideTemplates(obj, utils, result)
  }
}

const tryAddTaskFields = (
  param: ParserNode,
  utils: ParserUtils,
  result: PropSelectorResult[],
  fields: readonly string[],
  arrayFields: readonly string[] = [],
  policy: MissingPolicy = 'error',
) => {
  for (const [key, obj] of utils.parseObject(param)) {
    if (fields.includes(key)) {
      tryAddTask(utils, result, obj, policy)
    } else if (arrayFields.includes(key)) {
      tryAddTaskArray(utils, result, obj, policy)
    }
  }
}

const customRecoParser: PropSelector = (name, param, utils) => {
  const result: PropSelectorResult[] = []

  if (name === 'ExpendableRecognition') {
    tryAddTaskFields(param, utils, result, ['candidate', 'visited_node'])
  } else if (name === 'ExpressionRecognition') {
    tryAddTaskFields(param, utils, result, ['box_node'])
  } else if (name === 'ListCompleteRecognition') {
    tryAddTaskFields(param, utils, result, ['node'])
  }
  return result
}

const customActParser: PropSelector = (name, param, utils) => {
  const result: PropSelectorResult[] = []

  // 模板引用
  if (name === 'PipelineOverride') {
    tryAddPipelineOverrideTemplates(param, utils, result)
  }

  // 节点引用
  if (name === 'SubTask') {
    tryAddTaskFields(param, utils, result, [], ['sub'])
  } else if (name === 'AttachToExpectedRegexAction') {
    tryAddTaskFields(param, utils, result, ['target'], ['targets'])
  } else if (name === 'RepeatUntilFoundAction') {
    tryAddTaskFields(param, utils, result, [], ['wait_nodes'])
  } else if (name === 'ClearHitCount') {
    tryAddTaskFields(param, utils, result, [], ['nodes'], 'ignore')
  } else if (name === 'FailureCollectorRunTask') {
    tryAddTaskFields(param, utils, result, ['task', 'failure_task', 'recovery_task'])
  } else if (name === 'RepeatUntilNotFoundAction') {
    tryAddTaskFields(param, utils, result, ['wait_node'])
  }
  return result
}

const parser: ParserConfig = {
  customReco: customRecoParser,
  customAction: customActParser,
}

export default parser
