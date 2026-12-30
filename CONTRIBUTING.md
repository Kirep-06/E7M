# 参与 E7M 开发

欢迎提交可复现的问题、小范围修复、测试用例和文档。第一次开发从[环境与首个 PR](docs/zh_cn/developers/getting-started.md)开始。涉及新任务或跨模块重构时，先说明要解决的问题、操作路径和验收条件，避免多人重复实现。

## 报告问题

先搜索已有 Issue。填写版本、平台、控制器、任务选项和复现步骤，说明预期和实际停在哪个界面。能提供时附上故障前后的截图和对应日志，先清除账号、设备标识和个人信息。区分正式版与开发版，便于决定[修复目标分支](docs/zh_cn/developers/git-workflow.md)。

## 提交改动

1. 维护团队按[本地集成与批量 PR](docs/zh_cn/developers/git-workflow.md#本地集成与批量-pr)从 `dev-local` 开始。单独投稿从 `dev` 开始。确认影响已发布正式版且需要紧急发版时，从 `main` 开始。单独投稿的每个 PR 只解决一个问题。
2. 遵守[编码规范](docs/zh_cn/developers/coding-standards.md)。流程优先使用 Pipeline，复杂识别或算法再用 Custom。改识别时提供操作前后画面、真实 ROI 和可复验的[节点测试](docs/zh_cn/developers/node-testing.md)。
3. 按[协作规范](docs/zh_cn/developers/git-workflow.md)检查差异、填写标题和验证结果。界面截图可在 PR 附件展示，仓库中只保留必要的模板和脱敏测试素材。原始录屏、个人工作路径、会话记录和实验输出请保存在仓库外。
4. 说明还没验证的平台或场景。维护者按[发版流程](docs/zh_cn/developers/release-process.md)决定何时发布。

## 使用 AI

贡献者负责设计、审查和解释改动。提供真实界面与跳转依据，逐项核对生成的代码和测试结论。请自行回答评审问题。向 MaaEnd 上游贡献时另遵守其[贡献指南](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/CONTRIBUTING.md)。
