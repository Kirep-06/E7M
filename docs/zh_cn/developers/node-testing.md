# 开发手册 - 节点测试

E7M 沿用 [MaaEnd 的加载器设计](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/tests/scripts/loader.mts)，用 `maa-tools test` 在静态图片上验证节点是否命中、命中框是否符合预期。单帧测试不能证明点击、时序、连续多帧判断或完整任务流程正确。

## 运行测试

使用项目要求的 Node.js 22 或更新版本和 [package.json](../../../package.json) 指定的 pnpm，在仓库根目录运行以下命令。

```bash
pnpm install --frozen-lockfile
pnpm check
pnpm test
```

`pnpm check` 检查资源，`pnpm test` 执行识别断言。首次准备 MaaFramework 可能需要联网。已安装 Corepack 时也可用 `corepack pnpm test`。

调试时可以选择单个文件、从 0 开始的用例下标或指定平台。`--case` 要与一个 `--file` 一起使用。修改模板、ROI、阈值后再跑全量测试。

```bash
pnpm test --file tests/Common/test_status.json --case 0
pnpm test --controller ADB --resource Default
```

内置识别不需要运行游戏或启动 Agent。待测节点含 Custom 识别时，[测试配置](../../../maatools.config.mts)会启动 `install/agent/` 下的 `cpp-algo` 和 `go-service`。先按项目构建环境准备依赖，再用 `uv run build-and-install --cpp-algo` 生成两个 Agent 和 `install/maafw/` 运行库。Windows 使用 `.exe` 文件。

涉及测试、资源、Agent 等路径的 PR 和分支推送会触发[独立测试](../../../.github/workflows/test.yml)。Linux x64 分别构建两个 Agent 后运行 `pnpm test`，测试失败时上传 `tests/maatools` 日志并保留三天。可在 Actions 手动运行 `test`。[Windows 构建](../../../.github/workflows/install.yml)在手动运行和正式发版时仍执行截图测试，失败会阻止发布。

## 测试文件与图片

[加载器](../../../tests/scripts/loader.mts)读取 `tests/**/test_*.json`，控制器与资源名取自 [assets/interface.json](../../../assets/interface.json)。当前组合为 `ADB` 与 `Default`，加载基础资源和 ADB 附加资源。图片路径为 `tests/E7MTestset/<controller>/<resource>/<imageRoot>/<image>`。省略 `imageRoot` 时直接在资源目录查找。

[基础用例](../../../tests/Common/test_status.json)使用 `tests/E7MTestset/ADB/Default/Common/blank.png` 检查 [EmptyNode](../../../assets/resource/pipeline/Common/Status.json) 的默认直接命中行为。纯色图只用于验证加载、执行和断言链路，不代表游戏截图覆盖。

```json
{
    "configs": {
        "name": "基础节点",
        "controller": "ADB",
        "resource": "Default",
        "imageRoot": "Common"
    },
    "cases": [
        {
            "name": "空节点直接命中",
            "image": "blank.png",
            "hits": [
                "EmptyNode"
            ]
        }
    ]
}
```

- 按功能分组，测试文件使用 `tests/<模块>/test_<场景>.json`。VS Code 已关联 [测试结构](../../../tools/schema/test.schema.json)。`configs.name` 和用例 `name` 可省略。
- `controller`、`resource` 可以是字符串或数组。加载器去重后按笛卡尔积展开，每个组合都需要对应图片。新增接口项时使用实际名称建立同名目录。
- `imageRoot` 只填相对子目录，用 `/` 分隔。`image` 只填带扩展名的文件名。截图用 1280×720 无损 PNG，沿用游戏画面，不带外框和识别标注。先按[截图维护指南](../../../.agents/skills/e7m-test-image/SKILL.md)脱敏，遮挡区域不能影响识别。
- 使用真实易混淆的界面补正反例，例如不同弹窗或同一按钮的不同状态。不要靠修改旧预期掩盖识别回归。

## 命中与反例

同一文件全部 `hits` 声明的节点并集构成检查范围。每张图只列出应命中的节点，其余节点都应未命中。`hits: []` 表示该图上的所有受测节点都应未命中。每个文件至少要有一条正例，单独筛选反例时仍保留整组节点。

只关心是否命中时写节点名。需要验证位置时写含 `node` 和 `box` 的对象。`box` 取实测识别框 `[x, y, width, height]`，不能用搜索区域代替。

多平台位置不同时，`box` 可按键配置矩形。加载器按以下优先级取第一个匹配值。

1. 组合键，例如 `ADB:Default`、`ADB/Default`、`Default:ADB`、`Default/ADB`。
2. 控制器名，再查资源名。
3. `default`，最后查 `*`。

## 排查失败

- 加载阶段报错时检查文件格式、接口名、图片路径及 `box` 是否覆盖全部组合。缺图会导致加载失败，即使只筛选了其他文件。
- 断言失败时按终端中的文件、行号、图片和节点核对实际命中。区分漏识别、误识别和框偏差。先看原图与识别配置，再决定是否改预期。
- 框架准备失败时检查网络和本地缓存。Agent 连接失败时先核对产物路径、运行库及版本。未执行的用例不能计作通过。
- 错误明细路径为 `tests/maatools/error_details.json`，每轮日志位于 `tests/maatools/maa-tools-run-<编号>/`。日志按项目规则先用 `log_peek.py` 截取。工具输出已由 Git 忽略。

## 带 `inverse` 的节点

在 MaaFramework `v6.1.0-rc.1` 和 `@nekosu/maa-tools@1.4.3` 的组合下，截图断言读取的 `detail.hit` 可能是取反前的识别结果。以大厅回程为例，在大厅图上能识别到大厅，但 `inverse: true` 会使回程条件失效。

截图用例分别验证大厅、目标页标题和入口等正向特征。验证分支时，再核对同一次识别的 `node_details.completed` 和实际路由。升级依赖后可用相同图片分别打开和关闭 `inverse` 复测。详见 [MaaFramework #1720](https://github.com/MaaXYZ/MaaFramework/issues/1720)。
