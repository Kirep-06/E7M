import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { TestCases } from '@nekosu/maa-tools'
import { fetchCases, nodePlanDigest, partition } from './loader.mts'

function checks(groups: TestCases[]) {
  return groups.flatMap(group => {
    const nodes = group.nodes ?? [...new Set(group.cases.flatMap(item => item.hits.map(hit =>
      typeof hit === 'string' ? hit : hit.node)))]
    return group.cases.map(item => JSON.stringify([group.configs, nodes, item]))
  }).sort()
}

for (const count of [3, 5]) {
  test(count + ' shards preserve every real case, box and negative predicate exactly once', async () => {
    const groups = await fetchCases()
    const shards = partition(groups, count)
    assert.deepEqual(checks(shards.flat()), checks(groups))
    assert.deepEqual(shards.map(nodePlanDigest), partition([...groups].reverse(), count).map(nodePlanDigest))
    const totals = shards.map(shard => shard.reduce((n, group) => n + group.nodes.length * group.cases.length, 0))
    console.log('Node checks per shard:', totals)
    assert.ok(totals.every(total => total > 0))
    const routes = shards.map(shard => shard.flatMap(group => group.cases).filter(item =>
      item.hits.length && item.origin.file.replaceAll('\\', '/').endsWith('/DimensionalExploration/test_route.json')).length)
    assert.ok(Math.max(...routes) - Math.min(...routes) <= 1)
  })
}

test('image ownership is unique and full group nodes survive on negative-only images', () => {
  const groups = ['first', 'second', 'third'].map(file => ({
    configs: { controller: 'ADB', resource: 'Default' },
    cases: ['a', 'b', 'c', 'd', 'd'].map((image, index) => ({
      origin: { file, case: index }, image, hits: index === 0 ? ['target'] : [],
    })),
  }))
  const shards = partition(groups, 3)
  assert.deepEqual(checks(shards.flat()), checks(groups))
  for (const shard of shards) {
    assert.equal(shard.flatMap(group => group.cases.filter(item => item.image === 'd')).length, 2)
  }
  const [first] = shards
  assert.notEqual(nodePlanDigest(first), nodePlanDigest(first.map(group => ({ ...group, nodes: [] }))))
  assert.throws(() => partition(groups.slice(0, 1), 5), /Empty node shard/)
})
