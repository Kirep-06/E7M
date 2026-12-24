# 编码规范

开发范围与复用见 [AGENTS.md](../../../AGENTS.md)。

## Pipeline 低代码规范

### 命名：PascalCase

节点名称使用 PascalCase，同一任务内以任务名或模块名为前缀。

### 识别 → 操作 → 再识别

每一步操作都基于识别。

**推荐：** 识别 A → 点击 A → 识别 B → 点击 B

**禁止：** 整体识别一次 → 点击 A → 点击 B → 点击 C

例如：

1. 在界面跳转中，需要 识别 跳转按钮 → 点击 跳转按钮 → 识别 界面已跳转完成。
   _你没法保证点完 关闭按钮 之后画面是否还和之前一样。极端情况下游戏弹出新池子公告，直接点 下一个节点 可能点到抽卡里去。_
   _你没法保证界面跳转过程中是否需要后台加载，导致画面卡住，直接点击 下一个节点 可能没有反应。_

2. 点击会更改账号数据的按钮时，按对应流程识别提交按钮、点击并核对后续状态。区分点击已执行、业务已成功和任务已结束。缺少回执时，按既定结果判据处理。
   _你没法保证每个用户的网络都是顺畅的，点击按钮事件未与服务器成功交互，整个交互界面会卡死不动，怎么点都没反应。_

### 不要盲目重试、添加限制

