# Android 构建环境

[配方](../../../Android/profile.yaml) 以文件自身为路径基准。上游 [MaaFwApp 66ba63e 接入说明](https://github.com/Aliothmoon/MaaFwApp/blob/66ba63ed6f7beb5bfaa712737f8a30715388c227/INTEGRATION.md) 和 [配方样例](https://github.com/Aliothmoon/MaaFwApp/blob/66ba63ed6f7beb5bfaa712737f8a30715388c227/pi-profile.sample.yaml) 是核对依据。本地 arm64-v8a 支持 Debug 构建与[未签名 Release 离线验包](#wsl-增量构建与排障)，不发布。

## 1. 依赖

MaaUtils 与 MaaDeps 版本见[桌面装配](tools-and-debug.md#桌面装配)。使用 Go 1.25.6+、Python 3.14、CMake 3.28+、Ninja 和 NDK 编 Agent。本机 Windows 使用 `D:\android-ndk-r30`。APK 编译另需与构建主机对应的 SDK、JDK 17+、平台 android-37.0、build-tools 36.0.0、CMake 3.22.1 和 NDK。用 `python tools/build_android_agents.py --check-env` 做初检，初检只验证部分路径和命令，不能证明 SDK 平台匹配。

## 2. 双 Agent

在项目根执行 `python tools/build_android_agents.py --abi arm64-v8a --maafw-version v6.1.0-rc.1`。输出 `Android/agent-dist/arm64-v8a/jniLibs/libgo-service.so` 与 `libcpp-algo.so`。MaaFwApp 的 nativeLibs 依次对应 PI 两个 Agent，追加连接标识。手机不执行桌面 child_exec，LD_LIBRARY_PATH 和 MAAFW_BINARY_PATH 指向 nativeLibs。框架库由宿主另外打入。

## 3. 组装

使用带完整 Git 历史的 MaaFwApp，固定提交 `66ba63ed6f7beb5bfaa712737f8a30715388c227`。本机授权检出位置 `.cache/MaaFwApp`，GitVersion.kt 使用提交数。设 `PI_PROFILE` 为本机视角下配方的绝对路径。`BUILD_VERSION_NAME=0.1.0`，`local.properties` 中设 `build.debugAbi=arm64-v8a`。

在宿主目录执行 `python scripts/setup_maa_framework.py --abi arm64-v8a --tag v6.1.0-rc.1`，再用 Gradle 9.4.1 执行 `:app:assembleDebug`。本机 WSL 的 SDK 位于 `/mnt/d/DevCache/e7m-build/android/sdk`，`BUILD_NDK_VERSION=28.2.13676358`。构建期打入 interface、resource、resource_adb、locales。debug APK 检查清单、资源和两套 ELF 后仍需在设备加载。使用 Shizuku 或 root 与原生控制器，保留后台虚拟屏 1280×720，前台关闭。

## 4. 装依赖时的报错

缺 Git 历史时查询 versionCode 失败。报缺 aapt.exe 时先核对 SDK 所属平台。本机 SDK 含 Linux 的 aapt，需用 Linux 工具链运行 Gradle。若下载失败先核对 MaaFramework 版本和 ABI，检查构建产物与配方顺序一致。

## WSL 增量构建与排障

本机在 Ubuntu-22.04 里运行[打包脚本](../../../tools/build_android_wsl.sh)，只生成未签名 arm64 Release。沿用 MaaEnd v3.6.0 的 `.github/workflows/android.yml:254–268` 分开复用 Gradle 缓存和 Agent 产物。Windows 保留项目、宿主检出、原工具和 APK。WSL 原生 ext4 保留独立工具、缓存、宿主完整历史和构建中间结果。宿主 `gradle.properties` 已启用并行和构建缓存，仍用 `--offline --no-daemon --max-workers=4`。

### 首次准备和日常构建

先按第 2、3 节备齐双 Agent、宿主和框架。Windows 装有 Git，WSL 需能调用 `git.exe`，另需 Linux Git、rsync、flock、Python 3.10+ 与 PyYAML。核对 WSL 和虚拟磁盘所在 Windows 卷真实可用空间，考虑工具副本、依赖和编译峰值。原缓存与宿主空闲时执行。

```bash
# 从待打包的项目工作树根目录运行
bash tools/build_android_wsl.sh prepare
bash tools/build_android_wsl.sh build
```

已有就绪环境时只执行最后一行。每棵工作树仍需备齐本树的宿主、框架和双 Agent 输入。首次准备从 `.cache/jdk-linux`、`.cache/gradle-linux/caches` 和 `/mnt/d/DevCache/e7m-build/android` 复制 JDK 17、SDK、Gradle 9.4.1 Wrapper 分发包、镜像配置、项目可写依赖与构建缓存、共享只读依赖。专用目录为 `~/.cache/e7m-v2/arm64-release`。不要在其输入副本中编辑或存放个人文件，同步时会移除源端已删的输入。

每轮核对宿主提交、完整历史和工作区。首次要求 Windows 宿主 HEAD 直接指向固定提交，复制历史并用 `git archive` 展开对应源码。后续保留同一个构建目录。脚本单独生成仅指定 `build.releaseAbi` 的宿主配置，同步配方、资源、框架版本和库、两个 Agent。修改 Go 或 C++ 后先重编双 Agent，打包只能证明与提供的二进制相符。不要同时修改输入。脚本持有独占锁直到验包和导出结束。

### 验包和恢复

- 成功时核对 Gradle 汇总、总耗时与 SHA-256。仅使用本次成功导出的 `Android/build/E7M-v2-wsl-arm64-v8a-release-unsigned.apk`。失败时旧包可能仍在，勿使用半成品。脚本检查对齐、包名、版本、ABI、调试标记，再由[验包工具](../../../tools/verify_android_release.py)核对 CRC、PI 文件集和内容、运行配置、原生库清单以及框架与双 Agent 的原件或 NDK 去符号结果。
- `Framework inventory mismatch` 表示框架输入与已验 v6.1.0-rc.1 的 16 个库名不符。按 missing 和 unexpected 检查框架版本与 ABI。验包时另核对 APK 的全部 25 个库路径，防止输入和 APK 同时出现同数异名替换。升级时先核实新版本的库清单，再调整基线。
- 锁被占用时等当前任务结束，不删锁、不另开构建。宿主不洁净或历史不全时先核对两端检出、行尾和提交数，保留改动。不要复制 Windows 的 `build`、`.gradle` 或 `local.properties` 覆盖工作目录。
- 离线依赖缺失时记录首个缺失坐标。核对项目可写缓存、共享只读缓存、Wrapper 版本和镜像配置。历史缺过 Kotlin DSL、Compose 和图标依赖。按原仓库补齐经授权的依赖后再试，保留 Lint、R8 和运行时校验。
- PI 或库不符时先核对配方、Agent 产物、框架版本及 ABI，检查是否在构建中修改输入。工具链或宿主升级时同步更新版本约束和验包基线，在空闲时保留旧专用目录，另行准备并复测。回退时按[原环境组装](#3-组装)使用原工具与完整宿主副本。构建未签名 Release 时，在副本的 `local.properties` 指定 `build.releaseAbi=arm64-v8a`，不配置签名，执行 `:app:packPiArchive :app:assembleRelease`。

## 附录：安装与排障

下列 SDK 安装命令中的 NDK 对应本机 WSL 宿主构建。Agent 单独选择工具链，见[依赖](#1-依赖)。

### 1. 装这 5 样

| 要装的东西 | 干什么用的 | 怎么装 |
| ---------------- | -------------------------------- | ----------------------------------------------------------------------------------- |
| JDK 17 及以上 | 编译 App，Gradle 要用 | Windows `winget install Microsoft.OpenJDK.21`；macOS `brew install openjdk@21`，再把 `$(brew --prefix openjdk@21)/bin` 加到 `PATH` 最前面（brew 不会自动加） |
| Android SDK | 提供各种 Android 打包工具 | [1.1](#11-装-android-sdk) |
| Android NDK | MaaFwApp 宿主 Gradle 构建（本机 `BUILD_NDK_VERSION=28.2.13676358`） | `sdkmanager --install "ndk;28.2.13676358"` |
| CMake ≥ 3.28 | 配置并构建 cpp-algo | [1.2](#12-选一份-cmake) |
| Go 1.25.6+ | 交叉编译 go-service | 见[依赖](#1-依赖) |

> [!NOTE]
>
> **这些到底是什么？** 一句话版：JDK 是跑 Gradle 的 Java 环境；Android SDK 是官方的打包工具集合；NDK 是"给 Android 编 C++ 的编译器"；CMake 是 C++ 项目的构建配置工具。装齐就行，不用深入。
>
> **Android Studio 不需要装**，命令行工具就够（想装也行）。

#### 1.1 装 Android SDK

1. 去 [Android 命令行工具下载页](https://developer.android.com/studio#command-line-tools-only) 下载对应系统的 zip。zip 里是一个 `cmdline-tools` 文件夹，解压后把它改名为 `latest`，放到 `<SDK>/cmdline-tools/` 下（`<SDK>` 是你选的 SDK 目录），让 `sdkmanager` 位于 `<SDK>/cmdline-tools/latest/bin`。
2. 把 `<SDK>/cmdline-tools/latest/bin` 和 `<SDK>/platform-tools` 加进 `PATH`。
3. 装组件：

```bash
sdkmanager --licenses
sdkmanager --install "platform-tools" "platforms;android-37.0" "build-tools;36.0.0"
sdkmanager --install "ndk;28.2.13676358"
```

> [!NOTE]
>
> **版本号里的那个点不能省：是 `platforms;android-37.0`。** API 36 以前是整数版本（`android-35`、`android-36`），从 36.1 起改成"主版本.次版本"（`android-36.1`、`android-37.0`、`android-37.1`），所以按"下一个整数"猜会猜错。写成 `android-37` 报的是 `Failed to find package`，别误判成网络问题。
>
> Agent 用 NDK 交叉编译 C++，go-service 的 cgo 也用它的 clang。本机 Windows 使用 `D:\android-ndk-r30`。上游 CI 的 `AGENT_NDK_VERSION` 为 `29.0.13599879`。这些是各自的构建记录，不要求两端使用同一版本。

#### 1.2 选一份 CMake

系统里会存在**两个** CMake，别搞混：

- **外壳自己的**：MaaFwApp 在 `build.gradle.kts` 里写死了 SDK 的 `cmake;3.22.1`。**这个你不用管**，Gradle 首次构建时自动下载。
- **agent 交叉编译用的**：`tools/build_android_agents.py` 要求 **CMake ≥ 3.28**。**这个要你装**。

装法二选一，**推荐第一种**：

| 装法 | 命令 | 说明 |
| ------------------ | ------------------------------------------- | ---------------------------------------------------- |
| **用 SDK 的**（推荐） | `sdkmanager --install "cmake;3.31.6"` | 它 ≥ 3.28 够用，**而且包里自带 `ninja`，不用再单独装** |
| 装系统 CMake | Windows `winget install Kitware.CMake`；macOS `brew install cmake` | 也行，但 Ninja 要自己保证在 `PATH` 上 |

脚本会先翻 `<SDK>/cmake/*`，再找 `PATH`，所以上面两种都认。

### 2. 配 Android SDK 路径

| 环境变量 | 必需？ | 指向 | 说明 |
| ---------------------------------------- | ---------------- | --------------------------------------------- | -------------------------------------------------- |
| `ANDROID_HOME` 或 `ANDROID_SDK_ROOT` | **必需**（二选一） | Android SDK 根目录 | 脚本靠它找 NDK / CMake / Ninja |
| `ANDROID_NDK_ROOT` | 推荐 | Agent NDK 根目录（本机 `D:\android-ndk-r30`） | `find_ndk` 依次检查 `--ndk`、`ANDROID_NDK_ROOT`、`ANDROID_NDK_HOME`、`NDK_ROOT` 和 SDK 的 `ndk` 子目录，取首个具有工具链文件的候选 |
| `JAVA_HOME` | 推荐 | JDK 根目录 | 没设时用 `PATH` 上的 `java`；装了多个 JDK 时建议设 |

### 3. 跑一次体检

```bash
python tools/build_android_agents.py --check-env
```

按上文区分 Agent 和宿主依赖。体检不会验证 APK 内的资源或实机行为。

### 4. 装依赖时的报错

#### `Warning: Failed to find package 'platforms;android-37'`

包名少了小数位。API 36 以后版本号是 `主版本.次版本`，写 `platforms;android-37.0`，见 [1.1](#11-装-android-sdk)。

> [!NOTE]
>
> 它被标成 `Warning:` 而不是 `Error:`，很容易一眼扫过去，但退出码是 **1**，而且只要命令里有一个包名写错，**整条命令都算失败**（同一条命令里的其它包也一个都不会装）。

#### `Java version 17 or higher is required`

`sdkmanager` 找到的 Java 低于 17（`JAVA_HOME` 或 `PATH` 上的 `java` 太旧）。装一个 JDK 17+ 并设置 `JAVA_HOME`，然后重开一个终端再试。

#### `CMake was unable to find a build program corresponding to "Ninja Multi-Config"`

配置阶段找不到 Ninja。按 [1.2](#12-选一份-cmake) 装 SDK 的那份 CMake（自带 `ninja`）即可，脚本会自动找到它。

> [!NOTE]
>
> 体检说 Ninja OK、你手敲 `ninja --version` 却没输出，是正常的——脚本找的是 `<SDK>/cmake/*/bin` 里那份，不在 `PATH` 上，以体检结果为准。真要自己加就**追加到末尾**（放前面会让那份 CMake 3.22.1 遮蔽新装的版本）。

#### `CMake >= 3.28 required, but the newest one found is 3.22.1`

系统里只有旧版 CMake，装法见 [1.2](#12-选一份-cmake)。
