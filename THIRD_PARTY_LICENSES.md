# 第三方开源组件与许可声明

## 1. 分发范围与源码获取

E7M 的专有条款只适用于权利人可独立授权的自有部分。历史版本依据各自发布时的授权处理。第三方组件保留原许可，用户仍可按相应条款修改、替换和再分发这些组件。

- 项目基于 [zNine0414/M7A](https://github.com/zNine0414/M7A/tree/3a0cca4e60037eac4b1ea5c90a2072c09c2ae41f) 开发，感谢 XeY 和原项目贡献者。沿用的代码及配置保留 [MIT 原文](./licenses/M7A-MIT.txt)，Copyright (c) 2024 MaaXYZ。
- OCR 资源来自 [MaaCommonAssets](https://github.com/MaaXYZ/MaaCommonAssets/tree/232724783340245a93e304c4209a4d0f34e78c2f)，保留 [MIT 原文](./licenses/MaaCommonAssets-MIT.txt)，Copyright (c) 2023 MAA。原始模型见 PaddleOCR 项目，游戏素材的权利归各自权利人。
- 从 [对应版本发行页](https://github.com/Kirep-06/E7M/releases) 下载 `E7M-Host-Source-版本号.tar.gz`，其中包含两个已应用补丁的宿主源码、构建材料与 `docs/host-build.md`。另见 [构建说明](https://github.com/Kirep-06/E7M/blob/master/docs/host-build.md)。旧版缺少材料时可通过 [Issues](https://github.com/Kirep-06/E7M/issues) 提供版本号和平台。
- 宿主通过子进程启动自有业务 Agent。MaaFramework 通过动态库使用，源码见 [Windows v5.16.1](https://github.com/MaaXYZ/MaaFramework/tree/v5.16.1) 与 [Android v5.15.0](https://github.com/MaaXYZ/MaaFramework/tree/v5.15.0)。

## 2. 第三方开源组件清单

| 组件名称 | 上游仓库 | 许可证 | 使用方式 | 本项目本地修改补丁 |
| --- | --- | --- | --- | --- |
| **MaaFramework** | [MaaXYZ/MaaFramework](https://github.com/MaaXYZ/MaaFramework) | **LGPL-3.0** | 核心自动化框架，通过动态库接口调用 | Android Python 绑定见第 5 节 |
| **MFAAvalonia** | [MaaXYZ/MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) | **GPL-3.0** | Windows 桌面端 GUI 宿主壳体 | [`tools/mfaavalonia-build.patch`](https://github.com/Kirep-06/E7M/blob/master/tools/mfaavalonia-build.patch) |
| **MaaFwApp** | [Aliothmoon/MaaFwApp](https://github.com/Aliothmoon/MaaFwApp) | **AGPL-3.0** | Android 端宿主壳体与后台虚拟屏运行时 | [`android/maafwapp-*.patch`](https://github.com/Kirep-06/E7M/tree/master/android)（见下表） |
| **OpenCV** | [opencv/opencv](https://github.com/opencv/opencv) | **Apache-2.0** | 图像处理与视觉识别依赖库（Windows / Android `arm64-v8a`） | 模块选择与打包调整见第 5 节 |

---

## 3. 本地补丁明细

### 3.1 MFAAvalonia（GPL-3.0）

- `tools/mfaavalonia-build.patch`：基于 [v2.16.6](https://github.com/MaaXYZ/MFAAvalonia/tree/8646e0c34fa1fc52cd32505bc2020bae7da9d76a)，修改更新入口、队列与任务状态处理。

### 3.2 MaaFwApp（AGPL-3.0）

基于上游提交 `1736e50deef562dc7bc0addf7c232a64897b55ac`，按顺序应用以下补丁：

- `android/maafwapp-build.patch`：定制应用标识、构建变体及签名配置。
- `android/maafwapp-agent.patch`：适配 Python Agent 运行时解包、复用与任务队列。
- `android/maafwapp-resolution.patch`：默认 1920×1080 后台虚拟屏分辨率预设。
- `android/maafwapp-hide-accessibility.patch`：隐藏无障碍提权入口，聚焦 Shizuku 后台虚拟屏方案。
- `android/maafwapp-shizuku-readiness.patch`：改进 Shizuku 授权与服务就绪状态检测。
- `android/maafwapp-update-config.patch`：将应用内更新标识与 Mirror酱 跳转链接配置为 `E7M`。

---

## 4. 随包许可全文

- [自有部分许可](./LICENSE)
- [GNU GPL-3.0](./licenses/GPL-3.0.txt)
- [GNU AGPL-3.0](./licenses/AGPL-3.0.txt)
- [GNU LGPL-3.0](./licenses/LGPL-3.0.txt)，与上述 GPL-3.0 配套阅读
- [Apache-2.0](./licenses/Apache-2.0.txt)

## 5. 按发行物查阅

以下版本对应 Windows x64 和 Android arm64-v8a 的组件基线。更新包只交付资源、已编译 Agent、`MFAAvalonia.dll`、`MFAAvalonia.Core.dll` 及相关声明，继续使用便携包的运行时。各包共用本索引，某份通知一并提供不代表其中的全部可选模块均已安装。

### Windows 便携包

- [.NET Runtime](https://github.com/dotnet/runtime/tree/v10.0.15) 10.0.15 的许可及第三方声明见 `runtime/dotnet/LICENSE.txt`、`ThirdPartyNotices.txt`。[CPython](https://github.com/python/cpython/tree/v3.13.17) 3.13.17 的 PSF 及相关条款见 `python/LICENSE.txt`。Microsoft Visual C++ 运行库（含 vcruntime140 14.52.37029.0）按 [Microsoft 分发条款](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files) 处理。
- [Windows 组件、版权和许可](./licenses/Windows-NuGet.txt) 按 `MFAAvalonia.deps.json` 的包名和版本索引。包括 Avalonia 11.3.12、FluentIcons 2.0.318、SkiaSharp 3.119.1、HarfBuzzSharp 8.3.1.1 及其原生通知，以及宿主内置的 Markdown.Avalonia、SukiUI。字体 Inter 3.019 适用 SIL OFL 1.1，Roboto 适用 Apache-2.0。阿里巴巴普惠体 3.0 的权利归其权利人，宿主许可不另行授予字体权利。
- [MaaFramework C# 绑定](https://github.com/MaaXYZ/MaaFramework.Binding.CSharp/tree/27c69a5b8ff41b6002ead71f403a16f442a7168e) 5.10.0 和 [maafw](https://pypi.org/project/maafw/5.16.1/) 5.16.1 适用 LGPL-3.0。可为修改、替换相关库及调试修改而进行相应的逆向工程。
- [MaaAgentBinary](https://pypi.org/project/MaaAgentBinary/1.0.1/) 1.0.1 随附 AGPL-3.0。其设备工具来源见 `libs/MaaAgentBinary/README.md`、[minicap 与 minitouch 预编译包](https://github.com/openatx/stf-binaries) 和 [MaaTouch](https://github.com/MaaAssistantArknights/MaaTouch)。组件各自保留原许可。
- [NumPy](https://pypi.org/project/numpy/2.5.5/) 2.5.5（BSD-3-Clause，另含 OpenBLAS、LAPACK 和 GCC 运行库通知）、[StrEnum](https://pypi.org/project/StrEnum/0.5.0/) 0.5.0 和 [json-with-comments](https://pypi.org/project/json-with-comments/1.3.0/) 1.3.0（后两项 MIT）的原文见 `python/Lib/site-packages` 各自的 `.dist-info` 目录。

### Android APK

- 用 ZIP 阅读器打开 APK，进入 `assets/pi.zip` 可离线阅读本文件和 `licenses/`。宿主的 AndroidX 版本标记、JNA 5.18.1（采用 Apache-2.0 选项）、libffi、Shizuku API 13.1.5、Sentry 8.58.0、FloatingX 2.3.7、SemVer 3.1.0、Semi Design 图标、CommonMark 和 Activation 声明见 [Android 宿主通知](./licenses/Android-Host.txt)。Jakarta Mail 2.0.5 的许可和通知、Sentry 的第三方通知另见 APK 的 `META-INF/LICENSE.md`、`NOTICE.md`、`SENTRY_THIRD_PARTY_NOTICES.md`。
- 宿主依赖还包括 AndroidX Compose UI 1.11.2、Material3 1.4.0、DataStore 1.2.1、Navigation 2.9.8、Kotlin 协程 1.9.0、Koin 4.2.1、Timber 5.0.1、Markwon 4.6.2、OkHttp 5.1.0、libsu 6.0.0 等，参见 [版本目录](https://github.com/Aliothmoon/MaaFwApp/blob/1736e50deef562dc7bc0addf7c232a64897b55ac/gradle/libs.versions.toml) 与 Apache-2.0 正文。
- APK 的 `assets/shizuku.apk` 来自 [thedjchi 13.6.0.r1318](https://github.com/thedjchi/Shizuku/releases/tag/v13.6.0.r1318-thedjchi)。宿主源码归档另含 MFAAvalonia.Android 的 [Rikka Shizuku 13.6.0.r1086](https://github.com/RikkaApps/Shizuku/tree/2650830c)。两份 APK 项目许可均为 Apache-2.0，与 MIT 的 [Shizuku API](https://github.com/RikkaApps/Shizuku-API) 分开。Gradle Wrapper 随宿主构建材料提供。
- [MaaAgentCoreAndroid 3.13.15-maafw5.15.0](https://github.com/Aliothmoon/MaaAgentCoreAndroid/tree/3.13.15-maafw5.15.0) 包含上游为 Android 平台名调整的 MaaFramework Python 绑定。E7M 添加 cv2、裁减测试文件并对相同运行库建立别名。打开 `assets/agent/bundle.zip` 内的 `arm64-v8a/`，CPython 3.13.15 许可见 `prefix/lib/python3.13/LICENSE.txt`。在 `site-packages/pure.zip` 中可查 [NumPy 2.3.2](https://github.com/numpy/numpy/tree/v2.3.2) 和 StrEnum 0.4.15 的 `.dist-info` 许可。
- [Android 原生库补充通知](./licenses/Android-Native.txt) 收录 NumPy 的 LAPACK Lite、Dragon4、libdivide、pocketfft 及 `numpy.libs` 下 OpenBLAS、libgfortran 和 libc++ 的相关文本。GCC 运行库例外与 GPL-3.0 配套阅读。APK 的 `lib/arm64-v8a` 另含宿主使用的 libc++。参考文本中的版本不指定这些库的确切构建修订。

### 双端视觉与原生依赖

- 框架使用 [OpenCV 4.12.0](https://github.com/opencv/opencv/tree/4.12.0) 的 `opencv_world4_maa.dll` 或 `libopencv_world4.so`。Python 使用 [OpenCV 4.14.0](https://github.com/opencv/opencv/tree/4.14.0)，两版本均适用 Apache-2.0。Windows [opencv-python-headless 4.14.0.94](https://pypi.org/project/opencv-python-headless/4.14.0.94/) 的 MIT 包装层及第三方声明见 `cv2/LICENSE.txt` 和 `cv2/LICENSE-3RD-PARTY.txt`。便携包裁去单独的 FFmpeg 视频插件。静态集成的 Intel IPP ICV 2026.0.0 适用 Intel Simplified Software License（2022 年 10 月版）。Android 的 `cv2.so` 按 core、imgproc、python3 模块编译，保留 `site-packages/opencv-LICENSE.txt`。另见 [OpenCV 编译依赖通知](./licenses/OpenCV-Notices.txt)。
- [ONNX Runtime 1.29.0](https://github.com/microsoft/onnxruntime/tree/v1.29.0) 用于模型推理，见 [MIT 及上游第三方通知](./licenses/ONNXRuntime.txt)。[原生组件通知](./licenses/Native-Notices.txt) 包括 Windows OpenSSL 3.5.9、Android OpenSSL 3.0.21（均适用 Apache-2.0），以及 Dawn、ncnn 和设备工具的项目声明。框架另带 FastDeploy OCR 库。
- OCR 检测与识别权重分别为 [PaddleOCR PP-OCRv6](https://www.paddleocr.ai/main/version3.x/algorithm/PP-OCRv6/PP-OCRv6.html) [small_det](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det)、[small_rec](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_rec) 的 ONNX 文件，字典来自识别模型的 `inference.yml`，参见 `resource/model/ocr/README.md`。[PaddleOCR 项目许可](https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE) 和上述两个模型卡标示 Apache-2.0。模型、字典、游戏截图、识别模板、图标与商标各自保留原有权利。
