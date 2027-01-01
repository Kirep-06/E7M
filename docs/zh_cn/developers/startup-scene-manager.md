# 启动游戏与公共场景

本文说明启动任务如何进入大厅，以及如何验证跨页面导航。<br>
更新于 2027-01-01。

[启动任务](../../../assets/tasks/AndroidOpenGame.json)从 [OpenGameToHome](../../../assets/resource/pipeline/OpenGame.json) 进入。`OpenGame` 负责拉起客户端，随后由 [SceneAnyEnterHome](../../../assets/resource/pipeline/Interface/Scene.json) 确认到达大厅。排查启动超时时，先看最后完成的是哪一步。

## 导航与恢复

业务通过[导航接口](../../../assets/resource/pipeline/Interface/SceneNavigation.json)进入目标页。[导航实现](../../../assets/resource/pipeline/SceneManager/SceneNavigation.json)先判断当前位置。已在目标页时跳过入口点击。修改导航时，同时检查页面识别、来源按钮和返回后的落点。

| 画面 | 检查重点 |
| --- | --- |
| 大厅图标可见，前景有弹窗 | 先处理遮挡，弹窗消失后重新识别页面。 |
| 打开邮箱或秘密商店后出现网络提示 | 停止重复点击，恢复后核对目标页。网络提示消失本身不能证明导航成功。 |
| 客户端退回标题或进入独立登录页 | 分别检查标题恢复和独立登录的失败退出，避免反复拉起客户端。 |
| 入口点击后仍停在原页 | 核对[补点条件](coding-standards.md#补点条件与上限)、观察时限和最终返回值。 |

登录观察和公共回厅优先处理已知前景。每轮回厅最多 120 秒、8 次返回。连续两次返回无效后，本轮不再发送返回键，转入 `SceneObserveUnknown` 复拍。画面发生变化或识别到已知前景时，交回原入口处理。只有未知画面持续静止、仍有时间和关闭额度时才重启，重新登录并续接原任务。停止或断连时不再发起恢复。登录与公共回厅的同页签到确认共享四次额度，切换入口不会重新计数。

自动重启共用 `SceneCloseForRestart` 的整项额度。各入口适用的恢复条件见[中断、消费和重启边界](coding-standards.md#中断消费和重启边界)。

## 本地导航测试

源码和双端 CI 包默认隐藏公共场景测试。开发者可在本地开启[邮箱和秘密商店导航测试](../../../assets/tasks/SceneNavigationTest.json)，独立回厅测试保持隐藏。打包检查见[发布前后](release-process.md#发布前后)。

在开发短分支的独立工作区根目录运行 `node tools/pipeline-generate/scene-tests.mjs --enable`，再按常规流程构建或更新本地客户端。该命令会修改 `assets/interface.json`。测试结束后运行 `node tools/pipeline-generate/scene-tests.mjs --disable`，重新构建即可隐藏。提交前核对接口差异，勿提交临时导入。

分别从大厅、目标页和其他页面运行导航测试。记录实际点击次数、最后到达的页面和任务返回值。修改回厅条件时，另用[节点测试](node-testing.md)复核大厅、邮箱和秘密商店的正反例。
