package repeataction

import (
	"slices"
	"time"

	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// 只覆盖声明了原目标、成功页面和可处理弹窗的普通导航。商品、刷新、
// 手势以及等待消失的动作保留各自的提交与回执语义。
func operationPopup(p repeatParams, waits []string, found bool) string {
	if !found || p.Action != "Click" || p.PositionRisk != "normal" || p.ActionParam != nil || p.Identity || p.After == nil || p.RetryNode == "" || p.RetryNode == "__SecretShopOpenRefresh" {
		return ""
	}
	for _, n := range waits {
		if n == "InCommonPopup" || n == "InForgeCommonPopup" {
			return n
		}
	}
	return ""
}

// 与外层 JumpBack 共用处理节点。只派发当前弹窗，返回后从新截图重新取证。
func handleOperationPopup(ctx *maa.Context, popup string) observation {
	override := map[string]any{}
	if popup == "InForgeCommonPopup" {
		override["SceneOperationPopup"] = map[string]any{"next": []string{"SceneLoginRequired", "SceneHandleCommonPopup", "ForgeCloseLevel", "EmptyNode"}}
	}
	result, err := ctx.RunTask("SceneOperationPopup", override)
	if err != nil || result == nil || !result.Status.Success() {
		return aborted
	}
	return networkResumed
}

// 原输入截止后只交回业务复核。已知原目标、合法后继及弹窗都不能被当成卡死画面。
func recoverOperation(ctx *maa.Context, name string, waits []string, retry string, window time.Duration) bool {
	if ctx.SetAnchor("SceneOperationWait", name) != nil {
		return false
	}
	known := append(slices.Clone(waits), retry)
	result, err := ctx.RunTask("SceneRecoverOperation", map[string]any{
		name:                  map[string]any{"timeout": window.Milliseconds()},
		"SceneOperationKnown": map[string]any{"any_of": known},
	})
	return err == nil && result != nil && result.Status.Success()
}

type operationWindow struct {
	waits    []string
	retry    string
	usage    *inputUsage
	limit    int
	deadline time.Time
	window   time.Duration
}

// 弹窗和网络中断重新观察，不延长整笔期限。耗尽后仍能接收迟到结果。
func runOperation(ctx *maa.Context, arg *maa.CustomActionArg, op operationWindow, stopping func() bool, act func() (*maa.ActionDetail, error), observe func() observation, samples *retrySamples) bool {
	name := arg.CurrentTaskName
	usage, limit, window, deadline := op.usage, op.limit, op.window, op.deadline
	next := time.Now().Add(window)
	// 回跳、回厅和重登都沿用实际发送后的窗口。到窗时再用当前帧确认目标。
	if usage.Pending != nil {
		next = time.Unix(0, usage.Pending.Until)
	}
	report := func(reason string) {
		log.Info().Str("operation", name).Int("sent", usage.Sent[""]).Str("result", reason).Msg("操作复核")
	}
	send := func() bool {
		if stopping() {
			return false
		}
		if !time.Now().Before(deadline) {
			return true
		}
		result, err := act()
		if err != nil || result == nil || !result.Success {
			report("输入未确认，复核实际画面")
		}
		next = time.Now().Add(window)
		return !stopping() && usage.rememberWindow(ctx, "", retryIdentity{}, next, time.Time{}, false)
	}
	// 普通导航首击使用入口刚识别的目标，补点仍由下方的最新观察决定。
	if usage.Sent[""] == 0 && !send() {
		return false
	}
	const poll = pollIntervalMs * time.Millisecond
	// 以采集开始计轮询间隔，识别耗时不重复叠加到下一次等待。
	pollAt := time.Now().Add(poll)
	if !next.After(time.Now()) {
		pollAt = time.Now()
	}
	for !stopping() && time.Now().Before(deadline) {
		time.Sleep(min(time.Until(pollAt), time.Until(deadline)))
		if stopping() {
			return false
		}
		pollAt = time.Now().Add(poll)
		switch observe() {
		case satisfied:
			return !stopping()
		case aborted:
			return false
		case networkResumed:
			report("中断已处理，重新识别")
			next = time.Now().Add(window)
		case unsatisfied:
			if time.Now().Before(next) || !samples.fresh(window) {
				continue
			}
			if usage.Sent[""] >= limit || !time.Now().Before(deadline) {
				break
			}
			// 用窗口到期后的第一张有效轮询帧。识别耗时跨窗时立即取新帧。
			if samples.started.Before(next) {
				pollAt = time.Now()
				continue
			}
			report("原目标仍可操作，按最新框补点")
			if !send() {
				return false
			}
			pollAt = time.Now().Add(poll)
		}
		if usage.Sent[""] >= limit && !time.Now().Before(next) {
			break
		}
	}
	report("操作额度耗尽，转业务复核")
	for !stopping() && !userlog.RecoveryExpired(arg.TaskID, time.Now()) {
		if !recoverOperation(ctx, name, op.waits, op.retry, window) || stopping() {
			return false
		}
		samples.reset()
		until := time.Now().Add(window)
		for !stopping() && !userlog.RecoveryExpired(arg.TaskID, time.Now()) {
			switch observe() {
			case satisfied:
				report("恢复后已识别后继")
				return !stopping()
			case aborted:
				return false
			case unsatisfied:
				if samples.fresh(window) {
					report("确认原目标仍未生效，停止输入")
					return false
				}
			}
			if !time.Now().Before(until) {
				break
			}
			time.Sleep(poll)
		}
	}
	return false
}

// 仅在导航轮询已排除网络、公共弹窗、登录和日切时，复用同帧结论。
// 重登或候选不完整时仍走完整检查。
func inputClear(popup string, targets []string, recognize func(string) (*maa.RecognitionDetail, error)) bool {
	if (popup == "InCommonPopup" || popup == "InForgeCommonPopup") && slices.Contains(targets, "InLogin") && slices.Contains(targets, "InBusinessDateOrTitle") {
		d, err := recognize("InSceneOverlay")
		return err == nil && d != nil && !d.Hit
	}
	d, err := recognize("InBusinessInputClear")
	return err == nil && d != nil && d.Hit
}
