---
name: e7m-test-image
description: 为 E7M 节点识别测试导入、脱敏或整理第七史诗截图，维护 tests 下的正反例、hits 和 box。适用于补充测试图片、UID 打码和更新截图用例，不用于制作运行时模板。
---

# E7M 节点测试截图

## 先核对接入状态

先看 [接口](../../../assets/interface.json)、[测试配置](../../../maatools.config.mts)、[加载器](../../../tests/scripts/loader.mts) 和 [测试结构](../../../tools/schema/test.schema.json)。当前只有 `ADB` 和 `Default`。Windows 宿主连接模拟器时仍可能使用 ADB。不要根据画面中的 UID 位置推断控制器。

1. 从采集记录、运行配置或用户说明确认控制器、资源和目标节点。优先使用无损截图，也可按[截图与录屏帧](../../../docs/zh_cn/developers/coding-standards.md#截图与录屏帧)从原视频导出完整的 1280×720 PNG，记录来源和时间点。除基准尺寸换算和脱敏外，不再裁剪、缩放或标注。缺图或缺来源时只补问缺项。
2. 按实际接口名放到 `tests/E7MTestset/ADB/Default/`，有 `configs.imageRoot` 时再进入对应子目录。不要写到 `tests/maatools/`，该目录是被忽略的工具输出。
3. 核实识别节点、预期命中与反例边界。只要求导入图片时不附加猜测的用例。未授权时不改加载器、测试基建或运行时资源。

## 脱敏

原图留在仓库外。先看缩略图和必要的局部区域，单轮最多两张。逐张确认账号、UID、昵称、头像、公会、聊天、通知等隐私位置，按原图像素记录覆盖完整文字及阴影的矩形。没有经过验证的固定 UID 区域。无法确认隐私范围时先不导入。遮挡与待测文字、模板或识别区域相交时换图，避免把遮挡色当作识别特征。

在仓库根目录使用 [脱敏脚本](scripts/redact_test_image.py)，依赖 Python 3 和 Pillow。将 `$source`、`$output` 设为原图和新 PNG 路径，`$rect` 为实测的 `x,y,w,h` 字符串。多个区域重复传入 `--roi`。仅在逐张确认无隐私或已完整遮挡后使用 `--reviewed-clean` 代替所有 `--roi`。

```powershell
python .agents/skills/e7m-test-image/scripts/redact_test_image.py "$source" "$output" --roi "$rect"
```

脚本只处理单帧、不透明的基准尺寸图片，去除元数据并用纯色覆盖指定区域，拒绝覆盖已有文件。它不会自动检测隐私。复核输出边缘和其他可识别信息，文件名也不能带个人信息。未通过复核的输出不得纳入测试集。

## 维护用例

- 在 `tests/<对应模块>/test_<场景>.json` 找同类用例，按 `configs.controller`、`configs.resource` 和 `cases[].image` 去重。图片名含扩展名，不含路径。多控制器或资源数组会展开组合，每个组合都要有对应图片和预期。
- 按实际 schema 写 `configs` 与非空 `cases`。每个用例写 `image` 和 `hits`。命中项只关心有无时写节点名，需要断言位置时写含 `node` 和实测 `box` 的对象。不要把搜索 ROI 当成命中框。
- 反例用 `hits: []` 表示本文件所测节点全部不应命中，确保同文件有对应正例。部分命中时列全预期节点。修改旧预期先查明差异，不为通过检查删除有效断言。

## 验收

核对 PNG、引用路径、节点存在性、脱敏范围与正反例。改过 JSON 时按项目规范格式化并核对 schema。运行 `pnpm check` 检查资源，按[节点测试手册](../../../docs/zh_cn/developers/node-testing.md)运行 `pnpm test`，确认新增用例实际执行。交付时列出新增或复用的文件、遮挡区域、已验证的结果和仍待执行的识别或实机验证。
