# 工具与调试

## 开发工具

MaaFramework 提供了丰富的[开发工具](https://github.com/MaaXYZ/MaaFramework/tree/main?tab=readme-ov-file#%E5%BC%80%E5%8F%91%E5%B7%A5%E5%85%B7)，调试时工作目录设为**项目根目录**。

| 工具 | 简介 |
| -------------------------------------------------------------------------- | ----------------------------------------------------------- |
| [MaaDebugger](https://github.com/MaaXYZ/MaaDebugger) | 独立调试工具 |
| [Maa Pipeline Support](https://github.com/neko-para/maa-support-extension) | VSCode 插件，提供调试、截图、获取 ROI、取色等功能 |
| [MFAToolsPlus](https://github.com/SweetSmellFox/MFAToolsPlus) | 跨平台开发工具箱，提供便捷的数据获取和模拟测试方法 |
| [MaaPipelineEditor](https://mpe.codax.site/docs) | 可视化阅读与构建 Pipeline，功能完备，提供渐进式本地功能扩展 |
| [MaaLogAnalyzer](https://github.com/MaaXYZ/MaaLogAnalyzer) | 可视化分析基于 MaaFramework 开发应用的日志 |
| [MAA-pipeline-generate](https://github.com/Joe-Bao/MAA-pipeline-generate) | 批量生成仅有细微差异的 Pipeline 模板 |
| [Auto-green-background](https://github.com/Joe-Bao/Auto-green-background) | 自动绿幕工具 |

## E7M 构建入口

- Windows 的 [Build](../../../.vscode/tasks.json) 运行 `python -m tools.setup.build_and_install --ci --cpp-algo`，复制资源并构建双 Agent。MFAAvalonia 和对应版本的 MaaFramework SDK 装配见 [Windows 工作流](../../../.github/workflows/install.yml)。
- Android 使用 [MaaFwApp 配方](../../../Android/profile.yaml)，依赖和打包入口见 [Android 构建环境](android-build-env.md)。
