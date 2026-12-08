# 宠物日常模块（PetDaily）技术说明

本文档记录 `PetDaily` 模块的架构设计、实机界面流程、关键坐标/ROI 标定、防误耗护栏与接入方式，便于后续维护与功能扩展。

---

## 1. 模块组成

| 文件 | 职责 |
| --- | --- |
| `assets/resource/pipeline/pet_daily.json` | 定义任务入口 `PetDaily`、`PetDailyHome`、`PetDailyCore`、网络弹窗 `[JumpBack]` 以及全部模板/OCR 纯识别节点。 |
| `agent/actions/pet_daily_action.py` | 注册自定义动作 `pet_daily_core`（`PetDailyCore`），编排大厅礼物领取、免费领养、每日 50 雌蕊圣叶照顾与安全回大厅。 |
| `agent/main.py` | 追加 `import pet_daily_action`，在 AgentServer 启动时自动注册自定义动作。 |
| `assets/resource/image/pet_daily/menu_gift_bubble.png` | 快捷菜单内「宠物小屋」图标右上角的每日礼物气泡模板（`50×54`）。 |

---

## 2. 入口参数与适用环境

- **适用区服与分辨率**：亚服简体中文，`1920×1080` 横屏（短边 `1080`）。
- **大厅兼容性**：同时支持**插画大厅**与**酒馆大厅**（通过 `PetDailyHome` = `HomeFlag` OR `OCR_DailyHomeMenu` 识别大厅，并统一走右上角四格快捷菜单 `[::]` 进入宠物小屋与领取礼物）。
- **自定义动作参数**（`PetDailyCore.action.param.custom_action_param`）：
  - `claim_lobby_gift`（默认 `true`）：打开快捷菜单，识别并点击宠物礼物气泡直接领取每日礼物。
  - `free_adopt`（默认 `true`）：进入宠物小屋完成每日 1 次免费领养。
  - `pet_interact`（默认 `true`）：在宠物小屋查找未满好感度的宠物，执行每日 1 次「50 雌蕊圣叶」照顾。
- **幂等重入**：支持从大厅、快捷菜单、宠物小屋、领养弹窗、宠物详情页或照顾弹窗任意状态启动；已完成项自动跳过。

---

## 3. 实机界面流程与关键坐标/ROI（1920×1080）

### 3.1 快捷菜单与大厅礼物
1. 在大厅点击右上角四格快捷菜单 `(1860, 52)`。
2. 校验 `OCR_PetDailyMenuEntry`（`^宠物\s*小屋$`，ROI `[1480, 370, 260, 100]`）确认菜单已展开。
3. 匹配 `Find_PetDailyMenuGiftBubble`（模板 `pet_daily/menu_gift_bubble.png`，ROI `[1600, 260, 160, 130]`，阈值 `0.75`）：
   - 命中则点击气泡中心，奖励吐司（如 100 行动力）弹出后自动消失，菜单保持展开；
   - 未命中则判定无待领礼物，跳过。

### 3.2 宠物小屋与免费领养
1. 在快捷菜单点击 `OCR_PetDailyMenuEntry` 并通过 `PetDailyClickMenuIcon`（`target_offset: [0, -40, 0, 0]`）落点到小屋图标中心。
2. 在宠物小屋（`OCR_PetDailyHouse` ROI `[60, 0, 340, 110]`）点击底部绿色「领养」按钮（`OCR_PetDailyAdoptEntry`，ROI `[1160, 930, 370, 120]`）。
3. 在领养弹窗（`OCR_PetDailyAdoptPage` ROI `[290, 80, 320, 100]`）：
   - 左侧单抽绿钮区域为 `[540, 865, 420, 105]`，可用免费领养时内部显示「免费 领养」，上方气泡显示「可免费领养1/1！」（`OCR_PetDailyFreeAdoptBubble` ROI `[580, 780, 360, 95]`）。
   - 右侧十连绿钮位于 `x > 960`，不在免费按钮 ROI 内。
   - 弹窗底部存在静态背景说明文字「领养券可在商店购买」，不得作为付费弹窗误判依据。

### 3.3 好感度照顾（50 雌蕊圣叶）
1. 游戏内「照顾宠物」无 0 消耗互动项，仅提供**每日 1 次 50 雌蕊圣叶（好感度 +20）**与**宠物玩具**两项。
2. 在宠物小屋右侧列表（`x = 1680`，`y` 依次为 `415 / 515 / 600 / 685 / 770 / 855`）依次点选宠物卡片进入详情页（`OCR_PetDailyPetDetail` = `^好感度$`，ROI `[1100, 250, 280, 100]`）。
3. 若当前宠物好感度为 `Max`（`OCR_PetDailyAffinityMax` ROI `[1120, 325, 280, 65]`），继续点选下一只宠物；找到未满好感宠物后点击左下「照顾」（`OCR_PetDailyCareEntry` ROI `[50, 945, 350, 110]`）。
4. 在「照顾宠物」弹窗（`OCR_PetDailyCareModal` ROI `[760, 190, 400, 90]`）：
   - 底部确认按钮实机文字坐标：`50` 位于 `[1016, 818, 44, 37]`，`照顾` 位于 `[1185, 816, 69, 40]`，`取消` 位于 `[689, 814, 73, 43]`。
   - 今日圣叶次数未用尽时默认选中第一项「雌蕊圣叶」，底部按钮显示 `50` + `照顾`；
   - 今日圣叶次数已用尽时游戏自动切换至「宠物玩具」，底部数字变为 `1`（不再命中 `^50$`）。

### 3.4 安全返回大厅
- 通过 `KEY_BACK = 4` 逐级返回并轮询 `PetDailyHome`；
- 按过返回键后检测 `OCR_PetDailyExitPrompt`（`退出游戏|结束游戏`），若误触发则点击「取消」并停止继续发返回键。

---

## 4. 防误耗与安全护栏

1. **严禁付费领养**：必须命中左侧按钮 ROI 内的 `OCR_PetDailyFreeAdopt`，且校验识别文本含「免费」、不含零次数与付费词；连续 2 帧未命中直接跳过。
2. **宠物满包兼容**：识别 `OCR_PetDailyFull` 时优先点击关闭/取消，存在消耗提示时强制取消。
3. **严禁消耗宠物玩具**：照顾弹窗必须同时满足 `OCR_PetDailyCareStigmaCost`（`^50$`）、`OCR_PetDailyCareStigma`（`雌蕊圣叶`）与 `OCR_PetDailyCareOnceHint`（`一天仅能使用1次`），且不命中 `OCR_PetDailyCareUsed` 才允许点击「照顾」；任一不满足立即点击「取消」跳过。
4. **中断与断线恢复**：所有循环与点击前均检查 `context.tasker.stopping`；网络弹窗恢复采用「3 秒节流 + 未命中业务界面时即时补检」，兼顾容错与识别速度。

---

## 5. 接入与校验命令

- **静态校验**：
  ```powershell
  .\.venv\Scripts\python.exe check_resource.py assets/resource
  .\.venv\Scripts\python.exe -m py_compile agent/actions/pet_daily_action.py agent/main.py
  ```
- **`assets/interface.json` 建议接入项**：
  ```json
  {
      "name": "宠物日常",
      "entry": "PetDaily"
  }
  ```
  （如需单项开关，可在 `option` 中覆盖 `PetDailyCore.action.param.custom_action_param` 的三个布尔字段。）
