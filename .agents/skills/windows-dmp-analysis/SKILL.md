---
name: windows-dmp-analysis
description: 分析 E7M Windows 闪退产生的 .dmp 或 minidump，匹配 MFAAvalonia、MaaFramework、cpp-algo 和 go-service 的构建与符号，定位崩溃线程。Android 原生崩溃和普通任务失败走日志排查。
---

# E7M Windows 崩溃转储分析

## 确认输入

转储可能包含进程内存和个人信息。仅在本地独立临时目录处理，保留用户原件，不上传转储或提交到仓库。日志包先按 [日志排查](../e7m-issue-log-analysis/SKILL.md) 用 `log_peek.py` 定位，只提取指定的单个 DMP 到自定文件名，不展开整个包。按异常时间、进程名和 PID 区分同一次故障中的多个转储。

## 初查

在 PowerShell 中将 `$dump` 设为实际转储路径，`$work` 设为本次独立临时目录。先检查工具，缺少时可用已安装的 WinDbg。若没有解析工具，报告缺少的工具和能从日志核实的事实。

```powershell
Get-Command minidump-stackwalk, dump_syms -ErrorAction SilentlyContinue
minidump-stackwalk "$dump" | Select-Object -First 40
```

确认文件能解析。记录 CPU 架构、异常码、访问地址、崩溃线程、首个可信业务栈帧、模块名和相对偏移。扫描猜测的栈帧可信度低。工具输出过长时定向筛选目标模块或线程，单次最多 40 行。WinDbg 可用 `!analyze -v`、`.ecxr`、`kv` 和 `lmvm 模块名` 分别核对异常、上下文、调用链和模块信息。

## 找到同一构建

优先用转储模块信息、用户安装包及同时段日志。按对应提交查看 [Windows 打包流程](../../../.github/workflows/install.yml) 和 [构建脚本](../../../tools/setup/build_and_install.py)。当前工作流只能解释当前构建。核对进程实际加载路径，不用同名 DLL 替代。

| 进程或模块 | 取证方法 |
| --- | --- |
| `MFAAvalonia.exe` | 对照 `MaaXYZ/MFAAvalonia` 对应发布版本。若涉及 CLR 托管异常，使用匹配运行时的 WinDbg SOS 查看 `!pe`、`!clrstack`，原生栈可能只显示异常分发 |
| `MaaFramework.dll`、`MaaAgentServer.dll`、`MaaUtils.dll` | 核对 `MAAFW_VERSION`。Windows 包将依赖放入 `maafw/`、`runtimes/win-x64/native/`，部分 DLL 还复制到 `agent/` |
| `agent/cpp-algo.exe` | 找同一 CI 运行或本机原构建的 PDB。工作流上传安装目录，先核实是否包含符号，不假定存在独立 PDB 包 |
| `agent/go-service.exe` | 优先查 `debug/go-service.stderr.log` 的 panic 和 goroutine。用相同构建的 EXE 配合 `go tool addr2line`，输入链接地址，即运行时 PC 减实际加载基址再加 PE 首选基址。不要直接输入模块偏移或套用 PDB 流程 |

需要外部符号时，仅从对应项目的发布资产或获授权的构建产物取得。下例限已核实的 Windows x64 MaaFramework 版本，`$tag` 包含前缀 `v`。先确认文件名，下载后仅取相关 PDB。缺符号时保留模块和偏移，不用相近版本或重新构建的 PDB 强制匹配。

```powershell
gh release view "$tag" --repo MaaXYZ/MaaFramework --json assets --jq '.assets[].name'
gh release download "$tag" --repo MaaXYZ/MaaFramework --pattern "MAA-win-x86_64-$tag.zip" --dir "$work"
```

## 原生符号化

将 `$pdb` 指向目标原生 PDB。用 `dump_syms` 生成 Breakpad 符号，首行格式为 `MODULE os cpu debug_id debug_file`。核对转储中的调试文件名、GUID 和 Age 对应的标识。若当前输出未展示标识，用调试器核实，不能仅凭版本号确认。以下示例用 PowerShell 7.4 或更高版本保留原生命令的输出字节。

```powershell
$sym = Join-Path $work 'module.sym'
dump_syms "$pdb" > $sym
if ($LASTEXITCODE -ne 0) { throw 'dump_syms failed' }
Get-Content -LiteralPath $sym -TotalCount 1
```

确认匹配后按 `symbols/<debug_file>/<debug_id>/<文件基名>.sym` 存放。例如 `symbols/MaaFramework.pdb/<debug_id>/MaaFramework.sym`。多模块分别处理，再执行以下命令。

```powershell
minidump-stackwalk "$dump" "$work/symbols" | Select-Object -First 40
```

## 判读与交付

对比符号化前后的崩溃线程，沿调用链定位到同一提交的源码，关联异常前最后一次任务、控制器或 Agent 事件。系统异常分发帧和最后一条日志都不能单独证明责任模块。缺异常上下文、内存页或符号时注明推断上限。

按日志排查的四段格式回报，附进程、异常码、关键栈帧、版本、符号匹配状态和下一步。分开写已验证与推测。只清理本次生成的临时副本和符号，保留用户材料。
