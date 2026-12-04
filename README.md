<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img alt="LOGO" src="https://cdn.jsdelivr.net/gh/MaaAssistantArknights/design@main/v1/icons/maa-logo_512x512.png" width="200" height="200" />
</p>

<h1 align="center">M7A</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（亚服・简体中文）自动化辅助工具<br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

---

## 功能列表

当前基于 **亚服（简体中文）** 开发，仅支持亚服（后续将逐步补充其他区服覆写层）：

| 任务名称 | 状态 | 功能说明 |
| --- | --- | --- |
| **开启游戏** (`StartUp`) | ✅ 已支持 | 自动拉起游戏（亚服包名 `com.stove.epic7.google`）、关闭登录公告、等待协议页点击登录、自动关闭友情点弹窗并确认进入大厅主页 |
| **竞技场** (`ArenaDaily`) | ✅ 已支持 | 自动进入普通竞技场 → 切换 NPC 对战 → 循环挑战（支持扫荡与扫荡用尽后自动战斗双路径）、自动处理段位/装备提示弹窗、友情点购买额外旗帜及上限判定，完成后自动返回大厅主页 |
| **秘密商店** (`SecretShop`) | ✅ 已支持 | 支持在主页通过左侧 OCR 自动进入或在商店页直接启动，支持自定义填写刷新次数，自动识别并购买圣约书签与神秘奖牌、HSV 预筛 85 级传说装备停靠提醒、实时彩色统计播报、自动跳过已售罄与处理派遣弹窗，结束后返回主页 |
| **圣域收菜** (`SanctuaryDaily`) | ✅ 已支持 | 从大厅或圣域主界面启动，依次收取欧勒毕斯之心与精灵之森的可领取资源。仍有指挥总部的版本可处理已完成的派遣，优先再次派遣。完成后默认返回大厅 |
| **骑士团日常** (`GuildDaily`) | ✅ 已支持 | 从大厅或骑士团主界面开始，自动签到、进入「骑士团活动」完成团员资源支援并领取每周任务奖励（兼容旧版捐赠入口），完成后自动返回大厅 |
| **日常领奖** (`DailyCollect`) | ✅ 已支持 | 从大厅开始，依次完成免费圣约单抽、成就/声望领奖、邮箱全部领取和宠物领礼，每项结束后自动返回大厅 |
| **宠物日常** (`PetDaily`) | ✅ 已支持 | 兼容插画/酒馆大厅，通过快捷菜单自动领取宠物每日礼物、进入宠物小屋完成每日免费领养与 50 雌蕊圣叶照顾，完成后返回大厅 |
| **每日商店** (`DailyShop`) | ✅ 已支持 | 从大厅进入商店，依次切换「一般」与「竞技场」页签，核对货币图标与总价后购买友情点体力/旗帜与征服点体力，已购或售罄自动跳过并返回大厅 |
| **深渊净化** (`AbyssPurify`) | ✅ 已支持 | 从大厅进入「战斗 → 深渊」，兼容旧版入场券净化与新版无净化入口幂等收尾，完成后安全返回大厅 |
| **世界首领** (`WorldBossDaily`) | ✅ 已支持 | 从大厅经骑士团进入世界首领，自动编队/选辅助/跳动画/结算领奖，休战或次数耗尽时快速幂等返回大厅 |
| **讨伐连刷** (`HuntDaily`) | ✅ 已支持 | 从大厅进入「战斗 → 讨伐」，支持选择五种讨伐与四档难度（中级/上级/地狱级/异界），自动切离快速战斗、循环连刷并处理体力/满包/网络断线弹窗，结束后返回大厅主页 |
| **精灵祭坛** (`AltarDaily`) | ✅ 已支持 | 从大厅进入「战斗 → 一般 → 精灵祭坛」，支持 `auto` 自动选择当日开放祭坛或指定属性与难度（中级/上级/地狱级），自动切离快速战斗并连刷，结束后返回大厅 |
| **异界之隙** (`RiftDaily`) | ✅ 已支持 | 从大厅进入「战斗 → 异界之隙（龟裂）」，支持选择中级/上级/地狱级，自动处理通关轻触领奖核心、完成奖励结算与重复挑战，结束后返回大厅 |
| **冒险与支线** (`SideStoryDaily`) | ✅ 已支持 | 支持从大厅进入 `Episode`（后记/冒险当前关卡）或接管当前支线准备战斗页，自动完成辅助英雄/选择队伍两步准备、切离快速战斗并连刷，结束后返回大厅 |

> 各功能在亚服实机环境下的参考耗时与性能基线请参阅 [各功能参考耗时文档](./docs/performance.md)。后续每完成一个阶段性新功能，本列表将同步更新。

---

## 运行环境要求

