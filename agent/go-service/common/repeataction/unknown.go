package repeataction

import (
	"bytes"
	"image"
	"time"

	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type observeUnknown struct{}

var _ maa.CustomActionRunner = &observeUnknown{}

// 仅由已登记的只读等待进入。观察结果指定本次措施，原业务负责判定续接后是否有进展。
func (*observeUnknown) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil || arg.CurrentTaskName != "SceneObserveUnknown" {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	ctrl := task.GetController()
	entry, err := ctx.GetAnchor("SceneRecoverySource")
	if err != nil {
		return false
	}
	var source string
	switch entry {
	case "SceneRecoverUnknown":
		source = "SceneRecoveryWait"
	case "__ScenePrivateRecoverHomeBack":
		source = "SceneHomeBackWait"
	case "SceneRecoverNavigation":
		source = "SceneNavigationWait"
	case "SceneRecoverOperation":
		source = "SceneOperationWait"
	case "SceneRecoverReceipt":
		source = "SceneReceiptWait"
	default:
		return false
	}
	stage, err := ctx.GetAnchor(source)
	if ctrl == nil || err != nil || stage == "" {
		return false
	}
	node, err := ctx.GetNode(stage)
	if err != nil || node == nil || node.Timeout == nil || *node.Timeout <= 0 {
		return false
	}
	wait := time.Duration(*node.Timeout) * time.Millisecond
	deadline, repeated, episode := userlog.RecoveryWindow(arg.TaskID, stage, time.Now(), wait)
	if deadline.IsZero() {
		return false
	}
	home := source == "SceneHomeBackWait"
	until := deadline
	if home {
		until = homeRecoveryDeadline(ctx, deadline)
	}
	active := func() bool {
		return !task.Stopping() && (!home || (ctrl.Connected() && time.Now().Before(until)))
	}
	route := func(reason, action, retry string) bool {
		if !active() {
			return false
		}
		// 不发放一轮超出剩余预算的完整等待。导航由原调用者决定下一步，不能覆盖业务续接点。
		remaining := time.Until(deadline)
		if remaining <= 0 || (retry != "" && remaining < wait) {
			action = "FailedNode"
			retry = ""
			reason = "无进展等待额度耗尽"
		}
		if source == "SceneNavigationWait" || source == "SceneOperationWait" || home {
			retry = ""
		}
		log.Info().Int64("task_id", arg.TaskID).Str("stage", stage).Str("reason", reason).Str("action", action).Str("resume", retry).Msg("业务等待超时复核")
		return ctx.SetAnchor("SceneRecoveryRetry", retry) == nil && active() && ctx.SetAnchor("SceneRecoveryDecision", action) == nil && active()
	}
	var first, frame *image.RGBA
	for sample := 0; sample <= 7; sample++ {
		if sample > 0 {
			delay := time.Second
			if home {
				delay = min(delay, time.Until(until))
			}
			time.Sleep(delay)
		}
		if !active() {
			return false
		}
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil {
			return false
		}
		job.Wait()
		if !job.Success() || !active() {
			return false
		}
		frame, err = ctrl.CacheImageInto(frame)
		if err != nil || frame == nil || frame.Bounds().Empty() {
			return false
		}
		if first != nil && (frame.Rect != first.Rect || !bytes.Equal(first.Pix, frame.Pix)) {
			return route("画面变化，交回原阶段复核", "EmptyNode", stage)
		}
		if sample != 0 && sample != 7 {
			continue
		}
		if source == "SceneOperationWait" {
			current, err := ctx.RunRecognition("SceneOperationKnown", frame)
			if err != nil || current == nil || task.Stopping() {
				return false
			}
			if current.Hit {
				return route("操作来源或后继已可识别", "EmptyNode", "")
			}
		}
		knownNode := "SceneRecoveryKnown"
		if home {
			if !validHomeFrame(frame) {
				return route("加载画面，交回回厅候选", "EmptyNode", "")
			}
			knownNode = "__ScenePrivateRecoverHomeBackKnown"
		}
		known, err := ctx.RunRecognition(knownNode, frame)
		if err != nil || known == nil || task.Stopping() {
			return false
		}
		if known.Hit {
			if source == "SceneReceiptWait" {
				return route("等待原回执，保留已提交状态", "EmptyNode", stage)
			}
			if source == "SceneRecoveryWait" {
				pack, err := ctx.RunRecognition("InStarterPack", frame)
				if err != nil || pack == nil {
					return false
				}
				if pack.Hit && time.Now().Before(deadline) {
					return route("礼包遮挡，关闭后回厅重入", "SceneAnyEnterHome", "")
				}
				home, err := ctx.RunRecognition("InHomeArrived", frame)
				if err != nil || home == nil {
					return false
				}
				if home.Hit {
					return route("已回大厅，按业务记录重入", "EmptyNode", "")
				}
			}
			if repeated && !home && stage != "SceneAnyEnterHome" && time.Now().Before(deadline) {
				exit, err := ctx.RunRecognition("SceneRecoveryCanReturn", frame)
				if err != nil || exit == nil {
					return false
				}
				if exit.Hit {
					return route("重新定位无进展，已确认可安全返回", "SceneAnyEnterHome", "")
				}
			}
			return route("已知画面，交回原阶段处理", "EmptyNode", stage)
		}
		if first == nil {
			first, frame = frame, nil
		}
	}
	restart := "SceneBusinessRestart"
	if source == "SceneReceiptWait" {
		return route("未见回执，继续只读复核", "EmptyNode", stage)
	}
	if episode {
		restart = "__EpisodeRestartUnknown"
	}
	return route("持续未知且静止，无法在游戏内定位", restart, "")
}
