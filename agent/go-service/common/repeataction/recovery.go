package repeataction

import (
	"slices"
	"strings"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

const networkDeadlineKey = "network_deadline_ms"

// 父任务的剩余时间必须约束子回调内部的补点。
func networkInput(deadline time.Time) map[string]any {
	return map[string]any{"next": []string{}, "attach": map[string]any{networkDeadlineKey: deadline.UnixMilli()}}
}

// 首帧已看见网络遮挡，直接进入公共等待列表，避免瞬时菱形消失后又等它出现。
func waitNetwork(ctx *maa.Context, task *maa.Tasker, action string, targets []string, deadline time.Time) observation {
	const (
		retry       = "__ScenePrivateRetry"
		login       = "__ScenePrivateLoginNetworkForeground"
		disconnect  = "InNetworkDisconnected"
		closeDialog = "__ScenePrivateDisconnectClose"
	)
	entry := "SceneWaitNetworkExit"
	if strings.HasPrefix(action, "__Arena") || strings.HasPrefix(action, "__ScenePrivateArena") {
		entry = "SceneArenaWaitNetworkExit"
	}
	start := map[string]any{"recognition": "DirectHit"}
	override := map[string]any{entry: start, retry: networkInput(deadline)}
	// 只读检查原导航能接手的前景，保持登录、断线关闭及骑士团阻断由外层处理。
	var foreground []maa.NextItem
	switch action {
	case "OpenGameWaitRound", "OpenGamePatchRound", "OpenGamePatchDownload":
		start["next"] = []string{"SceneLoginRequired", retry, closeDialog, "__ScenePrivateNetworkClearReached"}
		// 识别可能跨过截止时刻，须在实际发出输入前再核同一截止。
		override[closeDialog] = networkInput(deadline)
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
		remaining := time.Until(deadline).Milliseconds()
		if remaining <= 0 || task.Stopping() {
			return ""
		}
		params["timeout"] = remaining
		result, err := ctx.RunTask(name, pipeline)
		if err != nil || result == nil || !result.Status.Success() || len(result.Nodes) == 0 || !time.Now().Before(deadline) || task.Stopping() {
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
	case retry, closeDialog:
		// 框架按每段 next 单独计时，重试后仅用同一预算的余量等按钮消失。
		gone := "__ScenePrivateRetryGone"
		if hit == closeDialog {
			gone = "__ScenePrivateDisconnectGone"
		}
		wait := map[string]any{"next": []string{gone}, "rate_limit": 1000}
		if run("EmptyNode", wait, map[string]any{"EmptyNode": wait}) != gone {
			return aborted
		}
	case "__ScenePrivateNetworkClearReached":
	default:
		return aborted
	}
	return interrupted
}
