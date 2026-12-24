# C++ Agent

[main.cpp](source/main.cpp) 使用宿主工作目录、用户数据路径和最后一个参数中的连接标识。初始化日志、崩溃处理、父进程监视和系统监控，随后启动、等待、关闭 MaaAgentServer。无参数或路径、日志初始化失败会提前返回。原注册位置在监控启动和读取标识之间。上游注册的识别和动作均带游戏业务或为示例，首期注册数为零。

[Common](source/Common) 保留路径、JSONC、日志通知、macOS 主循环及进程工具。[utils.h](source/utils.h) 提供缓冲区管理与图像转换。通知按 `PI_CLIENT_LANGUAGE` 读 `locales/cpp-algo`，当前无业务词条和调用，缺词退回键名。Windows 查找 `maafw`，Android 需与 APK 内 MaaUtils、MaaAgentServer、OpenCV 及 C++ 运行库一致。

- [RecoGrid](source/RecoGrid/README.md) 的 `RecognizeGrid` 接收图像、选项和调用方提供的网格几何，产生占用信息和色块。无效几何返回空帧。上游 `EssenceGridScan/InventoryLayout.cpp:109` 调用。
- [GridTracker](source/GridTracker/README.md) 的 `observe` 接收连续帧及计数条件，只处理向下滚动。拒绝帧时保留上次确认位置。上游 `EssenceGridScan/EssenceGridScan.cpp` 的 `state.tracker_.observe` 调用，跨会话需 `reset`。

二者均为静态库，无独立 Custom 注册。构建依赖见[工具与调试](../../docs/zh_cn/developers/tools-and-debug.md)。
