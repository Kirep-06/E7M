# E7M-v2 AI Agent 编码指南

**E7M-v2** 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的游戏自动化工具。Task（`assets/tasks/`）调用 Pipeline（`assets/resource/pipeline/`，JSON 低代码）里的节点执行；Pipeline 不便实现的识别或操作放在 `agent/go-service`（Go）或 `agent/cpp-algo`（C++）。`assets/interface.json` 定义任务列表、控制器和 Agent 启动项。

规则以[编码规范](docs/zh_cn/developers/coding-standards.md)为准，按场景读对应 skill：Pipeline 读 [pipeline-guide](.agents/skills/pipeline-guide/SKILL.md)，Go 读 [go-service-guide](.agents/skills/go-service-guide/SKILL.md)，C++ 读 [cpp-algo-style](.agents/skills/cpp-algo-style/SKILL.md)，Markdown 读 [docs-guide](.agents/skills/docs-guide/SKILL.md)。有冲突时指出具体规则和可行替代，由用户决定。

## 游戏业务开发

- **设计归用户**：动手写代码前，确认设计决策由用户做出，并且用户不依赖你也能为其辩护。
- 优先直接复用 `D:\VMShare\MaaEnd` 的实现、架构和流程。核对对应场景、平台和实际调用方，保留候选顺序、时序、动作和结果判定。可等价适配资源、坐标、文字和配置。
- `D:\AI\E7M` 用于参考第七史诗的游戏机制、截图和模板。MaaEnd 无对应实现或需要改变原有行为时，由用户决定。
- 未经用户明确要求或确认，不自行增加业务策略。安全拦截仅在 MaaEnd 对应场景已有该设计或用户明确提出时才能提出或实现。实测现象、历史文档和 AI 建议不能代替用户决定。

## 本地开发

明确授权的开发任务可在本地创建任务分支、提交及验收后合入 `dev`。写入 `main` 前须由用户审核实际差异并明确授权。推送或其他远端写操作须先确认。

## 工作方式

- 提交前按文件类型格式化：`pnpm format`（JSON/YAML，按 `.prettierrc`，数组元素逐行排列）、`pnpm format:go`、`pnpm format:md`。验证后清理临时测试文件，除非用户要求保留。
- 资源改动运行 `pnpm check`、`python tools/validate_schema.py --overlay-dirs assets/resource_adb` 和 `python tools/check_android_profile.py`。Go 改动在模块内运行 `go test ./...`。区分代码检查、CI 和用户实机验收，不把未验证写成通过。
- 写 Pipeline 前先看已有截图、测试素材和跳转路径。缺 `roi`、模板图或操作前后画面时只补问缺的部分，不虚构识别值。
- 稳定性问题先确认失败节点和界面状态，按原版或用户确认的设计补识别或用 `pre_wait_freezes`，不盲加延迟、重试或 `max_hit`。
- 未经用户要求，不新增 option 的 `description`、Pipeline 的 `focus`，也不给 Custom 组件加用户没要的参数。

## 容易漏的项目约定

- 坐标、ROI、图片以 1280×720 为基准。
- OCR `expected` 写完整文本；只有完整文本识别不稳定时才截断，并在数组上方注释保留原文。
- 新增任务时同步 `assets/interface.json` 和 `assets/locales/` 各语言文案；通过工具改了 `install/interface.json` 要手动同步回 `assets/`。
- 新增、重命名或删除 Custom 组件时，同步子包 `register.go`（countdown 沿用 `registry.go`）（新子包接入 `registerAll()`）或 `agent/cpp-algo/source/main.cpp`，以及 `tools/schema/custom.*.schema.json`。
- 资源目录下的文件夹名不能以 `_` 开头：Android 打包会漏掉这些目录。节点名不受此限。

## 参考

- [MaaFramework Pipeline 协议](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.1-PipelineProtocol.md) · [项目接口 V2](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.3-ProjectInterfaceV2.md)
- [开发者文档索引](docs/zh_cn/developers/README.md)
- [节点测试](docs/zh_cn/developers/node-testing.md) · [Go Service `pkg/` 公共包](docs/zh_cn/developers/go-service-pkg.md) · [Android 构建环境](docs/zh_cn/developers/android-build-env.md)
