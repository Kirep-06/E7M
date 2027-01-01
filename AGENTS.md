# E7M AI Agent 编码指南

**E7M** 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化工具。[任务配置](assets/tasks/)调用 Pipeline（`assets/resource/pipeline/`，JSON 低代码）里的节点执行；Pipeline 不便实现的识别或操作放在 `agent/go-service`（Go）或 `agent/cpp-algo`（C++）。`assets/interface.json` 通过 `import` 加载任务文件，并定义控制器和 Agent 启动项。

规则以[编码规范](docs/zh_cn/developers/coding-standards.md)为准，按场景读对应 skill：Pipeline 读 [pipeline-guide](.agents/skills/pipeline-guide/SKILL.md)，Go 读 [go-service-guide](.agents/skills/go-service-guide/SKILL.md)，C++ 读 [cpp-algo-style](.agents/skills/cpp-algo-style/SKILL.md)，Markdown 读 [docs-guide](.agents/skills/docs-guide/SKILL.md)。有冲突时指出具体规则和可行替代，由用户决定。

## 开发与评审

- **拟修改的处理逻辑与参考项目不同时，必须先明确申请权限。** 向用户说明参考项目的原处理、拟改方案、差异、修改理由和影响范围，取得用户本人明确同意并记录出处后再实施。未回复不视为同意。已授权范围内恢复为与参考项目相同的处理逻辑，无需另行申请权限。
- **消费保护必须由用户明确要求。** 仅在用户本人明确要求为指定场景增加消费保护时，才可在该范围内新增或扩大相关逻辑。未经明确指令，禁止自行增加防重复购买、扣款或余额对账、额外消费限额、未决交易锁定、禁止补点或中断后停止重购等限制。此要求同样适用于公共组件、配置、默认值和恢复分支。
- 用户询问、要求核查或讨论风险、授权实机消费、要求提高稳定性，以及参考实现或历史规范中存在类似处理，均不能代替新增消费保护的明确指令。发现风险时只报告现状、影响和建议，待用户明确要求后再实施并记录指令出处。不得据此擅自删除或放宽已有逻辑。
- 先读[贡献指南](CONTRIBUTING.md)。从任务文件的 `entry` 跟踪实际调用，检查平台覆盖、异常恢复和退出条件。维护团队默认从本机 `dev-local` 创建任务短分支与独立工作区。主控按[本地集成与批量 PR](docs/zh_cn/developers/git-workflow.md#本地集成与批量-pr)汇总验证，获准后以 `batch/*` 向 `dev` 提 PR。禁止推送 `dev-local`。
- 设计变更先核对[上游参考](docs/zh_cn/developers/README.md#上游参考)和已有组件。按[设计审批与独立审计](docs/zh_cn/developers/coding-standards.md#设计审批与独立审计)记录行为差异及影响。未参与设计与实现的审查者按[模块审计指南](.agents/skills/e7m-module-audit/SKILL.md)独立复核。
- 启动和回厅见[公共场景](docs/zh_cn/developers/startup-scene-manager.md)。涉及输入时核对[补点条件与上限](docs/zh_cn/developers/coding-standards.md#补点条件与上限)，覆盖网络中断、遮挡、停止和重入。登录与公共回厅的同页签到确认共享四次额度，次元探查招募超费返回职业卡（`__ExploreCostReturn`）最多六次，均含首击并保留位置复核。
- 实机操作前确认设备、账号和消费范围。报告实际验证的平台、用例和未验证的路径，区分截图命中与完整流程结果。
- 排查反馈参考[日志分析](.agents/skills/e7m-issue-log-analysis/SKILL.md)和[Windows 转储分析](.agents/skills/windows-dmp-analysis/SKILL.md)。导入测试图片前按[截图维护指南](.agents/skills/e7m-test-image/SKILL.md)脱敏。
- 提交和 PR 遵循[Git 协作规范](docs/zh_cn/developers/git-workflow.md)及[维护指南](.agents/skills/git-workflow/SKILL.md)。发布步骤见[发版流程](docs/zh_cn/developers/release-process.md)。

## 业务安全限制与测试审批

- **新增或扩大业务安全限制须事前审批。** 禁止输入、锁定目标或跨重入状态、强制唯一选中、增加必过条件、减少重试或提前终止等变更，须先说明现有行为、风险证据、参考项目处理、预期收益及可能阻断的正常场景，取得用户本人明确同意并记录出处。已明确批准的范围无需重复确认。未经批准也不得删除或放宽已有保护。消费保护仍须用户明确要求。
- 按用户的业务目标确定需要核对的对象。允许任意合格目标时，不自行增加指定身份或固定顺序限制。新增识别方式应明确用于替代、辅助还是强制复核，不默认要求新旧判据同时命中。保留既有公共输入复核。
- **历史测试不能单独作为业务需求依据。** 异常用例须说明继续、跳过、重试或停止的依据。发现旧断言固化了未经确认的限制，先提交用户审核，不将推测写成必须失败的断言。获准调整行为后同步更新预期，保留有效回归覆盖。
- 验收同时检查正常流程能否完成、中断后能否恢复及误操作风险。不得用提前退出、禁止正常输入或减少测试覆盖换取通过。

## 工作方式

- 提交前按文件类型格式化：`pnpm format`（JSON/YAML，按 `.prettierrc.mjs`，数组元素逐行排列）、`pnpm format:go`、`pnpm format:md`。验证后清理临时测试文件，除非用户要求保留。
- 资源检查运行 `pnpm check`，节点截图测试运行 `pnpm test`。区分代码检查、节点测试、CI 和用户实机验收，不把未验证写成通过。
- 写 Pipeline 前先看已有截图、录屏和跳转路径。优先使用无损截图，允许按[截图与录屏帧](docs/zh_cn/developers/coding-standards.md#截图与录屏帧)用录屏帧制作正式模板和测试集。缺 `roi`、模板图或操作前后画面时只补问缺的部分，不虚构识别值。
- 稳定性问题先确认失败节点和界面状态，优先补识别或用 `pre_wait_freezes`，不盲加延迟、重试或 `max_hit`。
- 未经用户要求，不新增 option 的 `description`、Pipeline 的 `focus`，也不给 Custom 组件加用户没要的参数。

## 容易漏的项目约定

- 坐标、ROI、图片以 1280×720 为基准。
- OCR `expected` 写完整文本；只有完整文本识别不稳定时才截断，并在数组上方注释保留原文。
- 新增任务时同步 `assets/interface.json` 和 `assets/locales/` 各语言文案。新增正式任务或修改入口名时，按[业务入口与恢复候选](docs/zh_cn/developers/coding-standards.md#业务入口与恢复候选)登记公共失败反馈并补测试。通过工具改了 `install/interface.json` 要手动同步回 `assets/`。
- 新增、重命名或删除 Custom 组件时，同步子包 `register.go`（countdown 沿用 `registry.go`）（新子包接入 `registerAll()`）或 `agent/cpp-algo/source/main.cpp`，以及 `tools/schema/custom.*.schema.json`。
- 资源目录下的文件夹名不能以 `_` 开头：Android 打包会漏掉这些目录。节点名不受此限。

## 参考

- [MaaFramework Pipeline 协议](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.1-PipelineProtocol.md) · [项目接口 V2](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.3-ProjectInterfaceV2.md)
- [开发者文档索引](docs/zh_cn/developers/README.md) · [组件指南](docs/zh_cn/developers/components-guide.md)
- [节点测试](docs/zh_cn/developers/node-testing.md) · [Go Service `pkg/` 公共包](docs/zh_cn/developers/go-service-pkg.md) · [Android 构建环境](docs/zh_cn/developers/android-build-env.md)

## Android 正式签名

按[发版流程](docs/zh_cn/developers/release-process.md)使用公开仓库的 `E7M_RELEASE_*`，保持证书指纹与工作流一致。禁止提交密钥、密码和备份。Debug 签名单独管理。
