// Adapted from MaaEnd/MaaEnd bd22e81afa, agent/go-service/taskersink/taskfail (AGPL-3.0).
package taskfail

import (
	"runtime"

	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/pienv"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

var _ maa.TaskerEventSink = &Sink{}

// 仅列出正式任务入口，排除场景测试和内部子任务。
var feedbackHintEntries = map[string]struct{}{
	"OpenGameToHome":   {},
	"CloseGame":        {},
	"SecretShopStart":  {},
	"ArenaNpcStart":    {},
	"ArenaPvpStart":    {},
	"EpisodePushStart": {},
	"ArtenaForgeStart": {},
}

// Sink 为正式任务失败提供反馈入口。
type Sink struct{}

// OnTaskerTask 排除同样以 Failed 事件上报的主动取消。
func (*Sink) OnTaskerTask(_ *maa.Tasker, event maa.EventStatus, detail maa.TaskerTaskDetail) {
	if event != maa.EventStatusFailed || detail.Status.Cancelled() {
		return
	}
	logger := log.With().Int64("task_id", detail.TaskID).Str("entry", detail.Entry).Logger()
	if _, ok := feedbackHintEntries[detail.Entry]; !ok {
		logger.Debug().Msg("Task failed but entry is not in feedback hint list, skip feedback hint")
		return
	}
	// PI_CONTROLLER 可缺省。当前桌面接口仅提供 ADB，Android 本机使用原生控制器。
	kind := pienv.ControllerKind()
	if pienv.Get().ControllerRaw == "" {
		if runtime.GOOS == "android" {
			kind = pienv.ControllerKindNativeAndroid
		} else {
			kind = pienv.ControllerKindAdb
		}
	}
	if pienv.ControllerType() == "" && pienv.ControllerName() == "ADB" {
		kind = pienv.ControllerKindAdb
	}
	if kind != pienv.ControllerKindAdb && kind != pienv.ControllerKindNativeAndroid {
		logger.Debug().Str("controller", pienv.ControllerName()).Str("type", pienv.ControllerType()).Msg("Task failed on unsupported or unknown controller, skip feedback hint")
		return
	}
	logger.Info().Str("controller", kind).Msg("Task failed, showing feedback hint")
	const key = "tasker.task_failed_feedback_hint"
	const issuesURL = "https://github.com/Kirep-06/E7M/issues"
	// MFA 只将带级别前缀的 Agent 输出作为 Markdown 显示在任务日志中。
	if kind == pienv.ControllerKindAdb && pienv.ClientName() == "MFAAvalonia" {
		maafocus.PrintLargeContentTrimNewline("info: " + i18n.T(key+".before_link") +
			"[" + i18n.T(key+".link_text") + "](" + issuesURL + ")" + i18n.T(key+".after_link"))
		return
	}
	maafocus.PrintLargeContentTrimNewline(i18n.RenderHTML(key, map[string]any{
		"IssuesURL": issuesURL,
	}))
}
