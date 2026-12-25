# 节点取反与截图测试结果不一致的排查交接

记录日期为 2026-12-25。**状态为已完成独立复现并向上游提交 Issue（[MaaXYZ/MaaFramework#1720](https://github.com/MaaXYZ/MaaFramework/issues/1720)），等待上游定调与修复。** 复现结果、上游链接和回归结论统一更新到本文末尾。

## 发生了什么

在大厅截图上，识别器能找到大厅。邮箱导航的回厅条件是「既不在大厅，也没看到邮箱标题」，所以此时不应请求回厅。首次测试却报告回厅节点命中。要查清的是截图工具读到的 `hit` 代表「找到了大厅」还是「取反后允许回厅」。

- [原开发会话](codex://threads/01a2ab14-d0e3-7f12-872d-7832bfe12ee3)记录了第一次 `pnpm test` 的结果，原有 121 个用例通过，新增 8 个全部失败。大厅图报 `should missed but hit`，圣域和标题图报 `should hit but missed`。这是历史现场，本次整理文档未重新运行。
- 环境为 Windows、ADB、Default，E7M 分支 `refactor/adb-scenes`，基线 `8b9cee1` 加未提交工作区。仅检出该提交无法还原现场。项目使用 `@nekosu/maa-tools@1.4.3`，当次输出显示 MaaFramework `6.1.0-rc.1`。[测试配置](../../../maatools.config.mts)使用 `latest`，复测时务必记录实际加载的版本。
- 后来[同一组用例](../../../tests/Scene/test_parent.json)改测大厅、标题、入口与返回按钮等正向特征，129 个用例全部通过。原来的两项取反断言已移除。**129 个通过不能证明取反问题解决，也不能证明游戏错误地执行了回厅。**
- 两个[回厅候选节点](../../../assets/resource/pipeline/SceneManager/SceneNavigation.json#L78)分别位于第 78、118 行，都是顶层 `Or` 加 `inverse: true`。它们的识别链只用大厅和页面标题，不依赖 `NotMatched`。组合识别内部能否继承子节点的 `inverse` 是另一个问题。

## 如何复现

先按[节点测试手册](node-testing.md)核实已有资源和测试集。在独立测试副本中操作，保留当前通过的正向用例。无需连接游戏或执行点击。若缺少原始工作区或图片，记录缺口，优先做下面的无游戏对照。

### 还原原有 8 张图的关键断言

复制 `tests/Scene/test_parent.json` 为临时文件 `tests/Scene/test_inverse_repro.json`。保留 `configs` 和图片名，只把各图的 `hits` 改成下表对应的节点名数组。表中 M 表示 `__ScenePrivateMailboxViaHome`，S 表示 `__ScenePrivateSecretShopViaHome`，写入时使用全名。两个节点分别测试，命中只表示具备候选资格，优先级更高的直达节点仍可能先执行。

| 图片 | 按节点取反后的预期命中 | 若返回原始 Or 结果，预计命中 |
| --- | --- | --- |
| `HomeNavigation.png`、`HomeLowRank.png` | 空数组 | M、S |
| `Mailbox.png`、`MailboxReady.png`、`MailboxLoaded.png` | S | M |
| `SecretShop.png` | M | S |
| `Sanctuary.png`、`Title.png` | M、S | 空数组 |

```powershell
pnpm list @nekosu/maa-tools --depth 0
pnpm test --file tests/Scene/test_inverse_repro.json
```

保留命令、实际版本、首个正例和反例的预期与实际值。测试输出可能被下次执行覆盖。复测后只清理自己创建的临时文件，不把临时失败用例混入正式测试。

### 排除 E7M 的影响

1. 在隔离环境用现有静态图建立最小对照。保留一个顶层 `Or`，子条件用普通模板识别，分别选择确定命中、确定未命中的图片。对每张图只切换顶层 `inverse`，共四组。不要引入 Go Agent、`NotMatched`、点击或回跳。公开复现材料使用可公开的无隐私素材。
2. 用原版框架接口直接执行 `context.run_recognition`，绕过 `maa-tools`。同一次调用按 `reco_id` 对齐返回详情的 `hit`、`box` 与识别节点完成事件中的 `node_details.completed`。若绑定未暴露事件，记录限制并核对原生接口或框架现有测试。空详情、识别错误及取消要单列，不能当作普通未命中。
3. 再通过 `maa-tools` 测相同配置。若需要证明真实选路，用框架已有的无输入流程测试比较候选和兜底节点的执行记录。单次识别结果不能替代流程证据。
4. 先用现场版本，再用上游最新可用版本分别对照，每次只换一个依赖。若只有旧版本复现，查明修复提交和首个修复版本。若无法复现，保留实际结果并检查资源覆盖、绑定版本和测试预期，暂不定性。

## 已查源码与待证假设

以下链接固定在 MaaFramework `v6.1.0-rc.1`。源码能说明数据经过哪些步骤，仍需上面的同次调用记录确认返回值及接口约定。

| 位置 | 已查到的行为 |
| --- | --- |
| [Recognizer.cpp](https://github.com/MaaXYZ/MaaFramework/blob/v6.1.0-rc.1/source/MaaFramework/Task/Component/Recognizer.cpp#L107-L124) | 算法先通过 `set_reco_detail` 保存识别详情。 |
| [TaskBase.cpp](https://github.com/MaaXYZ/MaaFramework/blob/v6.1.0-rc.1/source/MaaFramework/Task/TaskBase.cpp#L97-L114) | 随后按节点的 `inverse` 改变返回结果的 `box`。 |
| [RecognitionTask.cpp](https://github.com/MaaXYZ/MaaFramework/blob/v6.1.0-rc.1/source/MaaFramework/Task/RecognitionTask.cpp#L53-L76) | 以取反后的 `box` 计算节点完成状态，接口返回识别 ID。 |
| [Node.js context.cpp](https://github.com/MaaXYZ/MaaFramework/blob/v6.1.0-rc.1/source/binding/NodeJS/src/apis/context.cpp#L35-L53) | 用该 ID 查询 `recognition_detail`。 |
| [maa-tools 1.4.3 测试执行器](https://unpkg.com/@nekosu/maa-tools@1.4.3/dist/test/worker.mjs#L326) | 用 `detail.hit` 判定截图命中。已查看的 1.4.4 同样读取该字段，尚未运行新版对照。 |

**待证假设**是识别详情保留原始算法命中，节点执行使用取反后的值。先核对 API 文档、现有测试和维护者对 `hit` 的定义。缓存写入顺序本身不足以证明框架有缺陷。不要直接在 E7M 中再次取反，也不要为适配断言修改导航或新增组件。

## 上游跟进与验收

1. 先在 [MaaFramework Issues](https://github.com/MaaXYZ/MaaFramework/issues) 和 [maa-tools 所属仓库 Issues](https://github.com/neko-para/maa-support-extension/issues) 检索 `inverse`、`run_recognition`、`recognition_detail`，避免重复提报。
2. 若原生接口与约定不符，向框架报告。若只有 Node.js 返回值不同，注明绑定层。若框架明确提供原始命中，核实测试工具是否承诺节点级判断，再决定提工具缺陷或功能建议。约定不清时先请求澄清。
3. 先向用户提交复现证据、目标仓库和 Issue 草稿供确认。对外发布需明确授权，避免公开本地路径、内部会话、私有源码或游戏账号信息。本文未授权提交、评论、修改上游或升级项目依赖。
4. 跟进上游结论、修复 PR 和发布版本。复测四组对照及 8 张截图，核实普通节点结果未变、取反只执行一次、原始识别框仍可解释。明确工具测的是哪种结果后，再决定是否恢复节点级断言。若上游确认设计如此，记录支持的验证方式及剩余限制。

## 跟进记录

| 项目 | 当前状态 |
| --- | --- |
| 现场版本独立复现、四组实测值 | 已核实（2026-12-25）：`@nekosu/maa-tools@1.4.3` + MaaFramework `v6.1.0-rc.1` 下 8 图断言全部按未取反结果失败（临时文件已清理）；脱离 E7M 与 `maa-tools` 直接调用原生 `@maaxyz/maa-node@6.1.0-rc.1` 对合成图执行 `Or`/`ColorMatch` × `inverse: false/true` 均稳定复现，同一 `reco_id` 的 `detail.hit` 与回调 `node_details.completed` 相反；`post_task` 实际流程路由正常 |
| 最新版对照、接口约定和归属 | 已核实：上游最新 `main`（`4b93acfc`）逻辑与 `v6.1.0-rc.1` 一致，文档与单测均无“保留未取反 `hit`”约定；责任归属为 `MaaXYZ/MaaFramework` C++ 核心层（`Recognizer.cpp:119` 先写 `RuntimeCache`，`TaskBase.cpp:99-102` 取反后未回写，`MaaTasker.cpp:389` 直接读缓存） |
| 已有 Issue、用户授权及公开链接 | 已检索无重复，经用户确认后已提交 [MaaXYZ/MaaFramework#1720](https://github.com/MaaXYZ/MaaFramework/issues/1720) |
| 上游结论、PR、修复版本 | 等待上游回复定调 |
| E7M 回归结果和关闭依据 | 待上游修复发版后复测验证 |
