// Resolve the same latest registry entry as maa-tools and freeze it for this invocation.
import { homedir } from 'node:os'
import { join } from 'node:path'

const tools = import.meta.resolve('@nekosu/maa-tools')
const { MaaVersionManager } = await import(new URL('../../maa-version-manager/dist/index.mjs', tools))
const manager = new MaaVersionManager(join(homedir(), '.maa-tools'))
await manager.init()
const version = (await manager.fetchLatest())?.version
if (!/^\d+\.\d+\.\d+(?:-[\w.-]+)?$/.test(version)) throw new Error('Unknown maa-node version')
if (!(await manager.prepare(version, () => {}))) throw new Error('Cannot prepare maa-node')
console.log(JSON.stringify([version, manager.moduleFolder(version)]))
