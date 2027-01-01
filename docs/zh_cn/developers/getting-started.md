# 开发入门

先准备 Git、Node.js 22 或更新版本和 [package.json](../../../package.json) 指定的 pnpm。私有阶段需要仓库访问权限。无直接推送权限时，若允许 Fork，先克隆自己的 Fork，并将原仓库设为 `upstream`。

## 从克隆到首个 PR

以下示例适用于可以推送短分支的贡献者。无论默认分支是过渡期的 `master` 还是 V2 的 `main`，单独投稿都从 `dev` 创建短分支。维护团队默认按[本地集成与批量 PR](git-workflow.md#本地集成与批量-pr)从 `dev-local` 创建任务分支。已有工作区先查看 `git status --short --branch`，保留未完成的修改。

```bash
git clone --branch dev https://github.com/Kirep-06/E7M.git
cd E7M
git submodule update --init --depth 1 assets/resource/model
git switch -c docs/node-testing origin/dev
pnpm install --frozen-lockfile
```

以补充节点测试说明为例，修改后运行以下命令。Fork 用户从最新的 `upstream/dev` 建分支，仍推送到自己的 `origin`。

```bash
pnpm format:md:check
git diff -- docs/zh_cn/developers/node-testing.md
git add -- docs/zh_cn/developers/node-testing.md
git diff --cached --check
git diff --cached
git commit -m "docs: 补充节点测试说明"
git push -u origin docs/node-testing
```

在 GitHub 选择原仓库的 `dev` 为目标，按[贡献指南](../../../CONTRIBUTING.md)填写 PR。正式版紧急修复另见[分支选择](git-workflow.md#选择分支和合并方式)。

## 按改动验证

| 修改范围 | 在仓库根目录执行或查阅 |
| --- | --- |
| Markdown、Skill | `pnpm format:md` 后复核差异，再跑 `pnpm format:md:check` |
| JSON、YAML | `pnpm format`、`pnpm format:check`。工作流在 Prettier 排除列表中，另检查 Actions 语法 |
| 资源、模板、节点 | `pnpm check`，识别变更再跑 `pnpm test`，按[节点测试](node-testing.md)定位用例 |
| Go | 用 [go.mod](../../../agent/go-service/go.mod) 指定的工具链，运行 `pnpm format:go`，再到 `agent/go-service` 运行 `go vet ./...` 与 `go test ./...` |
| Windows、C++ | 安装 uv 和 [项目](../../../pyproject.toml)要求的 Python 3.14+，按[工作流](../../../.github/workflows/install.yml)准备 SDK、MaaUtils 与 MaaDeps，再按[工具与调试](tools-and-debug.md)构建 |
| Android | 按[构建环境](android-build-env.md)准备 SDK、NDK 和 JDK，检查双 Agent 与打包结果 |

全库格式化可能修改其他文件，共享工作区应限定到本次文件或在独立工作区执行。首次节点测试可能联网下载依赖。调试 Pipeline 时以项目根目录为工作目录，先逐节点检查识别框，再实机验证点击和界面跳转。
