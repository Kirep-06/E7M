# E7M 双端宿主独立构建

在[发行页](https://github.com/Kirep-06/E7M/releases)按版本取 `E7M-Host-Source-版本号.tar.gz`、下述框架附件及对应 SHA-256 清单。历史补发看补充清单。对照文件名用 `Get-FileHash` 或 `sha256sum` 核对，从空目录解包。GitHub 自动快照仅含公开仓内容。若缺件可在 [Issues](https://github.com/Kirep-06/E7M/issues) 报告版本与平台，无需账号、密钥或游戏日志。

宿主包根目录的 SOURCE-MANIFEST.json 列文件摘要、模式、上游提交、补丁顺序和补充材料。两个目录**已经应用补丁**。2026-12-14 的定制包括更新入口、队列处理和 Android 运行时适配。2026-12-15 补充说明、装配工具与回调示例。各宿主沿用目录内 LICENSE。原版 profile 决定其收录范围，v1.3.2、v1.3.3 未列后来的 THIRD_PARTY_LICENSES.md 和 licenses 目录。本包可构建宿主，未提供 E7M 业务工程、账号或正式签名。仅在独立副本上修改，备份个人数据并暂停自动更新。

构建前在无个人或私有仓库标识的临时目录解包。Windows 发布时映射编译路径，部分组件仍会记录实际目录。Android 的临时目录、NDK 与 Python 路径也应避免包含私人信息。

## Windows x64

[MFAAvalonia v2.16.6](https://github.com/MaaXYZ/MFAAvalonia/tree/8646e0c34fa1fc52cd32505bc2020bae7da9d76a)，GPL-3.0。从全新上游重做时运行 `git -C MFAAvalonia apply --ignore-whitespace ../tools/mfaavalonia-build.patch`。准备 .NET SDK 10.0.404、VC++ x64 运行库、Python 3.12+。从 [v5.16.1](https://github.com/MaaXYZ/MaaFramework/releases/tag/v5.16.1) 取 MAA-win-x86_64-v5.16.1.zip（SHA-256 为 19588e6fda8d977496eb143cce157ce0c21890bee62aef8fdf1696930fe1286e）。在宿主包根目录执行。

```powershell
Expand-Archive MAA-win-x86_64-v5.16.1.zip sdk
Push-Location MFAAvalonia
dotnet restore MFAAvalonia.Desktop/MFAAvalonia.Desktop.csproj
dotnet publish MFAAvalonia.Desktop/MFAAvalonia.Desktop.csproj -c Release -r win-x64 -p:Deterministic=true "-p:PathMap=$PWD=/_/host"
Pop-Location
python tools/host_source/windows.py MFAAvalonia/bin/AnyCPU/Release/win-x64/publish sdk HostCheck
```

直接 publish 使用 NuGet 的 Maa.Framework 5.10.0 和 Runtimes 5.14.3。最后一步从可信发布目录组装到新目录，用 SDK 的 bin（过滤调试、RPC 等组件）、share/MaaAgentBinary 和 bin/plugins 分别装入 runtimes/win-x64/native、libs/MaaAgentBinary、plugins/win-x64。自编兼容 SDK 指向其 install 目录。关闭程序后整组换库，保留已有 PI、配置和用户数据。宿主升级还需同步 EXE、根 DLL、libs 中的 Core 及配套依赖，检查更新器有无覆盖。

可选回调测试可复制 docs/host-source/pi 下内容到独立 HostCheck 根目录。用 CPython 3.13 x64 虚拟环境执行 `python -m pip install -r tools/requirements-portable-win-x64.txt`，把 PI 的 child_exec 指向该解释器绝对路径，工作目录设为 PI 根。启动前把 MAAFW_BINARY_PATH 指向上述 native 绝对路径，避免加载 wheel 内另一份库。便携布局使用 .NET 10.0.15 和 CPython 3.13.17 embed amd64，python/python313._pth 逐行写 python313.zip、.、Lib\site-packages、..\agent。用外部 pip 加 `--target HostCheck/python/Lib/site-packages` 安装上述锁定依赖。原版先逐个核对 maa/bin 下 DLL 与 native 同名文件摘要才去重，改库时核查两进程实际加载路径。

## Android

[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp/tree/1736e50deef562dc7bc0addf7c232a64897b55ac)，AGPL-3.0。仅从全新上游重做时在 MaaFwApp 内依次用 git apply 应用 ../android/maafwapp-名称.patch，顺序为 build、agent、resolution、hide-accessibility、shizuku-readiness、update-config、display-diag。

使用 Linux、JDK 17、Python 3.12、Android SDK android-37.0、Build Tools 36.0.0、NDK 28.2.13676358、CMake 3.22.1 和 Ninja。设置 ANDROID_HOME。用 Linux tar 解包保留执行位。在宿主包根目录执行。

```bash
export ROOT="$PWD"
cd MaaFwApp
export BUILD_VERSION_CODE=1 BUILD_VERSION_NAME=1.0.0
printf '%s\n' build.debugAbi=arm64-v8a build.releaseAbi=arm64-v8a >> local.properties
python3 scripts/setup_maa_framework.py --tag v5.15.0
unset PI_PROFILE
./gradlew --no-daemon :app:assembleDebug
```

build.releaseAbi 不控制 Debug，省略 build.debugAbi 默认还构建 x86_64。无 PI 只验壳编译，全新安装缺项目无法跑任务。脚本默认取 [v5.15.0](https://github.com/MaaXYZ/MaaFramework/releases/tag/v5.15.0) 两个 MAA-android-架构-v5.15.0.zip，aarch64、x86_64 的 SHA-256 分别为 2b880f372833cad314a54b1316252162c3f66c4f20a4fcab40eb04cdb6c7a31e、a87a4703698378b8aad25abc5e8b7df90e223a7ecc2992be667414281ab81ece。可先核验后放入 .maa-cache 加 --skip-download。自编库在 setup 后按相同 ABI 替换 app/src/main/jniLibs/arm64-v8a 下对应 .so，保持依赖匹配，避免再次运行 setup 覆盖。

### 无消费 PI 和自签

在同一终端继续。示例仅 DirectHit 调用 HostCheck，打印 HostCheck callback OK 后返回，不发设备输入。自备项目按 MaaFwApp/INTEGRATION.md 和 profile 提供 interface.json、resource、agent/main.py 和适用许可。只使用检查过的目录。示例复用原图标，自有发行请换为已授权图标和独立标识。

```bash
sed -e 's/id: e7m/id: hostcheck/' -e 's/label: E7M/label: HostCheck/' \
    -e 's/mirrorchyanRid: E7M/mirrorchyanRid: HostCheck/' ../android/pi-profile.yaml > ../android/check.yaml
export PI_PROFILE="$ROOT/android/check.yaml"
export E7M_ANDROID_ASSETS="$ROOT/docs/host-source/pi"
export E7M_ANDROID_AGENT_DIST="$ROOT/android-agent-dist"
python3 scripts/build_agent_bundle.py --out "$E7M_ANDROID_AGENT_DIST" --core-tag 3.13.15-maafw5.15.0 --abi arm64-v8a
python3 ../android/build_opencv.py --agent-dist "$E7M_ANDROID_AGENT_DIST" \
  --ndk "$ANDROID_HOME/ndk/28.2.13676358" --cmake "$ANDROID_HOME/cmake/3.22.1/bin/cmake" \
  --download-dir "$ROOT/android-downloads"
python3 ../android/slim_agent.py "$E7M_ANDROID_AGENT_DIST/arm64-v8a/bundle"
./gradlew --no-daemon :app:assembleDebug :app:assembleRelease
BT="$ANDROID_HOME/build-tools/36.0.0"
"$BT/zipalign" -P 16 -f 4 app/build/outputs/apk/release/app-release-unsigned.apk aligned.apk
keytool -genkeypair -keystore "$HOME/hostcheck.jks" -alias hostcheck -keyalg RSA -validity 3650
"$BT/apksigner" sign --ks "$HOME/hostcheck.jks" --out check.apk aligned.apk
"$BT/apksigner" verify --verbose check.apk
"$BT/zipalign" -c -P 16 4 check.apk
```

运行时来自 [MaaAgentCoreAndroid](https://github.com/Aliothmoon/MaaAgentCoreAndroid/releases/tag/3.13.15-maafw5.15.0)，OpenCV 4.14.0 的 CMake 适配见 build_opencv.py。已有匹配 bundle 可跳过上述三条 Python 命令。仅换 PI 可用 `python3 ../tools/repack_android_apk.py --help`，该工具收录整个输入目录，不能为空壳添加运行时。每次改包后重新对齐和签名，密钥只生成一次。异签不能直接覆盖原安装，优先独立包名、独立数据和重新授权，卸载会丢数据。

## MaaFramework 对应源码

两端均使用 LGPL-3.0 的 MaaFramework。附件 MaaFramework-Source-v5.16.1.tar.gz（Windows，ea944bd7b75f649851dc4807295966b3676bc821）及 MaaFramework-Source-v5.15.0.tar.gz（Android，172ec7b97df3e5b10adf69e36df01f8dc495b6f6）分别解包。进入各自 MaaFramework 目录。均未对框架打本地补丁。SOURCE-MANIFEST.json 记录递归 gitlink 和省略的测试数据 test/TestingDataSet、3rdparty/quickjs/test262，默认关闭 BUILD_PIPELINE_TESTING。需要测试时按对应 .gitmodules 的 URL 检出清单中的提交。

参考包内上游 .github/workflows/build.yml 和 CMakePresets.json。以下需要联网或预备依赖，源码附件不含工具链、包管理器缓存、MaaDeps 预编译依赖及其全部第三方源码。用 [MaaDeps v3.0.2](https://github.com/MaaXYZ/MaaDeps/releases/tag/v3.0.2) 的 MaaDeps-目标.tar.xz，放在 source/MaaUtils/MaaDeps/tarball 供脚本核对复用，脚本仍需访问 Release API。也可校验后手工解至 source/MaaUtils/MaaDeps，跳过下载脚本。x64-windows、arm64-android、x64-android 的 SHA-256 依次为 31f43f9fb52d11ce421029444f7676dde583eba8a9c944cb08a0f0c9769473f0、3a586ef6983c6468cdc4233cd59a814c3b66c1e501aaa187315478e609183fba、9dd1183d27f698d42e4e94002e958ef7f18b460af3bc1d4869019453a230114d。

Windows 使用 VS 2022、SDK 10.0.26100.0、Node 24 和 pnpm。XDeviceBridge 还可能按其 CMake 配置取依赖。

```powershell
python tools/maadeps-download.py x64-windows
pnpm --dir source/binding/NodeJS install
cmake --preset "MSVC 2022" -DCMAKE_SYSTEM_VERSION=10.0.26100.0 -DMAADEPS_TRIPLET=maa-x64-windows -DMAA_HASH_VERSION=v5.16.1 -DWITH_NODEJS_BINDING=ON -DWITH_QUICKJS_BINDING=ON
cmake --build --preset "MSVC 2022 - RelWithDebInfo"
cmake --install build --prefix install --config RelWithDebInfo
```

Android 框架用 Linux、Ninja、ccache 和 **NDK r29**，设置 ANDROID_NDK_ROOT。x86_64 改用 x64-android、x64 预设和 build/android/x86_64。

```bash
python3 tools/maadeps-download.py arm64-android
cmake --preset "NinjaMulti Android arm64" -DMAA_HASH_VERSION=v5.15.0
cmake --build --preset "NinjaMulti Android arm64 - RelWithDebInfo"
cmake --install build/android/arm64-v8a --prefix install --config RelWithDebInfo
```

换库后请在隔离环境检查版本标记、实际加载路径、回调、停止和重进，再检查更新后是否保留。编译成功本身无法证明修改库在完整应用中运行正常。
