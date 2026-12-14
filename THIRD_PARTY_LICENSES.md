# 第三方开源组件与许可声明（Third-Party Licenses）

## 1. 项目分发边界说明

E7M（`Kirep-06/E7M`）面向最终用户提供 Windows 与 Android 预构建发行包（Releases）及公开文档。本项目严格遵守所使用第三方开源组件的许可证条款：

- **公开仓库内容**：公开仓库包含使用说明、玩家教程、第三方开源合规文档、Issue 模板、Mirror酱 同步工作流，以及对所有 GPL / AGPL 上游壳体的**全部本地修改补丁**（Corresponding Source 补丁）。
- **组件解耦边界**：
  - 核心自动化引擎 `MaaFramework` 以独立进程 / 动态链接库（LGPL-3.0）方式调用。
  - Windows 桌面壳体 `MFAAvalonia`（GPL-3.0）与 Android 宿主壳体 `MaaFwApp`（AGPL-3.0）均为独立上游项目，本项目对其所做的全部定制修改均以 `.patch` 补丁形式完整公开。
  - 任何用户均可基于上游对应版本源码 + 本仓库公开补丁自行重新编译并替换对应开源壳体。

---

## 2. 第三方开源组件清单

| 组件名称 | 上游仓库 | 许可证 | 使用方式 | 本项目本地修改补丁 |
| --- | --- | --- | --- | --- |
| **MaaFramework** | [MaaXYZ/MaaFramework](https://github.com/MaaXYZ/MaaFramework) | **LGPL-3.0** | 核心自动化框架，通过独立进程与标准动态链接库接口调用 | 无本地修改 |
| **MFAAvalonia** | [MaaXYZ/MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) | **GPL-3.0** | Windows 桌面端 GUI 宿主壳体 | [`tools/mfaavalonia-build.patch`](./tools/mfaavalonia-build.patch) |
| **MaaFwApp** | [Aliothmoon/MaaFwApp](https://github.com/Aliothmoon/MaaFwApp) | **AGPL-3.0** | Android 端宿主壳体与后台虚拟屏运行时 | [`android/maafwapp-*.patch`](./android/)（见下表） |
| **OpenCV** | [opencv/opencv](https://github.com/opencv/opencv) | **Apache-2.0** | 图像处理与视觉识别依赖库（Windows / Android `arm64-v8a`） | 无本地修改 |

---

## 3. 本地补丁明细

### 3.1 MFAAvalonia（GPL-3.0）

- `tools/mfaavalonia-build.patch`：适配 E7M 窗口图标、默认更新源（Mirror酱 `rid=E7M`）与 Windows 便携包构建参数。

### 3.2 MaaFwApp（AGPL-3.0）

基于上游提交 `1736e50deef562dc7bc0addf7c232a64897b55ac`，按顺序应用以下补丁：

- `android/maafwapp-build.patch`：定制应用标识、构建变体及签名配置。
- `android/maafwapp-agent.patch`：适配 E7M Python Agent 运行时解包与复用逻辑。
- `android/maafwapp-resolution.patch`：默认 1920×1080 后台虚拟屏分辨率预设。
- `android/maafwapp-hide-accessibility.patch`：隐藏无障碍提权入口，聚焦 Shizuku 后台虚拟屏方案。
- `android/maafwapp-shizuku-readiness.patch`：改进 Shizuku 授权与服务就绪状态检测。
- `android/maafwapp-update-config.patch`：将应用内更新标识与 Mirror酱 跳转链接配置为 `E7M`。

---

## 4. 许可证文本获取

- AGPL-3.0 完整文本见仓库根目录 [`LICENSE`](./LICENSE)。
- LGPL-3.0、GPL-3.0 与 Apache-2.0 完整条款可参见官方页面：
  - <https://www.gnu.org/licenses/lgpl-3.0.html>
  - <https://www.gnu.org/licenses/gpl-3.0.html>
  - <https://www.apache.org/licenses/LICENSE-2.0>
