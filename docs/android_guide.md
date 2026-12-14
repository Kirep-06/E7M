# E7M Android 客户端

## 安装与首次运行

需要 Android 10 或更新版本，并安装亚服简体中文《第七史诗》（`com.stove.epic7.google`）。APK 默认仅构建 `arm64-v8a` 架构（适配主流 64 位安卓真机以减小安装包体积）。先打开游戏并完成账号登录。

1. 在仓库的 **Releases** 下载并安装签名版 `E7M-android-<版本标签>.apk`。测试时也可以在 **Actions → Build Android APK** 的运行详情下载 `E7M-Android-debug`，解压后安装其中的 APK。首次侧载时，系统可能要求给文件管理器授予「安装未知应用」权限。
2. 安装并打开 Shizuku。Android 11 及以上可在开发者选项开启「USB 调试」和「无线调试」，在 Shizuku 点「配对」，用系统无线调试中的配对码完成配对，再回 Shizuku 点「启动」。Android 10 用 USB 调试连接电脑，执行 Shizuku 显示的启动命令。非 Root 启动需要在每次重启后重新启动 Shizuku。详见 [Shizuku 官方指南](https://shizuku.rikka.app/zh-hans/guide/setup/)。
3. 打开 E7M，授予通知权限，在提权方式中选择 Shizuku 并允许授权，等待服务连接与资源解包。选择「亚服（简体中文）」，把「启动游戏（后台）」放在任务队列首项并运行，确认虚拟屏能进入游戏主页。
4. 验证 Agent 与识别时，把「启动游戏（后台）」和「秘密商店」放在同一队列中，把刷新次数设为 0。当前店铺已出现的目标道具仍可能被购买。查看运行日志确认 Agent 已连接、任务顺利结束，并在运行时切回桌面确认手机仍可正常使用。

## 虚拟屏与系统权限

配方启用后台模式，默认虚拟屏为 1920×1080、280 dpi、16:9 横屏。游戏画面在虚拟屏中运行，手机主屏可继续使用。任务要从虚拟屏内启动游戏，因此每组队列都将「启动游戏（后台）」排在最前。

- 若切换应用后服务中断，在系统电池设置中给 E7M 和 Shizuku 允许后台运行，按 ROM 提供的选项开启自启动。保留运行通知，首次验证时保持亮屏。
- 若小米、POCO 或 Redmi 设备已连接 Shizuku 但截屏或输入失败，检查开发者选项中的「USB 调试（安全设置）」。若 OPPO 或一加设备限制 ADB 权限，按 Shizuku 官方指南检查开发者选项中的「权限监控」。系统选项名称随 ROM 版本变化。 [Shizuku 常见问题](https://shizuku.rikka.app/zh-hans/guide/setup/#%E9%80%9A%E8%BF%87%E6%97%A0%E7%BA%BF%E8%B0%83%E8%AF%95%E5%90%AF%E5%8A%A8-%E9%80%9A%E8%BF%87%E8%BF%9E%E6%8E%A5%E7%94%B5%E8%84%91%E5%90%AF%E5%8A%A8-adb-%E7%9A%84%E6%9D%83%E9%99%90%E5%8F%97%E9%99%90)。
- 如游戏未进入虚拟屏，先核对游戏包名与「启动游戏（后台）」的排队位置，再从 E7M 导出运行日志。

## GitHub Actions 构建与发布

推送指向包含发布工作流的提交的 `v*` 版本标签（如 `v1.2.3` 或 `v1.2.3-beta.1`）后，**Build & Release** 会构建 Windows 和 Android，在同一个 GitHub Release 上传 Windows ZIP、Android Release APK 和覆盖两者的 `SHA256SUMS.txt`。带预发布后缀的版本会标记为预发布。

```bash
git tag v1.2.3
git push origin v1.2.3
```

手动运行 **Build & Release** 默认只构建 Windows。勾选 `build_android` 可同时构建 Android，两种手动运行方式均通过 Actions 提供构建产物。也可手动运行 **Build Android APK** 单独构建 Android，推送 `feat/android-maafwapp` 分支同样会触发它。

### 配置 APK 签名

用 JDK 的 `keytool` 创建发布密钥库。已发布过签名版时，继续使用原有密钥库和别名，确保用户可以覆盖安装。

```bash
keytool -genkeypair -keystore e7m-release.jks -storetype JKS -alias e7m-release -keyalg RSA -keysize 2048 -validity 10000
```

在 Bash 中执行 `base64 < e7m-release.jks | tr -d '\r\n'` 得到单行 Base64，也可在 PowerShell 中执行 `[Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path .\e7m-release.jks).Path))`。在 GitHub 仓库的 **Settings → Secrets and variables → Actions → Repository secrets** 添加以下四项，妥善备份密钥库和密码，并避免将它们提交到仓库。

| Secret | 值 |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | 密钥库文件的 Base64 内容 |
| `ANDROID_KEYSTORE_PASSWORD` | 密钥库密码 |
| `ANDROID_KEY_ALIAS` | 密钥别名，如 `e7m-release` |
| `ANDROID_KEY_PASSWORD` | 该别名对应的私钥密码 |

四项齐全时，工作流会对齐、签名并校验 APK，发布为 `E7M-android-<版本标签>.apk`。如有任一项为空，构建仍会完成，APK 将以 `E7M-android-<版本标签>-unsigned.apk` 发布，签名后才可安装。Android 构建还会上传单独的 Debug APK 供测试。已装版本和待安装 APK 签名不同时，Android 会要求卸载旧包或改用同一密钥签名的 APK。卸载前请备份配置并导出日志。

## 本地构建

本地构建需要 JDK 17、Python 3.12、Git、Ninja 和 Android SDK 命令行工具。先用 Android Studio SDK Manager 或 `sdkmanager` 安装 `platforms;android-37.0`、`build-tools;36.0.0`、`ndk;28.2.13676358` 和 `cmake;3.22.1`，并配置 `ANDROID_HOME`。下面命令从 E7M 根目录运行，示例使用 Bash。重新打包资源时，将 `E7M_ANDROID_ASSETS` 指向新的输出目录。

```bash
git submodule update --init assets/MaaCommonAssets

export PI_PROFILE="$PWD/android/pi-profile.yaml"
export E7M_ANDROID_ASSETS="$PWD/android-bundle"
export E7M_ANDROID_AGENT_DIST="$PWD/android-agent-dist"
export BUILD_NDK_VERSION=28.2.13676358
version=$(git describe --always --tags --match 'v[0-9]*.[0-9]*.[0-9]*')
export BUILD_VERSION_NAME=$(printf '%s' "${version#v}" | tr -c 'A-Za-z0-9._+-' '-')
export BUILD_VERSION_CODE=$(git rev-list --count HEAD)

python -m pip install json-with-comments
python tools/prepare_android_bundle.py "$E7M_ANDROID_ASSETS" --version "$BUILD_VERSION_NAME"

git clone --no-checkout https://github.com/Aliothmoon/MaaFwApp.git ../MaaFwApp
git -C ../MaaFwApp switch --detach 1736e50deef562dc7bc0addf7c232a64897b55ac
git -C ../MaaFwApp apply "$PWD/android/maafwapp-build.patch" \
  "$PWD/android/maafwapp-agent.patch" \
  "$PWD/android/maafwapp-resolution.patch" \
  "$PWD/android/maafwapp-hide-accessibility.patch" \
  "$PWD/android/maafwapp-shizuku-readiness.patch" \
  "$PWD/android/maafwapp-update-config.patch"

e7m="$PWD"
cd ../MaaFwApp
echo 'build.releaseAbi=arm64-v8a' >> local.properties
python scripts/setup_maa_framework.py --tag v5.15.0
python scripts/build_agent_bundle.py --out "$E7M_ANDROID_AGENT_DIST" \
  --core-tag 3.13.15-maafw5.15.0 --abi arm64-v8a
python "$e7m/android/build_opencv.py" --agent-dist "$E7M_ANDROID_AGENT_DIST" \
  --ndk "$ANDROID_HOME/ndk/$BUILD_NDK_VERSION" --cmake "$ANDROID_HOME/cmake/3.22.1/bin/cmake"
python "$e7m/android/slim_agent.py" "$E7M_ANDROID_AGENT_DIST/arm64-v8a/bundle"
./gradlew :app:assembleDebug :app:assembleRelease
```

APK 位于 MaaFwApp 的 `app/build/outputs/apk/{debug,release}/`。从 Windows PowerShell 构建时，使用 `$env:变量名` 设置环境变量，使用 `.\gradlew.bat` 运行 Gradle，CMake 路径使用 `bin/cmake.exe`。需要可安装的 Release 包时，在 Gradle 构建前通过环境变量设置 `KEYSTORE_PATH`、`KEYSTORE_PASSWORD`、`KEY_ALIAS` 和 `KEY_PASSWORD`。

APK 的版本名取自 E7M 的 Git 标签或提交，版本代码取自提交计数。连续发布使用同一条 Git 历史及同一签名。若用同一提交反复构建资源，更新 APK 后在 E7M 设置内执行「重新解压资源」，再跑任务。

Android 包在构建时复制资源并生成独立的 Project Interface。MaaFwApp 从资源根目录启动 `agent/main.py`，由 Agent Core 提供 CPython 3.13.15、`maa` 和 NumPy。OpenCV 由 NDK 为 arm64-v8a 构建，提供 Agent 使用的 `cv2`。 [MaaFwApp 资源接入](https://github.com/Aliothmoon/MaaFwApp/blob/1736e50deef562dc7bc0addf7c232a64897b55ac/INTEGRATION.md) · [MaaAgentCoreAndroid 运行时](https://github.com/Aliothmoon/MaaAgentCoreAndroid/releases/tag/3.13.15-maafw5.15.0)

Release 壳、Agent 和缓存壳重打包均使用 `arm64-v8a`。可运行 `python tools/verify_android_apk.py --exact-abis arm64-v8a <Release APK>` 校验。Agent 归档移除 CPython 测试扩展，并为内容相同的 OpenSSL、SQLite 动态库记录加载别名。首次解包时优先创建硬链接，文件系统不支持时复制。后续启动会先核对运行时指纹、UID、ABI 和本地文件，命中后直接复用。
