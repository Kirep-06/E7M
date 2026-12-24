# RecoGrid / GridTracker 架构指南

两个静态库均未直接注册为 Custom。

## 模块边界

| 模块 | 负责 | 不负责 |
| --- | --- | --- |
| `RecoGrid` | 按输入布局换算格子矩形、判断占用、生成对齐图块 | 格位定位、历史帧、滚动顺序、业务品质、点击 |
| `GridTracker` | 相邻帧对齐、全局行列、去重、顺序和结束确认 | 图像分割、模板加载、Pipeline 路由 |

源码旁还有更精确的模块文档：

- [RecoGrid README](../../../../agent/cpp-algo/source/RecoGrid/README.md)
- [GridTracker README](../../../../agent/cpp-algo/source/GridTracker/README.md)

## RecoGrid：只识别一帧

公共入口：

```cpp
recogrid::GridFrame RecognizeGrid(
    const cv::Mat& image,
    const recogrid::GridRecognitionOptions& options,
    const recogrid::GridLayout& detected);
```

识别过程：

1. 调用方在归一化截图中定位卡片，提供 `GridLayout` 的 ROI 图像、行列和格子矩形。
2. RecoGrid 将输入格子矩形换算回原截图坐标。
3. 按亮度判断格子占用。
4. 生成包含格间距的彩色图块，交给 GridTracker 对齐。

### 主要输入

| 字段 | 含义 |
| --- | --- |
| `region_.normalized_size_` | 坐标基准，本项目使用 `1280x720` |
| `region_.roi_` | 网格区域 |
| `GridLayout` | ROI 图像、相对 ROI 的行列和格子矩形 |
| 占用亮度参数 | 判断格子是否有内容 |

### 主要输出

`GridFrame` 包含行列数、诊断信息、对齐图块和 `GridCell` 列表。每个 `GridCell` 包含局部行列、当前帧 index、屏幕矩形以及 `occupied`。

RecoGrid 不加载物品分类模板，也不保存 session。空图或无效网格几何返回空 `GridFrame`，调用方负责失败和恢复决策。

## GridTracker：跨帧顺序与结束

公共入口：

```cpp
gridtracker::Result observe(
    const recogrid::GridFrame& frame,
    const gridtracker::Options& options);
```

一个滚动任务持有一个 `GridTracker`。新任务开始时调用 `reset()`。

### 状态

| 状态 | 含义 |
| --- | --- |
| `Initial` | 已验证顶端，建立首屏坐标 |
| `Advanced` | 新增了可定位的格位 |
| `Stalled` | 与上一页对齐但没有新增格位 |
| `Complete` | 不同格位数等于库存数量 |
| `Rejected` | 起点、网格或重叠关系未能验证 |

### 对齐与去重

列表只向下滚动，候选行偏移从 0 到上一页行数减 1，且不超过库存数量对应的最后一行。数量只允许一个行偏移时，一整行各列核心一致即可确认重叠。存在多个可能偏移时需要至少两行和唯一的图案匹配，否则保留原进度。只有符合库存数量的连续占用位置才进入全局坐标表。

### 完成条件

起点已确认，各页之间有连续重叠，每个库存格位都有识别结果。业务动作是否完成须由调用方另行确认。

## 排查入口

| 现象 | 先查哪一层 |
| --- | --- |
| 行列数或格子矩形错误 | 调用方的 ROI、首格、格距与轮廓定位 |
| 累计错行、重复、提前结束 | GridTracker 的 offset、support、match ratio 和状态 |