- **操作系统**：Windows 10 / 11（64 位）
- **安卓模拟器**：推荐 **MuMu 模拟器**（其他支持 ADB 的模拟器亦可）
  - 分辨率要求：**16:9 横屏**，建议 `1920×1080`（短边 `1080`，DPI 默认）
  - 需在模拟器设置中开启 **ADB 调试**
- **Python 环境**：Python `3.10` ~ `3.12`（因部分复杂任务依赖 Python 自定义 Agent）

---

## 在本机使用指南

### 方式一：下载 Release 整合包（推荐日常使用）

1. 前往本仓库的 [Releases](https://github.com/Kirep-06/M7A/releases) 页面，下载最新的 `M7A-win-x86_64-*.zip` 并解压到**纯英文路径**（如 `D:\M7A`）。
2. 确保本机已安装 Python，并安装运行 Agent 所需的依赖：
   ```powershell
   pip install maafw>=5.0 opencv-python json-with-comments
   ```
3. 启动安卓模拟器并确保分辨率为 `1920×1080`（16:9 横屏）。
4. 双击运行解压目录中的 `MFAAvalonia.exe`：
   - 在控制器设置中选择你的模拟器 ADB 设备；
   - 在资源包选项中选择 **亚服（简体中文）**；
   - 勾选需要执行的任务（如「开启游戏」「竞技场」），点击开始即可。

「圣域收菜」需要解锁相应建筑。可在 `assets/resource/pipeline/sanctuary.json` 的 `SanctuaryDaily` 节点中将 `do_orbis`、`do_forest`、`do_dispatch` 分别设为 `false` 来跳过对应建筑，或将 `back_to_home` 设为 `false` 以停留在圣域。改版后的圣域会跳过指挥总部。新版欧勒毕斯之心只处理明确的资源或遗物领取入口，每月自选奖励由玩家领取。

「日常领奖」从简体中文大厅开始，可以排在「开启游戏」之后。四项默认开启，从源码运行时可在 `assets/resource/pipeline/daily_collect.json` 的 `custom_action_param` 中将对应开关设为 `false`。

### 方式二：从源码运行（推荐二次开发 / 尝鲜）

1. **克隆仓库**（包含 `MaaCommonAssets` 子模块，用于提供 OCR 模型）：
   ```powershell
   git clone --recursive https://github.com/Kirep-06/M7A.git
   cd M7A
   ```
   > 如果克隆时漏了 `--recursive`，可补跑：`git submodule update --init --recursive`

2. **创建 Python 虚拟环境并安装依赖**：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r tools/requirements.txt
   ```

3. **配置本地 OCR 模型**（自动将 `ppocr_v6/small` 复制到 `assets/resource/model/ocr/`）：
   ```powershell
   python tools/configure.py
   ```

4. **校验资源包完整性**：
   ```powershell
   python check_resource.py assets/resource
   ```
   看到 `All directories checked.` 即表示资源均可正常加载。

5. **启动运行**：
   - 使用 **VS Code** 安装 `MaaSupport` 扩展，直接加载 `assets/interface.json` 进行单步调试或运行；
   - 或下载 [MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia/releases)，将本项目作为资源目录加载（注意 `assets/interface.json` 中 `agent.child_exec` 需指向已安装 `maafw` 的 Python 环境）。

运行「骑士团日常」前需先加入骑士团，并停在大厅或骑士团主界面。金币捐赠、勇气证据捐赠、援助、每周领奖和返回大厅默认开启，可在 `assets/resource/pipeline/guild.json` 的 `GuildDaily` 节点内分别调整 `do_donate_gold`、`do_donate_proof`、`do_aid`、`do_weekly_task` 和 `back_to_home`。

---

## 项目结构

```text
M7A/
├── assets/
│   ├── interface.json            # 任务入口、控制器与区服资源配置
│   └── resource/                 # 亚服（简体中文）主资源目录（pipeline / image / model）
├── agent/                        # Python 自定义 Agent（复杂状态机与策略逻辑）
├── tools/                        # OCR 配置、打包脚本、Schema 与截图裁剪工具
└── check_resource.py             # 资源包加载校验脚本
```

---

## 常见问题

遇到连接、识别或环境问题，请先查阅 [常见问题](./docs/zh_cn/develop/faq.md)。

---

## 致谢与许可

- 核心驱动：**[MaaFramework](https://github.com/MaaXYZ/MaaFramework)**
- 图形界面：**[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)**
- 上游项目：**[zNine0414/M7A](https://github.com/zNine0414/M7A)**
- 秘密商店逻辑与图标参考：**[steven010116/epic7autoBookmark](https://github.com/steven010116/epic7autoBookmark)**（MIT License）
- 本项目基于 [MIT License](./LICENSE) 开源。