允许按设计重复操作。需要反复操作直到某个状态出现或消失时，优先复用 MaaEnd 的 [RepeatUntil 组件](custom.md#repeatuntilfoundaction--repeatuntilnotfoundaction)。每次动作后检查结果，按对应入口的实际实现核对点击位置和重试方式。

**禁止盲目重试、死循环和用重试掩盖真实问题。** 先定位首次偏离预期的节点、画面和动作，再修正具体原因。

1. 点击后没有看到预期变化，先核对按钮是否可操作、落点和后续识别。直接再点可能误触下一页的控件，见 [Issue #816](https://github.com/MaaEnd/MaaEnd/issues/816)。
2. 子任务失败，先查失败分支和已完成的操作。盲目重跑整个子任务可能重复提交，也会掩盖最初的故障。
3. 节点反复回跳，先查识别条件和退出路径。盲加 `max_hit` 可能让流程在错误状态中断。

对游戏动画卡死、网络波动等确实无法消除的问题，可按用户已确认的策略有限重试。新增或改变重试策略前说明重复操作的后果并确认，已批准的策略直接执行。

### 处理弹窗和加载

按[原版流程或用户已确认的设计](../../../AGENTS.md)核对主线、弹窗和加载过程。检查候选顺序、处理动作及恢复后的去向。遇到新画面先查明它对流程的影响，不能仅凭截图新增分支。

### 保留既定时序，避免盲加延迟

先核对 MaaEnd 对应入口和平台实际生效的 `rate_limit`、`pre_delay`、`post_delay`、`timeout` 和 `on_error`，包括继承值和平台覆盖。保留原有时序和失败路径，用户明确指定的差异按其决定执行。

固定延迟无法保证加载完成。先检查现有 `next` 轮询能否识别目标状态。增加等待、清零延迟或插入中间识别节点都要有对应场景的 MaaEnd 实现或用户明确决定作为依据。

> [!NOTE]
>
> 关于延迟，可扩展阅读[隔壁 ALAS 的基本运作模式](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/1.-Start#%E5%9F%BA%E6%9C%AC%E8%BF%90%E4%BD%9C%E6%A8%A1%E5%BC%8F)，其推荐的实践基本等同于我们的 `next` 字段。

### `next` 列表已是循环匹配

MaaFramework 会在未命中任何 `next` 节点时持续循环，直到任一节点命中或超时。多数中间过渡状态会在此过程中被筛掉，无需额外等待画面稳定。

需要等待画面稳定的情况只能是：

1. 后续识别依赖画面稳定**才能准确识别**。
2. 识别在动画过渡状态提前命中，需要等待动画结束再点击。
3. 设计上需要在画面稳定后交付，且识别目标与画面变化的主体分属不同区域，识别目标稳定时主体画面未稳定。

### wait_freezes 规范

`pre_wait_freezes` / `post_wait_freezes` 的工作原理是对指定区域连续截图，相邻两次截图之间做一次模板匹配，分数达标说明画面大致稳定。

目标匹配区域 `target` 未指定时会回退到节点 `action` 的 `target`，其进一步回退到节点识别结果 `reco.box`。注意 `target` 的默认值是识别结果 `reco.box`，不是节点里填写的 roi。

原则上，必须为 `pre_wait_freezes` 显式指明 `target` 区域，不得使用默认的 `reco.box`：`reco.box` 本身已经通过一次识别，再对这一局部进行模板匹配是无意义的，会退化为 `pre_delay`。

> [!NOTE]
>
> 节点属性 `"inverse": true`，或识别类型为 `DirectHit`（在某些情况下）时，识别结果 `reco.box` 为空，必须写明 `wait_freezes` 的 `target` 参数 ，否则会被静默跳过。

E7M-v2 的基本框架是 _识别 -> 操作 -> 再识别_。`pre_wait_freezes` 适用于识别后不能立刻操作，`post_wait_freezes` 适用于操作后不能立刻识别。

不关联操作的仅识别节点，例如识别点击成功，随后跳转其他流程，需要确保画面稳定的，应使用 `pre_wait_freezes` 而非 `post_wait_freezes`。

按[已确定的等待策略](../../../.agents/skills/pipeline-guide/SKILL.md)选择检测区域。加载页会自行消失且不会误命中时，无需专门加等待节点。若已确定要等按钮停止移动再点击，检测区域应覆盖实际移动的部分。使用 `post_wait_freezes` 时遵守以下限制：

- 不允许在 `"action": "DoNothing"` 的节点添加 `post_wait_freezes`。`post_wait_freezes` 必须紧跟在实际动作之后。
- 应充分利用 `next` 轮询特性，不要在执行动作后的 `next` 列表中混杂 `DirectHit` 破坏轮询。
- 非 `DirectHit` 节点若在过渡画面提前命中，先核对动作结果、稳定检测和后续识别的执行顺序。原版流程或用户已确认的设计要求先识别动作成功、再等待画面稳定时，按该顺序实现。

根据这些限制，`post_wait_freezes` 的应用场景只能是在执行动作后，无法识别动作执行成功，并且后续识别要求画面稳定再识别。典型的例子是 `Swipe` / `Scroll` 搭配 `ListCompleteRecognition`。

### OCR 写完整文本

`expected` 必须写完整文本，不写半截。同一个数组里并列写会出现的各语言文本，英文写成忽略大小写的宽松正则。**仅当 OCR 引擎对完整文本识别不稳定时**，才允许用片段或手写正则，此时必须在数组上方注释保留完整原文。详见下文 [OCR 与 i18n](#ocr-与-i18n)。

### 先复用，再新增

写新节点前，先查[组件指南](./components-guide.md)确认是否已有现成能力。

## Go Service 规范

Go Service 仅用于处理 Pipeline 难以实现的复杂图像算法或特殊交互逻辑。**整体流程仍由 Pipeline 串联，禁止在 Go 中编写大量流程代码。**

### 回调里的句柄怎么用

从 maa-framework-go v4.0.0-beta.19 起，Custom 的 `Run`、EventSink 各方法里拿到的 `ctx`、`tasker`、`controller`、`resource` 都只是**借用**，用错了不会编译报错，而是运行时出问题：

- **只在本次回调内用。** 回调返回后这些对象全部失效（`ctx.GetTasker()` 返回 `nil`，其余方法返回 `maa.ErrClosed`）。不要存进包级变量，不要交给回调返回后还在跑的 goroutine。
- **一次回调里 controller 只取一次，取到后往下传。** 每调用一次 `GetController()`，上一次拿到的那个就被销毁了，再用它是释放后使用，go-service 会随机崩溃。`GetResource()` 同理。辅助函数需要 controller 就加一个 `*maa.Controller` 参数，不要自己再从 `ctx` 取。
- **取到后先判空。** 与客户端断连时 `GetTasker()` / `GetController()` 会返回 `nil`，而回调里的空指针 panic 会直接结束整个 go-service 进程。
- **判断控制器类型用 `pienv.ControllerType()`**，不要为此去取 controller 调 `GetInfo()`。PI 协议允许 Client 省略 `PI_CONTROLLER`，需要兜底时用 `pienv.ResolveControllerKind(ctrl)`，`ctrl` 取[上面](#回调里的句柄怎么用)已经传下来的那个，仍然不要重新 `GetController()`。
- **识别未命中返回 `nil, false`。** 返回了非 nil 的结果，即使未命中，`Box` 和 `Detail` 也会写进识别详情。

```go
// ❌ capture 内部又取了一次 controller，Run 手里的 ctrl 随即失效
ctrl := ctx.GetTasker().GetController()
img := capture(ctx)
ctrl.PostClick(x, y).Wait()

// ✅ 入口取一次并判空，往下传
tasker := ctx.GetTasker()
if tasker == nil {
    return false
}
ctrl := tasker.GetController()
if ctrl == nil {
    return false
}
img := capture(ctrl)
ctrl.PostClick(x, y).Wait()
```

完整规则见 [Go Service 编写指南](../../../.agents/skills/go-service-guide/SKILL.md) 的「句柄生命周期」一节，绑定侧的变更见 [maa-framework-go beta.19 迁移指南](https://github.com/MaaXYZ/maa-framework-go/blob/v4.0.0-beta.19/docs/migration/v4.0.0-beta.19.md)。

## Cpp Algo 规范

Cpp Algo 支持原生 OpenCV 和 ONNX Runtime，但仅推荐用于实现单个识别算法。各类操作等业务逻辑推荐用 Go Service 编写。

其余规范参考 [MaaFramework 开发规范](https://github.com/MaaXYZ/MaaFramework/blob/main/AGENTS.md)。

## 配套文件

### 新增或修改任务

- `assets/tasks/*.json`
- `assets/resource/pipeline/**/*.json`
- `assets/locales/interface/*.json`（全部语言）
- `assets/interface.json`
- [节点识别验证](node-testing.md)和[安卓配方](../../../Android/profile.yaml)

### 维护 Go Custom 组件

- 在对应子包 `register.go`（倒计时沿用 `registry.go`） 中新增、更新或移除注册
- 新增或删除子包时，在 `agent/go-service/register.go` 的 `registerAll()` 中接入或移除
- 修改完成后按[桌面装配](tools-and-debug.md#桌面装配)重新构建双 Agent

### 维护 Cpp Algo Custom 组件

- 在 `agent/cpp-algo/source/main.cpp` 中通过 `MaaAgentServerRegisterCustomAction` 或 `MaaAgentServerRegisterCustomRecognition` 新增、更新或移除注册
- 修改完成后按[桌面装配](tools-and-debug.md#桌面装配)重新构建双 Agent

### 维护 Custom Schema

新增、修改、重命名或删除上述任一种 Custom 组件时：

- Action 对应 `tools/schema/custom.action.schema.json`，Recognition 对应 `tools/schema/custom.recognition.schema.json`
- 注册名有变化时，更新对应 Custom Schema 的 `enum`；重命名或删除前先更新 Pipeline 中的用法
- 参数有变化时，更新对应的参数 Schema，包括参数名、类型、是否必填和取值范围等
- 删除组件或参数时，一并清理不再使用的 Schema 规则和 `$ref`
- 复杂参数可拆到 `tools/schema/components/` 后引用
- 无参数或允许任意值透传时，无需创建空参数 Schema
- 无需修改已引用上述两个 Custom Schema 的 `tools/schema/pipeline.schema.json`

## 调试工作流

### 编辑 Pipeline

修改 `assets/resource/pipeline/**/*.json` 后，在开发工具中重新加载资源即可，无需重编译。

### 编辑 Go Service

修改 `agent/go-service/` 后，必须为目标平台重新编译。

- 桌面按[桌面装配](tools-and-debug.md#桌面装配)执行 `python -m tools.setup.build_and_install --ci --cpp-algo`。
- 安卓按[双 Agent](android-build-env.md#2-双-agent)为目标 ABI 重编 `libgo-service.so`，再按[组装](android-build-env.md#3-组装)重新打包、安装并验证。桌面命令不会更新 APK 中的原生库。

### 编辑 `interface.json`

`assets/interface.json` 是源码主文件。若通过工具修改了 `install/interface.json`，需手动同步回 `assets/interface.json`。

### 编辑 Cpp Algo

按[桌面装配](tools-and-debug.md#桌面装配)重新构建。安卓按[安卓构建](android-build-env.md)重新打包。

## 资源规范

### 分辨率：720p 基准

所有图片、坐标（`roi`、`target`、`box`）均以 **1280x720** 为基准。MaaFramework 在运行时会根据用户设备自动转换。推荐使用[开发工具](./tools-and-debug.md#开发工具)进行截图和坐标换算。

### HDR / 颜色管理

**当被提示 "HDR" 或 "自动管理应用的颜色" 等功能已开启时，不要进行截图、取色等操作**，可能导致模板效果与用户实际显示不符。

### 资源文件夹链接

本项目[桌面装配](tools-and-debug.md#桌面装配)使用 `--ci`，脚本复制资源。修改源码后重新装配，确认宿主实际加载的副本。只有[构建脚本](../../../tools/setup/build_and_install.py)未传 `--ci` 且成功建立链接时，才适用以下说明。

资源文件夹是链接状态，修改 `assets` 等同于修改 `install` 中的内容，无需额外复制。**但 `interface.json` 是文件硬链接**，git 检出新版本或被工具重写后链接会断开，修改后需手动同步或运行 构建脚本。

### 文件夹命名

**资源目录下的文件夹名禁止以下划线 `_` 开头**（如 `__Private`）。Android 打包逻辑无法处理下划线开头的目录名，会导致资源无法正确打入包内。

- 文件夹统一使用无下划线的普通命名，如 `Private`、`Button`；
- 此限制仅针对**文件夹名**。任务名（pipeline JSON 中的键名）仍可使用 `__` 前缀，如 `__AutoAltClickAltKeyDownAction`，两者互不影响。

### JSON 允许注释（JSONC）

资源 JSON 一律按 JSONC 处理，可以写 `//`、`/* */` 注释和尾逗号，`.json` 后缀不代表严格 JSON。

读仓库 JSON 的代码同样要按 JSONC 解析：Go 用 `pkg/jsonclean`（或 `resource.ReadJsonResource`），C++ 用 `Common/JsoncFile.h` 的 `OpenJsoncFile`，Node 用 `jsonc-parser`，Python 用 `json5`。

`assets/locales/**`、`tools/schema/**` 和 `package.json` 保持严格 JSON。

`.vscode/settings.json` 的 `files.associations` 已把 `assets/**`、`tests/**` 和 `tools/setup/locals/**`关联成 `jsonc`，编辑器不会报错。**在 `assets/`、`tests/` 之外新建放 JSON 的目录时，要往 `files.associations` 补一行**，否则编辑器会按严格 JSON 标红。

## OCR 与 i18n

OCR 节点会在游戏里遇到各种语言的界面，所以 `expected` 要由大家手工维护，把会出现的语言文本都写进同一个数组。当前只迁入 zh_cn、zh_tw、en_us、ja_jp、ko_kr 五种界面文案，未验证任何游戏语言。

### 写法要求

- `expected` 写完整文本，不要只写片段。例如应写 `这是一段示例内容`，而不是只写 `示例内容`。
- 会出现的各语言文本并列写进同一个 `expected` 数组。简中必写，就写你手头这份界面的原文；其它语言尽量一并补上，拿不到对应界面时不要凭猜测自己翻译，遇到再补。
- 仅当 OCR 引擎对完整文本识别不稳定（如夹杂百分号、特殊符号、易混字符），确需用片段或手写正则才能稳定命中时，才允许截断。**截断不是默认手段，而是兜底手段。**

### 英文写成忽略大小写的宽松正则

OCR 对英文单词之间的空白很不稳定，可能识别成多个空格等，所以英文条目不要写纯文本，改写成忽略大小写的正则，并在单词之间用 `\\s*`：

1. 整个正则以 `(?i)` 开头，让大小写不敏感。游戏里的英文标题经常全大写，不写 `(?i)` 会识别失败。
2. 把英文里的每个空格换成 `\\s*`：正则里写作 `\s*`，JSON 字符串里反斜杠要转义，所以文件里写两个反斜杠。
3. 单词里的其它字符照抄，一般不用转义。遇到 `(`、`)`、`+`、`[`、`]` 这类需要按字面匹配的正则元字符时，在正则里前面加一个反斜杠转义。由于内容也是 JSON 字符串，这个反斜杠还要再转义一次：文件里写两个反斜杠，正则引擎才会收到一个。

例：`Send Local Clues` → `(?i)Send\\s*Local\\s*Clues`。

例如，要匹配 `Mission (Hard)` 中的括号，JSONC 文件中写 `"(?i)Mission\\s*\\(Hard\\)"`；正则引擎收到的是 `(?i)Mission\s*\(Hard\)`。

标点要单独处理：OCR 认不出引号、撇号、点号和连字符，逐个用可缺省的 `.` 代替。

- 撇号：`Friend's Price` → `(?i)Friend.?s\\s*Price`。
- 点号：`N.A` → `(?i)N.?A`。
- 连字符：`Kilo-Nova` → `(?i)Kilo.?Nova`。
- 冒号：`Photo: Autumn Gold` → `(?i)Photo.?\\s*Autumn\\s*Gold`。

### `roi_offset`

同一条文本在不同语言下的显示宽度不一样，英文和韩文往往比中文长，`roi` 只按中文框住的话，换语言后两端会被切掉。这时用 `roi_offset` 把识别范围往两边放宽，不必改动 `roi` 本身。

`roi_offset` 的四个值依次加到 `roi` 的 `[x, y, w, h]` 上，顺序是 [left, top, right, bottom]：`x` 加上第一项、`y` 加上第二项、**宽度 `w` 加上第三项**、高度 `h` 加上第四项。第三项是宽度的增量，不是右边界：左边扩 `d` 像素时，第一项写 `-d`，第三项同时也要加 `d`；左右各扩 `d` 像素时，第三项写 `2d`。

例如 `roi` 是 `[1100, 300, 120, 40]`，想左右各扩 60 像素：左边写 `-60`，第三项写 `120`（左 60 + 右 60）：

```jsonc
"roi": [
    1100,
    300,
    120,
    40
],
"roi_offset": [
    -60,
    0,
    120,
    0
]
```

最终识别范围是 `[1040, 300, 240, 40]`：`x` 从 1100 挪到 1040，宽度从 120 变成 240，右边界从 1220 扩到 1280。左右各扩多少按实际文本估；在不影响任务流程的前提下，宁可多留一点。

`only_rec: true` 的节点不用管：它不做文字检测，`roi` 框住多少就识别多少，放宽范围帮不上忙。

## 测试

详见[节点识别验证](node-testing.md)。编写识别节点时请尽量添加测试用例。

## 常见坑

| 坑 | 处理 |
| ----------------------------------- | --------------------------------------------------------------------------------------- |
| 只顾主线，不处理弹窗/加载 | 把弹窗、加载、中间态视为正常情况 |
| 改了任务但没补文案 | 文案放到 `assets/locales/` |
| 本地能跑但是其他人不行 | 开滤镜了/帧数不同/GPU不同颜色有轻微偏差,RGB卡太死了 |
