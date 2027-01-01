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

涉及测试、资源、Agent 等路径的 PR 和分支推送会触发[独立测试](../../../.github/workflows/test.yml)。Linux x64 分别构建两个 Agent 后运行 `pnpm test`，测试失败时上传 `tests/maatools` 日志并保留三天。模块流程不超过六片时节点分为五片，其余情况分为三片，按识别数量及历史慢用例分配，同组同图的所有正反例留在同一片。复用测试结果时校验节点清单指纹。可在 Actions 手动运行 `test`。[Windows 构建](../../../.github/workflows/install.yml)在手动运行和正式发版时仍执行截图测试，失败会阻止发布。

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
- `imageRoot` 只填相对子目录，用 `/` 分隔。`image` 只填带扩展名的文件名。测试图使用 1280×720 完整游戏画面的 PNG，不带外框和识别标注。优先使用无损截图，也允许使用[录屏帧](coding-standards.md#截图与录屏帧)，在素材索引或交付记录中注明来源和时间点。入库前按[截图维护指南](../../../.agents/skills/e7m-test-image/SKILL.md)脱敏，遮挡区域不能影响识别。
- 使用真实易混淆的界面补正反例，例如不同弹窗或同一按钮的不同状态。不要靠修改旧预期掩盖识别回归。

### 新增大厅背景

同一布局、10 个入口都可见的大厅，只需将脱敏后的 1280×720 截图放入 `tests/E7MTestset/ADB/Default/Scene/`，命名为 `HomeBackground-短名.png`。短名使用小写英文字母、数字和连字符，例如 `HomeBackground-winter.png`。缺少入口或有遮挡的截图单独编写用例。

[大厅节点测试](../../../tests/Scene/test_home_backgrounds.json)按 `HomeBackground-*.png` 展开相同的识别预期，登录页单独作反例。[离线流程测试](../../../tests/flow/run.py)为每张图生成 10 条首击用例，核对点击区域后停止。可用 `pnpm test --file tests/Scene/test_home_backgrounds.json` 检查识别，用 `pnpm test:flow mailbox-home-winter` 单测示例图的邮箱入口。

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

## 连续画面测试

正式任务包括[阿蒂娜的铁匠之路](../../../assets/tasks/ArtenaForge.json)。`pnpm test:flow forge-full` 要求正式接口导入该任务，从 `ArtenaForgeStart` 验证背包已满后的中断路径。

[装备自动强化](../../../assets/tasks/EquipmentEnhance.json)和[次元探查](../../../assets/tasks/DimensionalExploration.json)暂缓上线。两套离线测试先确认正式接口未直接或间接导入对应文件、注册任务或借用入口，再从各自的任务文件加载配置。其他套件仍须由正式接口导入。`pnpm check` 单独校验这两项入口，并检查所有模块的恢复规则。无需打开导航手测开关。以下命令可单独运行 6 条装备用例。

```sh
pnpm test:flow equip-no-sale equip-login equip-gray-disabled equip-gray-limit equip-gray-next equip-powder-refund
```

[秘密商店](../../../tests/flow/SecretShop.json)从 `SecretShopStart` 执行，[竞技场](../../../tests/flow/Arena.json)从 `ArenaNpcStart` 和 `ArenaPvpStart` 执行。测试使用真实的 MaaFramework、Go Agent 和正式资源，虚拟控制器只返回离线截图，不连接设备。输入、任务状态、购买通知和战果分别断言。用例不验证实际扣款、触屏驱动或服务器延迟。

[邮箱](../../../tests/flow/Mailbox.json)从 `MailboxClaimAll` 执行。用例核对空箱回厅、批领后断网、确认弹窗滞留、停止及登录失效。确认后列表仍有邮件时应直接返回大厅。断网和登录失效由已有截图组合，不能证明服务器已发放奖励。

[日常任务断言](../../../tests/flow/daily.py)按步骤的 `actions` 数组核对动作启动帧和顺序，连同 `WATCH` 中不应出现的动作一起检查。子任务可能先于父任务完成，一般按次数核对完成事件。邮箱还要求五个受观察节点按预期顺序完成，成功路径必须回到大厅。

| 用例前缀 | 当前覆盖 |
| --- | --- |
| [summon-](../../../tests/flow/DailyFreeSummon.json) | 免费召唤英雄或神器、付费跳过、愿望单及中断 |
| [forest-](../../../tests/flow/Forest.json) | 领取与照料后回厅、延迟、重复领取保护和待确认时切换栏位 |
| [boss-](../../../tests/flow/WorldBoss.json) | 骑士团支援与签到、两场首领战、网络恢复和回执遮挡 |
| [forge-](../../../tests/flow/ArtenaForge.json) | 满仓、出售回执、狂热启动、库存不明和加载后重入 |
| [explore-](../../../tests/flow/DimensionalExploration.json) | 大厅或开局后停止、招募时登录失效。完整通关另做实机验收 |
| [energy-](../../../tests/flow/ShopEnergy.json) | 已售罄、领取免费商品、购买及登录失效 |
| [episode-](../../../tests/flow/EpisodePush.json) | 剧情与战斗预览、剧情通知和视频处理、网络与登录中断、开战延迟及补点耗尽、网络恢复、战败回厅、战后结算与推进 |
| [start-](../../../tests/flow/AndroidOpenGame.json)、[close-game](../../../tests/flow/CloseGame.json) | 标题页、恢复次数上限、停止和单次关闭游戏 |
| [equip-](../../../tests/flow/EquipmentEnhance.json) | 关闭出售时的淘汰建议和未出售报告、登录中断、灰色出售按钮的三种处理、返粉奖励弹窗后的终评 |

从仓库根目录运行。先构建本分支的 `install/agent/go-service` 和 `install/agent/cpp-algo`，准备项目锁定版本的 `install/maafw`、模型子模块、`install/resource` 和 `install/locales`。体力商店和装备强化还会连接 C++ Agent，分别检查 `ShopGrid` 和 `EquipmentGridRecognition`。Python 环境需要同版本的 `maafw`、Pillow 和用于解析带注释配置的 json5，见[测试工作流](../../../.github/workflows/test.yml)。默认运行本次版本启用且具备素材的用例，延期和缺少本机素材的项目分别列出。也可按名称选择，商店沿用原名，竞技场使用 `arena-` 前缀，邮箱使用 `mailbox-` 前缀。

```sh
uv run --no-project --python 3.14 --with maafw==6.1.0rc1 --with "pillow>=11,<13" --with json5 pnpm test:flow
uv run --no-project --python 3.14 --with maafw==6.1.0rc1 --with "pillow>=11,<13" --with json5 pnpm test:flow mailbox-empty boss-two-rounds energy-buy equip-no-sale
```

维护用例时从 `tests/E7MTestset/ADB/Default` 下按 `imageRoot` 选择已核实的截图，缺省目录为 `Scene`。每个输入步骤只接受一次区域匹配的 `click`、起终点均匹配的 `swipe` 或目标匹配的虚拟 `start_app`、`stop_app`。区域为独立标注的 `[x, y, width, height]`。额外截图不会推进画面。`hold` 在返回指定次数的旧画面后自动换图，`stopAfter` 在观察到指定次数后请求停止。两种等待步骤均禁止输入。每轮先向虚拟控制器重复提交商店付款和友情点购旗，确认立即重复输入均被拒绝。超时、非预期输入或提前结束都算失败。

竞技场从[任务配置](../../../assets/tasks/Arena.json)读取入口覆盖和选项默认值。用例的 `options` 只写需要调整的选项。开启天空石后才能指定 `ArenaSkyLimit`，只有玩家对战能指定 `ArenaGoldLimit`。步骤中的 `node` 核对该帧动作，`before` 核对同帧先发生的条件判断。`retry` 只允许在相同画面和按钮上间隔至少 3 秒补点，补点不另计一次外层动作。胜负通知必须出现在对应的结算帧，正常结束时还要在大厅核对累计场次。

玩家对战从上到下跳过未知和已败行，补点记住行号。当前玩家页有选中的可挑战行且挑战按钮可用时即可挑战。刷新后至少两行各有两个防守头像区域变化才确认换组。NPC 页已有可用挑战或再挑战按钮时直接挑战，选人和刷新均不读取名称。将 `E7M_ARENA_RAW` 指向本机素材库的 `arena/raw` 目录即可运行本机用例。程序按 SHA256 核对原图，未设置目录时默认跳过本机用例，点名执行会报错。原图和相关输出仅留在本机。

- `arena-pvp-flash` 使用录屏 60 的点击特效和选中帧。三条 `arena-pvp-mismatch-*` 验证同排换人后仍可挑战。`arena-pvp-wrong-row` 验证选中其他可挑战行时继续挑战，`arena-pvp-out-of-order` 验证前两排未败时也能挑战已选中的第三排。
- `arena-pvp-rank-win` 使用录屏 61 的选人、装备提示、灵魂等级提升、胜利和下一场开战画面，再用已有缺旗和回厅画面完成退出。`episode-soul-rank` 用同一灵魂等级提升画面验证自动推图的公共关闭流程。
- 公共模板 `RankDiamond.png` 取自 `AccountRankUp.png` 的上方装饰区域 `[573, 131, 130, 60]`。录屏 61 的 197.16 秒和 198.5 秒分别用于动画反例 `SoulRankMotion.png` 和稳定画面 `SoulRankUp.png`。两段录屏均为 1280×720，未缩放。
- 刷新开窗和确认每批各点击一次。`arena-pvp-open-exhausted`、`arena-pvp-free-exhausted`、`arena-pvp-gold-exhausted` 核对 30 秒内原画面持续不变时没有重复输入。`arena-pvp-free-then-gold` 和 `arena-pvp-gold-limit` 核对免费不占金币次数、换组后计次，以及额度耗尽时有无可挑战对手的分流。
- `arena-pvp-loss` 和 `arena-pvp-retry` 默认执行。亚服录屏 `第七史诗(101).mp4` 为 1280×720，未缩放。59.2 秒前两排已战败，60 秒第三排唯一选中且挑战可用，61.2 秒进入普通备战，73 秒战败，79 秒同组三排全红，81 秒出现金币刷新确认。刷新后用防守头像区域核对换组。
- `arena-pvp-loss` 组合已有的关闭快速战斗、开启自动战斗、战斗中和回厅画面，核对取消金币刷新及回厅战果。`arena-pvp-retry` 组合已有的免费刷新和断网画面，用 81 秒的金币确认模拟刷新弹窗变化，验证恢复网络后仍见原对手组时按预期停止。

正常购买使用同一批货架的上屏、弹窗、售罄和底屏。断网、登录失效、弹窗滞留和刷新等场景由现有画面组合，只验证这些画面下的程序行为。失败时按终端给出的步骤、实际输入和节点排查。框架输出在 `tests/maatools/flow/`。

### 异常场景验收要求

所有模块从正式任务入口和实际选项出发，对关键操作逐项验收。优先覆盖扣费、开战、购买、领取等提交动作。一个用例可覆盖多项。每项记录用例名、实际输入次数、任务结果和失败节点。没有对应行为时说明不适用的原因，缺少画面或未执行时标为待验。

| 场景 | 连续画面与断言 |
| --- | --- |
| 弱网遮挡 | 在关键操作前后插入转圈或断网提示。核对进入网络处理节点，遮挡期间禁止业务输入，只允许已批准的网络操作。 |
| 点击无响应 | 首击后保留原画面。只允许在原按钮仍有效且满足既定间隔时补点。单击操作不得重发。 |
| 延迟生效 | 先保留旧画面，再在补点窗口结束前切到结果画面。核对旧画面确实出现，且全程只有一次提交。 |
| 补点耗尽 | 保留原画面直到用完含首击在内的额度。核对每次间隔、总次数和约定的失败或恢复路径。禁止超额输入或把超时当作预期失败。 |
| 恢复后防重复提交 | 网络恢复后重新显示旧页面，再给出回执或战果。核对原业务没有再次提交，结果只处理一次，最终状态符合任务约定。 |

主线的 `episode-start-` 用例从 `EpisodePushStart` 开启连续推进。`startDelayed` 用 `holdSeconds` 保留编队页 2 秒。`retryStart` 每次重新进入 `EpisodeStart`，要求与上次点击间隔至少 3 秒。三次开战点击均未生效时，须观察到 `__EpisodeSubmitExpired`，最终由 `FailedNode` 结束。网络恢复后重现编队页再出现战果时，只允许一次开战。离线画面组合只能验证指定路径，不能证明真实弱网下的表现。

## 带 `inverse` 的节点

在 MaaFramework `v6.1.0-rc.1` 和 `@nekosu/maa-tools@1.4.3` 的组合下，截图断言读取的 `detail.hit` 可能是取反前的识别结果。以大厅回程为例，在大厅图上能识别到大厅，但 `inverse: true` 会使回程条件失效。

截图用例分别验证大厅、目标页标题和入口等正向特征。验证分支时，再核对同一次识别的 `node_details.completed` 和实际路由。升级依赖后可用相同图片分别打开和关闭 `inverse` 复测。详见 [MaaFramework #1720](https://github.com/MaaXYZ/MaaFramework/issues/1720)。
