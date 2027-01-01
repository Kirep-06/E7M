import type { FullConfig } from '@nekosu/maa-tools'
import { delimiter, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

import { casesCwd, fetchCases } from './tests/scripts/loader.mts'
import parserConfig from './tools/parser'

const cwd = dirname(fileURLToPath(import.meta.url))
const install = join(cwd, 'install')
const maafw = join(install, 'maafw')
const agentPath = (name: string) => join(install, 'agent', name + (process.platform === 'win32' ? '.exe' : ''))
const agentEnv = {
  PATH: maafw + delimiter + (process.env.PATH ?? ''),
  PI_USER_DATA_DIR: join(cwd, 'tests/maatools'),
}

const config: FullConfig = {
  cwd,

  maaVersion: process.env.E7M_CI_MAA_NODE ?? 'latest',
  maaStdoutLevel: 'Error',
  maaLogDir: 'tests/maatools',

  interfacePath: 'assets/interface.json',

  parser: parserConfig,

  check: {
    override: {
      'mpe-config': 'error',
    },
  },

  test: {
    casesCwd,
    cases: fetchCases,
    errorDetailsPath: 'tests/maatools/error_details.json',
    // maa-tools 仅在待测节点使用 Custom 识别时启动 Agent。
    agent: [
      { child_exec: agentPath('cpp-algo'), cwd: install, env: agentEnv },
      { child_exec: agentPath('go-service'), cwd: install, env: { ...agentEnv, MAAFW_BINARY_PATH: maafw } },
    ],
  },

  vscode: {
    agents: {
      'agent/go-service.exe': 'launch-go-agent',
      'agent/cpp-algo.exe': 'launch-cpp-agent',
    },
  },
}

export default config
