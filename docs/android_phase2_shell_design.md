# Android 端两阶段架构演进设计（空壳 APK 与资源解耦）

本文档说明 E7M Android 端从「一期：全量内嵌 APK」向「二期：纯开源空壳 APK + 在线资源热更新」演进的架构方案、资产格式契约与老用户无缝迁移路径。

---

## 1. 一期现状（当前实现）

一期以稳定交付与零迁移成本为首要目标，在私有仓库内完成全量构建并跨仓发布到公开仓库 `Kirep-06/E7M`：

1. **双端 Cython `.so` 编译**：Android 构建阶段使用 NDK 将 Python 业务模块交叉编译为 `arm64-v8a` 原生 `.so` 扩展（保留轻量入口 `agent/main.py`），连同 `interface.json` 与 `resource*` 一起打包进 APK 的 `assets/pi.zip`。
2. **开源合规边界**：对 `MaaFwApp`（AGPL-3.0）的全部本地修改均以 `android/maafwapp-*.patch` 形式公开在 `Kirep-06/E7M` 仓库中，任何人均可通过上游源码与补丁复现宿主壳体。
3. **同签名平滑升级**：沿用既有的 Release 签名密钥库与应用包名（`com.aliothmoon.maafw.e7m`），发版时推送 `E7M-android-<tag>.apk` 至公开仓 Releases 与 Mirror酱，老用户直接覆盖安装即可完成升级。

---

## 2. 二期目标架构（纯开源空壳 APK + 在线资源拉取）

二期将 **AGPL 开源宿主壳体** 与 **E7M 业务资源包** 彻底解耦，实现「壳体低频更新、业务资源高频热更」：

### 2.1 纯开源空壳 APK

- **内容边界**：二期 APK **不再内嵌业务 `assets/pi.zip`**，仅包含：
  - 基于公开 `android/maafwapp-*.patch` 构建的 `MaaFwApp` 壳体；
  - `MaaFramework` 原生动态库（`arm64-v8a`）；
  - `MaaAgentCoreAndroid` 运行时底座（CPython 3.13 + `maa` + NumPy + OpenCV `cv2.so`）；
  - 资源下载、校验与原子切换引导模块。
- **构建方式**：空壳 APK 完全可由公开仓库直接构建，仅在底层框架（`MaaFramework`、`MaaFwApp`、CPython 或 OpenCV）升级时才需要发布新版本 APK。

### 2.2 在线拉取与热更新流程

1. **首次启动 / 版本检查**：
   - 启动时检查应用私有目录中是否存在已校验的业务资源；若缺失或有新版本，引导拉取资源包 `E7M-Resource-android-arm64-<tag>.zip`。
   - **下载源优先级**：已配置 Mirror酱 CDK 时优先走 Mirror酱 高速通道（复用 `rid=E7M`，新增 `android-resource` 或按平台资源包规则分发）；未配置或失败时自动回退至公开仓库 `Kirep-06/E7M` 的 GitHub Releases。
2. **完整性校验与原子解压**：
   - 下载资源包与同版本 `SHA256SUMS.txt` 至临时目录 `files/e7m_resource/staging/`；
   - 校验 SHA-256 摘要与内置清单兼容性；
   - 校验通过后执行目录原子切换：`current/` → `backup/`，`staging/` → `current/`；若加载失败则自动回滚至 `backup/`，避免半截解压导致应用不可用。
3. **运行时加载**：
   - `MaaFwApp` 从 `files/e7m_resource/current/` 读取 `interface.json`、`resource*` 与 `agent/main.py`，保持与一期完全一致的运行与任务调度体验。

---

## 3. 资产格式契约（`E7M-Resource-android-arm64-<tag>.zip`）

为保证空壳 APK 与离线/在线资源包长期兼容，Android 资源包遵循以下固定契约：

```text
E7M-Resource-android-arm64-<tag>.zip
├── manifest.json                 # 资源包元数据与壳体兼容性声明
├── interface.json                # interface_version == 2，固定入口 agent/main.py
├── resource/                     # 主区服资源（pipeline / image / model）
├── resource_*/                   # 其他区服最小化覆写层（如 resource_cn、resource_bili）
└── agent/
    ├── main.py                   # 唯一保留的 Python 入口脚本
    └── **/*.so                   # arm64-v8a Cython 编译扩展（禁止包含明文业务 .py）
```

`manifest.json` 关键字段约定：

| 字段 | 示例值 | 用途 |
| --- | --- | --- |
| `version` | `"v1.5.0"` | 与 `interface.json` 的 `version` 一致，用于版本比对 |
| `abi` | `"arm64-v8a"` | 校验设备与壳体 ABI 一致性 |
| `python_abi` | `"cp313"` | 校验 Cython `.so` 与底座 CPython 主次版本匹配 |
| `maafw_version` | `"v5.15.0"` | 声明所依赖的最低 `MaaFramework` 版本 |
| `min_shell_version_code` | `1000` | 低于该版本号的空壳 APK 提示先更新壳体再拉取资源 |

---

## 4. 老用户无缝迁移路径

1. **包名与签名不变**：二期空壳 APK 继续使用 `com.aliothmoon.maafw.e7m` 与同一发布密钥签名，老用户直接覆盖安装，无需卸载重装。
2. **用户数据全量保留**：覆盖安装后，系统完整保留应用私有目录下的用户任务配置、Shizuku 授权记录、定时配置与秘密商店运行断点；仅迁移资源目录。
3. **首次启动自动迁移**：
   - 空壳启动时若检测到旧版内嵌 `pi` 解包目录但尚无 `files/e7m_resource/current/manifest.json`，自动清理旧版只读资源缓存（不动用户配置目录），并弹出「下载最新资源包」引导；
   - 下载并校验成功后立即恢复可用状态，原有任务队列可直接运行。
4. **过渡期兼容**：发布二期空壳的首个版本周期内，在 Release Notes 与软件内更新提示中明确标注「本次升级为轻量化空壳，首次启动将自动拉取业务资源」，确保老用户预期清晰、无感切换。
