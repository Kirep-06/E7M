import type { TestCases } from '@nekosu/maa-tools'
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
  if (!/^[0-2]\/3$/.test(shard)) throw new Error(`Invalid E7M_NODE_SHARD: ${shard}`)

  const [part, total] = shard.split('/').map(Number)

  // Freeze the full node set before selecting images, as maa-tools does for filtered runs.
  // The EP group alone took 210 s on run 52414694406. Keep every negative check on each image.
  const selected: TestCases[] = []
  let checks = 0
  for (const group of result) {
    const nodes = [...new Set(group.cases.flatMap(item => item.hits.map(hit => typeof hit === 'string' ? hit : hit.node)))]
    const cases = group.cases.filter((_, index) => index % total === part)
    if (!cases.length) continue
    selected.push({ ...group, nodes, cases })
    checks += nodes.length * cases.length
  }
  if (!selected.length) throw new Error('Empty node shard')
  console.log(`Node shard ${shard}: ${selected.length} groups, ${checks} checks`)
  return selected
}
