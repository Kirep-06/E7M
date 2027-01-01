import type { TestCases } from '@nekosu/maa-tools'
import { createHash } from 'node:crypto'
import { existsSync, readdirSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

type Rect = [number, number, number, number]
export const casesCwd = 'tests/E7MTestset'
type RawHit = string | { node: string; box?: Rect | Record<string, Rect> }
type RawGroup = {
  configs: { name?: string; controller: string | string[]; resource: string | string[]; imageRoot?: string }
  cases: (Omit<TestCases['cases'][number], 'hits'> & { hits: RawHit[] })[]
}

function matrixValues(value: string | string[], available: { name: string }[], field: string) {
  const names = new Set(Array.isArray(value) ? value : [value])
  for (const name of names) {
    if (!available.some(item => item.name === name)) throw new Error(`Unknown ${field}: ${name}`)
  }
  return names
}

function resolveHit(hit: RawHit, controller: string, resource: string, image: string) {
  if (typeof hit === 'string') return hit
  const { node, box } = hit
  if (box === undefined) return node
  const keys = [
    `${controller}:${resource}`, `${controller}/${resource}`,
    `${resource}:${controller}`, `${resource}/${controller}`,
    controller, resource, 'default', '*',
  ]
  const rect = Array.isArray(box) ? box : keys.map(key => box?.[key]).find(value => value !== undefined)
  if (!Array.isArray(rect) || rect.length !== 4 || !rect.every(n => Number.isInteger(n) && n >= 0)) {
    throw new Error(`Invalid box for ${controller}/${resource} ${image} ${node}`)
  }
  return { node, box: rect }
}

function expandImages(directory: string, item: RawGroup['cases'][number]) {
  if (!item.image.endsWith('-*.png')) return [item]
  const prefix = item.image.slice(0, -5)
  const images = readdirSync(directory, { withFileTypes: true })
    .filter(file => file.isFile() && file.name.startsWith(prefix) && file.name.endsWith('.png'))
    .map(file => file.name)
    .sort()
  if (!images.length) throw new Error(`No test images for ${item.image} in ${directory}`)
  return images.map(image => {
    if (!/^[a-z0-9-]+\.png$/.test(image.slice(prefix.length))) throw new Error(`Invalid test image: ${image}`)
    return { ...item, image }
  })
}

export async function fetchCases(): Promise<TestCases[]> {
  const { loadAllTestCases } = await import('@nekosu/maa-tools')
  const root = fileURLToPath(new URL('../', import.meta.url))
  const project = JSON.parse(await readFile(join(root, '../assets/interface.json'), 'utf8'))
  const [groups, failed] = await loadAllTestCases(root, '**/test_*.json')
  if (failed.length) throw new Error(`Invalid test files: ${failed.join(', ')}`)
  if (!groups.length) throw new Error('No tests found under tests/**/test_*.json')

  const result: TestCases[] = []
  // maa-tools 的返回类型描述展开后的用例，原始 JSON 还支持矩阵和分平台的 box。
  for (const { configs, cases } of groups as RawGroup[]) {
    const controllers = matrixValues(configs.controller, project.controller, 'controller')
    const resources = matrixValues(configs.resource, project.resource, 'resource')
    const subdir = configs.imageRoot ?? ''
    if (typeof subdir !== 'string' || /[:\\]|^\/|(^|\/)\.\.(\/|$)/.test(subdir)) {
      throw new Error(`Invalid imageRoot: ${subdir}`)
    }
    if (!cases.some(item => item.hits.length)) throw new Error(`No nodes to test in ${cases[0].origin.file}`)
    for (const controller of controllers) {
      for (const resource of resources) {
        const imageRoot = join(controller, resource, subdir)
        const directory = join(root, '..', casesCwd, imageRoot)
        result.push({
          configs: {
            name: `(${controller}-${resource})${configs.name ?? '<unnamed>'}`,
            controller,
            resource,
            imageRoot,
          },
          cases: cases.flatMap(item => expandImages(directory, item)).map(item => {
            if (!/^[^\\/:]+\.[^\\/.:]+$/.test(item.image)) throw new Error(`Invalid image: ${item.image}`)
            const file = join(directory, item.image)
            if (!existsSync(file)) throw new Error(`Missing test image: ${file}`)
            return { ...item, hits: item.hits.map(hit => resolveHit(hit, controller, resource, item.image)) }
          }),
        })
      }
    }
  }
  const shard = process.env.E7M_NODE_SHARD
  if (shard === undefined) return result
  if (!/^(?:[0-2]\/3|[0-4]\/5)$/.test(shard)) throw new Error(`Invalid E7M_NODE_SHARD: ${shard}`)

  const [part, total] = shard.split('/').map(Number)
  const selected = partition(result, total)[part]
  const digest = nodePlanDigest(selected)
  if (process.env.E7M_NODE_PLAN !== undefined && process.env.E7M_NODE_PLAN !== digest) {
    throw new Error('Node shard manifest changed')
  }
  const checks = selected.reduce((sum, group) => sum + group.nodes.length * group.cases.length, 0)
  console.log(`Node shard ${shard}: ${selected.length} groups, ${checks} checks, manifest ${digest}`)
  return selected
}

export function nodePlanDigest(groups: TestCases[]) {
  return createHash('sha256').update(JSON.stringify(groups)).digest('hex')
}

// Approximate milliseconds per image in run 53105694320. Custom grid and map
// searches dominate the cost despite the map group having just two nodes.
function weight(file: string, nodes: number, positive: boolean) {
  if (file.endsWith('/ShopEnergy/test_shop.json')) return 6500
  if (file.endsWith('/DimensionalExploration/test_route.json') && positive) return 5000
  return nodes * 20
}

export function partition(groups: TestCases[], total: number) {
  // Freeze every group's full node list before filtering. maa-tools runs one
  // recognition per unique image and evaluates all its matching cases together.
  const plans = groups.map(group => {
    const file = group.cases[0].origin.file.replaceAll('\\', '/')
    const nodes = [...new Set(group.cases.flatMap(item => item.hits.map(hit => typeof hit === 'string' ? hit : hit.node)))]
    const images = new Map<string, number>()
    for (const item of group.cases) {
      const cost = weight(file, nodes.length, item.hits.length > 0)
      images.set(item.image, Math.max(cost, images.get(item.image) ?? 0))
    }
    return { group, file, nodes, images, owner: new Map<string, number>() }
  })
  // Glob order varies by filesystem. Keep group order stable for both planning and replay.
  plans.sort((a, b) => a.file < b.file ? -1 : a.file > b.file ? 1 : 0)
  const tasks = plans.flatMap(plan => [...plan.images].map(([image, cost]) => ({ plan, image, cost })))
  const loads = Array<number>(total).fill(0)
  // Keep equally expensive images of each group within one image of each
  // other. Give the residual work to the least loaded shards across groups.
  let previous: typeof tasks[number] | undefined
  const used = new Set<number>()
  for (const task of tasks.sort((a, b) => b.cost - a.cost)) {
    if (used.size === total || task.plan !== previous?.plan || task.cost !== previous.cost) used.clear()
    const available = loads.map((load, index) => used.has(index) ? Infinity : load)
    const index = available.indexOf(Math.min(...available))
    loads[index] += task.cost
    task.plan.owner.set(task.image, index)
    used.add(index)
    previous = task
  }
  if (loads.includes(0)) throw new Error('Empty node shard')
  return loads.map((_, part) => plans.flatMap(({ group, nodes, owner }) => {
    const cases = group.cases.filter(item => owner.get(item.image) === part)
    return cases.length ? [{ ...group, nodes, cases }] : []
  }))
}
