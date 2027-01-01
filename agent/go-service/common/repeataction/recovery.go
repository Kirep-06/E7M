package repeataction

import (
	"slices"
	"strings"
	"time"

	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

const (
	networkDeadlineKey = "network_deadline_ms"
	networkRetry       = "__ScenePrivateRetry"
	networkClose       = "__ScenePrivateDisconnectClose"
	networkClear       = "__ScenePrivateNetworkClearReached"
	networkVisible     = "__ScenePrivateNetworkVisible"
	networkReset       = "NetworkRecovered"
	blackScreen        = "SceneWaitBlackScreenLoadingExitSource"
)

type networkRecovered struct{}

var _ maa.CustomActionRunner = &networkRecovered{}

func (*networkRecovered) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil || arg.CurrentTaskName != networkClear {
		return false
	}
	task := ctx.GetTasker()
	return task != nil && !task.Stopping() && clearNetworkInputs(ctx)
}

// 用明确的恢复标记替换整笔网络记录。读失败依旧不能当作已经恢复。
func clearNetworkInputs(ctx inputContext) bool {
	for _, name := range []string{networkRetry, networkClose} {
		key := "__E7MInput_" + name
		if got, err := ctx.GetAnchor(key); err == nil && got == networkReset {
			continue
		}
		if err := ctx.SetAnchor(key, networkReset); err != nil {
			return false
		}
		if got, err := ctx.GetAnchor(key); err != nil || got != networkReset {
			return false
		}
	}
	return true
}

// 启动与补丁下载另有阶段截止，普通业务输入的截止不限制网络控件。
func networkInput(deadline time.Time) map[string]any {
	input := map[string]any{"next": []string{}}
	if !deadline.IsZero() {
		input["attach"] = map[string]any{networkDeadlineKey: deadline.UnixMilli()}
	}
	return input
}

// 首帧已看见网络遮挡，直接进入公共等待列表，避免瞬时菱形消失后又等它出现。
func waitNetwork(ctx *maa.Context, task *maa.Tasker, action string, targets []string, deadline time.Time) observation {
	const (
		login      = "__ScenePrivateLoginNetworkForeground"
		disconnect = "InNetworkDisconnected"
	)
	entry := "SceneWaitNetworkExit"
	if strings.HasPrefix(action, "__Arena") || strings.HasPrefix(action, "__ScenePrivateArena") || slices.Contains(targets, "InArenaDisconnected") {
		entry = "SceneArenaWaitNetworkExit"
	}
	start := map[string]any{"recognition": "DirectHit"}
	override := map[string]any{entry: start, networkRetry: networkInput(deadline), networkClose: networkInput(deadline)}
	// 只读检查原导航能接手的前景，保持登录、断线关闭及骑士团阻断由外层处理。
	var foreground []maa.NextItem
	switch action {
	case "OpenGameWaitRound", "OpenGamePatchRound", "OpenGamePatchDownload":
		// 按原阶段余量等待，不让 JumpBack 重置启动和下载的截止。
		start["next"] = []string{"SceneLoginRequired", networkRetry, networkClose, networkClear}
	case "__ScenePrivateOpenMailbox", "__ScenePrivateShopOpenMailbox", "__ScenePrivateOpenSecretShop", "__ScenePrivateOpenEpisode", "__ScenePrivateOpenSummon":
		foreground = []maa.NextItem{{Name: login}, {Name: disconnect}}
		override[login] = map[string]any{"next": []string{}}
	default:
		if slices.Contains(targets, "__ScenePrivateGuildBlockedSource") {
			foreground = []maa.NextItem{{Name: disconnect}}
		}
	}
	if len(foreground) > 0 {
		node, err := ctx.GetNode(entry)
		if err != nil || node == nil || len(node.Next) == 0 {
			return aborted
		}
		start["next"] = append(foreground, node.Next...)
	}
	run := func(name string, params, pipeline map[string]any) string {
		if task.Stopping() {
			return ""
		}
		if !deadline.IsZero() {
			remaining := time.Until(deadline).Milliseconds()
			if remaining <= 0 {
				return ""
			}
			params["timeout"] = remaining
		}
		result, err := ctx.RunTask(name, pipeline)
		if err != nil || result == nil || !result.Status.Success() || len(result.Nodes) == 0 || (!deadline.IsZero() && !time.Now().Before(deadline)) || task.Stopping() {
			return ""
		}
		last, err := result.Nodes[len(result.Nodes)-1].GetDetail()
		if err != nil || last == nil {
			return ""
		}
		return last.Name
	}
	hit := run(entry, start, override)
	switch hit {
	case login, disconnect, "InArenaDisconnected":
		return satisfied
	case networkRetry, networkClose:
		// 切换提示时交回上层重新识别，只有完整网络遮挡解除才清理次数。
		gone := "__ScenePrivateRetryGone"
		if hit == networkClose {
			gone = "__ScenePrivateDisconnectGone"
		}
		wait := map[string]any{"next": []string{gone, networkVisible}, "rate_limit": 1000}
		if !deadline.IsZero() {
			// 启动和补丁不能由 Gone 的后继重新开启默认等待期限。
			wait["next"] = []string{networkClear, networkVisible}
		}
		if last := run("EmptyNode", wait, map[string]any{"EmptyNode": wait}); last != networkClear && last != networkVisible {
			return aborted
		}
	case networkClear:
	default:
		return aborted
	}
	return interrupted
}

type businessRelogin struct{}

var _ maa.CustomActionRunner = &businessRelogin{}

func (*businessRelogin) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil || (arg.CurrentTaskName != "__ScenePrivateLoginContinue" && !strings.HasSuffix(arg.CurrentTaskName, "Relogin") && arg.CurrentTaskName != "__EpisodeTitle" && arg.CurrentTaskName != "__EpisodeDefeatTitle") {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() || !userlog.ReserveRelogin(arg.TaskID) {
		return false
	}
	if arg.CurrentTaskName == "__ScenePrivateLoginContinue" {
		d := arg.RecognitionDetail
		if d == nil || !d.Hit || d.Name != arg.CurrentTaskName || d.Box != arg.Box || task.Stopping() {
			return false
		}
		result, err := runInput(ctx, arg.Box, map[string]any{"type": "Click"})
		return err == nil && result != nil && result.Success
	}
	// Keep the original task's anchors and input history. Only the login loop is nested.
	result, err := ctx.RunTask("SceneWaitDateHome")
	return err == nil && result != nil && result.Status.Success() && !task.Stopping()
}
