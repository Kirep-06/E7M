# Android 客户端

在 Windows PowerShell 中从仓库根目录运行以下命令。先按[构建环境准备](../docs/zh_cn/developers/android-build-env.md)安装工具并设置环境变量。Windows 和 Linux CI 共用 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp/tree/ef25bedca10785e446d8c2d891390f23d6019df6) 子模块、[打包配方](profile.yaml)和两份 Agent 源码。

## 首次构建

先初始化子模块，再对干净的宿主应用一次 [E7M 适配](../tools/prepare_android_host.py)。宿主保留点击器、竖屏助手、横屏虚拟屏、更新来源和 V2 数据目录。Debug 包名追加 `.debug`，可与正式版并存。两个应用的桌面名称都是 E7M。

```powershell
git submodule update --init --recursive
uv run tools/build_android_agents.py --check-env
$tag = (Get-Content -Raw -Encoding UTF8 assets/interface.json | ConvertFrom-Json).version
$version = $tag.Substring(1)
$code = uv run tools/prepare_android_host.py Android/MaaFwApp $tag
if ($LASTEXITCODE) { throw "宿主适配失败，请检查子模块版本和本地修改" }
```

如需运行宿主单元测试，在上面的 `prepare_android_host.py` 命令末尾追加 `--with-tests`，让测试使用 E7M 的包名、资源目录、分辨率和更新来源。构建 APK 无需此参数。

在同一终端生成 `Android/MaaFwApp/local.properties`。已有文件时手动更新下面的字段，保留自己的其他设置。Windows 路径使用正斜杠。

```powershell
@"
sdk.dir=$($env:ANDROID_HOME.Replace('\','/'))
pi.profile=../profile.yaml
build.versionName=$version
build.versionCode=$code
build.ndkVersion=28.2.13676358
build.debugAbi=arm64-v8a
build.releaseAbi=arm64-v8a
"@ | Set-Content -Encoding ascii -NoClobber Android/MaaFwApp/local.properties
```

编译 Agent，部署相同版本的 MaaFramework，然后生成完整 APK。每条命令成功后再执行下一条。第一次构建需要联网下载依赖。

```powershell
uv run tools/build_android_agents.py --version $version
uv run Android/MaaFwApp/scripts/setup_maa_framework.py --abi arm64-v8a --tag v6.1.0-rc.1
.\Android\MaaFwApp\gradlew.bat -p Android/MaaFwApp :app:assembleDebug
```

使用 `--with-tests` 准备后，在仓库根目录执行 `.\Android\MaaFwApp\gradlew.bat -p Android/MaaFwApp :app:testDebugUnitTest`。

适配后 Git 会报告 `Android/MaaFwApp` 有本地修改。不要向子模块提交这些改动，也不要在同一份源码上重复应用补丁。宿主或适配脚本更新时，先核对并保留自己的修改，再从干净检出重新准备。版本变化时按新版本更新 `build.versionName` 和 `build.versionCode`，版本规则见[发版流程](../docs/zh_cn/developers/release-process.md)。

## 真机调试

打开 USB 调试并在手机上授权。多台设备同时在线时，先从 `adb devices -l` 找到目标序列号，再设置 `ANDROID_SERIAL`，避免安装到其他设备。

```powershell
adb devices -l
$env:ANDROID_SERIAL = "<真机序列号>"
.\Android\MaaFwApp\gradlew.bat -p Android/MaaFwApp :app:installDebug
adb shell am start -W -n com.aliothmoon.maafw.e7m.debug/com.aliothmoon.maafw.MainActivity
```

确认安装输出只列出目标设备，启动后检查首页能加载 E7M 任务。Android Studio 可打开 `Android/MaaFwApp` 并附加到 `com.aliothmoon.maafw.e7m.debug`。遇到签名冲突先核对包名和调试密钥，保留正式应用及其数据。

