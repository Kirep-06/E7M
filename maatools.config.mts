import type { FullConfig } from '@nekosu/maa-tools'
import { dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

import parserConfig from './tools/parser'

const cwd = dirname(fileURLToPath(import.meta.url))

const config: FullConfig = {
  cwd,

  maaVersion: 'latest',
  maaStdoutLevel: 'Error',
  maaLogDir: 'tests/maatools',

  interfacePath: 'assets/interface.json',

  parser: parserConfig,

  check: {
    override: {
      'mpe-config': 'error',
    },
  },

  vscode: {
    agents: {
      'agent/go-service.exe': 'launch-go-agent',
      'agent/cpp-algo.exe': 'launch-cpp-agent',
    },
  },
}

export default config