- 只改任务、模板或宿主界面，重新执行 `:app:installDebug`。Gradle 的 `preBuild` 会重新打包 PI。同版本覆盖安装时，宿主还会按 `pi.zip` 的 CRC 判断是否需要重新解包。
- 改 Go 或 C++ 后，先重新运行 `uv run tools/build_android_agents.py`，再执行 `:app:installDebug`。需要指定 Go 版本标识时传入 `--version`。
- 更新框架时，Agent 脚本的 `--maafw-version` 和宿主脚本的 `--tag` 必须使用同一个带 `v` 的版本。

## 构建与验包

| 产物 | 路径 |
| --- | --- |
| 两个 Agent | `Android/agent-dist/<abi>/jniLibs/lib{cpp-algo,go-service}.so` |
| 框架库 | `Android/MaaFwApp/app/src/main/jniLibs/<abi>/` |
| 调试 APK | `Android/MaaFwApp/app/build/outputs/apk/debug/app-debug.apk` |
| 未签名 Release | `Android/MaaFwApp/app/build/outputs/apk/release/app-release-unsigned.apk` |

宿主通过 `syncAgentJniLibs` 读取 Agent，框架库由 `setup_maa_framework.py` 部署。构建产物和 `local.properties` 都留在本机。未配置签名时可在 Windows 验证 Release 的资源、运行配置、原生库及对齐。

```powershell
.\Android\MaaFwApp\gradlew.bat -p Android/MaaFwApp :app:assembleRelease
$apk = "Android/MaaFwApp/app/build/outputs/apk/release/app-release-unsigned.apk"
$env:BUILD_NDK_VERSION = "28.2.13676358"
& "$env:ANDROID_HOME\build-tools\36.0.0\zipalign.exe" -c -P 16 4 $apk
uv run --no-project --with pyyaml python tools/verify_android_release.py $apk . Android/MaaFwApp
```

通用包需要两套 Agent 和框架。将对应的 `build.debugAbi` 或 `build.releaseAbi` 设为 `arm64-v8a,x86_64`，运行以下命令后重新出包。验包加 `--abis arm64-v8a,x86_64`。只构建 x86_64 时，两条命令和对应的 ABI 配置都只指定 `x86_64`。

```powershell
uv run tools/build_android_agents.py --abi arm64-v8a --abi x86_64
uv run Android/MaaFwApp/scripts/setup_maa_framework.py --abi all --tag v6.1.0-rc.1
```

如果 `:app:verifyAgentRuntimes` 报缺少可执行文件，检查 `Android/agent-dist` 下每个架构的 `jniLibs`。宿主会检查所有匹配的架构目录，即使当前只打 arm64 包，留下半套 x86_64 库也会失败。补编缺失的 Agent，或将未完成的架构目录移出 `agent-dist` 后再构建。

## Linux CI

[Android 工作流](../.github/workflows/android.yml)沿用 [MaaEnd bd22e81](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/.github/workflows/android.yml) 的构建矩阵。先按 ABI 并行编译 Agent，再由宿主按包型取回对应的库。E7M 固定使用与 Windows 一致的 MaaFramework 版本，应用版本取自 `assets/interface.json`。

| 入口 | 构建结果 |
| --- | --- |
| 匹配路径的推送、PR 或手动选择 `debug` | arm64-v8a Debug |
| 手动选择 `release` | arm64-v8a、x86_64 和通用未签名 Release，另存通用包 R8 映射 |
| [发版工作流](../.github/workflows/release.yml) 调用 | 构建上述 Release 并归档适配后的宿主源码。仅 arm64-v8a 进入现有签名、证书校验和发布流程 |

手动构建只上传 Actions 产物。当前默认分支 `master` 没有此工作流，不能依赖 Actions 页面提供手动入口。正式包沿用 `com.aliothmoon.maafw.e7m`，签名与升级约束见[发版流程](../docs/zh_cn/developers/release-process.md)。
