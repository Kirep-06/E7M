// Adapted from MaaEnd/MaaEnd bd22e81afa, agent/go-service/taskersink/taskfail (AGPL-3.0).
package taskfail

import (
	"encoding/json"
	"errors"
	"runtime"
	"sync"

	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/pienv"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const (
	launch    = "OpenGameToHome"
	issuesURL = "https://github.com/Kirep-06/E7M/issues"
)

// A nonzero ID identifies the exact recognition whose SubTask parameter
// failed type checking. No action data or borrowed handles survive the callback.
type root struct {
	entry           string
	typeErrorRecoID int64
}

type sink struct {
	sync.Mutex
	roots map[int64]root
}

var _ maa.TaskerEventSink = (*sink)(nil)

// IsFormalEntry limits shared failure and login reporting to user tasks.
func IsFormalEntry(entry string) bool {
	switch entry {
	case launch, "CloseGame", "MailboxClaimAll", "SecretShopStart", "ShopEnergy", "ArenaNpcStart", "ArenaPvpStart",
		"EpisodePushStart", "ArtenaForgeStart", "EquipmentEnhanceStart", "WorldBossStart", "ForestStart", "DailyFreeSummon", "DimensionalExplorationStart":
		return true
	}
	return false
}

// LoginReported consumes the generic failure hint for the same root only.
func LoginReported(id int64) {
	active.Lock()
	defer active.Unlock()
	delete(active.roots, id)
}

// ManualActionReported skips the generic hint only for the root that
// completed a manual intervention prompt before its FailedNode.
func ManualActionReported(id int64, node string) {
	var entry string
	switch node {
	case "__SummonSetup", "__SummonWishPrompt":
		entry = "DailyFreeSummon"
	case "EpisodeTutorialStop":
		entry = "EpisodePushStart"
	default:
		return
	}
	active.Lock()
	defer active.Unlock()
	if active.roots[id].entry == entry {
		delete(active.roots, id)
	}
}

// RecordSubTaskError records only a malformed root launch with no recovery path.
func RecordSubTaskError(ctx *maa.Context, arg *maa.CustomActionArg, err error) {
	if ctx != nil {
		active.record(arg, err, ctx.GetNode, ctx.GetHitCount)
	}
}

func (s *sink) record(arg *maa.CustomActionArg, err error, getNode func(string) (*maa.Node, error), count func(string) (uint64, error)) {
	var typeErr *json.UnmarshalTypeError
	if !errors.As(err, &typeErr) || arg == nil ||
		arg.CurrentTaskName != launch || arg.CustomActionName != "SubTask" ||
		arg.RecognitionDetail == nil || arg.RecognitionDetail.ID == 0 || arg.RecognitionDetail.Name != launch {
		return
	}
	// MaaFramework v6.1.0-rc.1 Context.cpp:51–61 shares task_id and hit
	// counts with clones. PipelineTask.cpp:376–379 increments before the
	// action, so a nested invocation of this same entry is not its first hit.
	hits, countErr := count(launch)
	if countErr != nil || hits != 1 {
		return
	}
	// An override can add a fallback or repeat the action. Neither proves
	// that this error directly terminated the entry.
	node, err := getNode(launch)
	if err != nil || node == nil || len(node.OnError) != 0 || (node.Repeat != nil && *node.Repeat != 1) {
		return
	}
	s.Lock()
	defer s.Unlock()
	if r := s.roots[arg.TaskID]; r.entry == launch {
		r.typeErrorRecoID = arg.RecognitionDetail.ID
		s.roots[arg.TaskID] = r
	}
}

// Like MaaEnd bd22e81 taskersink/taskfail, listen only to Tasker roots.
// Every terminal notification consumes the evidence, including cancellations
// delivered under the Failed or Succeeded event name.
func (s *sink) consume(event maa.EventStatus, d maa.TaskerTaskDetail, controller string) (typeErrorID int64, failed bool) {
	s.Lock()
	defer s.Unlock()
	if event == maa.EventStatusStarting {
		delete(s.roots, d.TaskID)
		if d.TaskID != 0 && IsFormalEntry(d.Entry) {
			s.roots[d.TaskID] = root{entry: d.Entry}
		}
		return 0, false
	}
	r := s.roots[d.TaskID]
	delete(s.roots, d.TaskID)
	if event != maa.EventStatusFailed || !d.Status.Failure() || d.Reason == "cancelled" || r.entry == "" ||
		r.entry != d.Entry || (controller != pienv.ControllerKindAdb && controller != pienv.ControllerKindNativeAndroid) {
		return 0, false
	}
	if d.Reason == "action_failed" {
		return r.typeErrorRecoID, true
	}
	return 0, true
}

// OnTaskerTask relies only on terminal fields. A reverse task query from
// this notification can block the agent connection.
func (s *sink) OnTaskerTask(_ *maa.Tasker, event maa.EventStatus, d maa.TaskerTaskDetail) {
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
	id, failed := s.consume(event, d, kind)
	if !failed {
		if event == maa.EventStatusFailed && d.Status.Failure() && d.Reason != "cancelled" {
			log.Debug().Int64("task_id", d.TaskID).Str("entry", d.Entry).Str("controller", kind).Msg("No eligible root task or unsupported controller, skip feedback hint")
		}
		return
	}
	log.Info().Int64("task_id", d.TaskID).Str("entry", d.Entry).Str("controller", kind).Msg("Task failed, showing feedback hint")
	// Preserve the specific configuration error without a second generic hint.
	if id != 0 {
		if line := feedback(pienv.ClientName()); line != "" {
			maafocus.PrintLargeContentTrimNewline(line)
			return
		}
	}
	const key = "tasker.task_failed_feedback_hint"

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

func feedback(client string) string {
	const template = "userlog.feedback_hint"
	const key = "userlog.feedback"
	message := i18n.T(key)
	if message == "" || message == key {
		return ""
	}
	body := i18n.RenderHTML(template, map[string]any{"Text": message, "URL": issuesURL})
	if body == "" || body == template {
		return ""
	}
	// No Context survives a terminal event. MFA strips the severity prefix
	// before rendering Markdown. MaaFwApp classifies a standalone HTML line as Focus.
	switch client {
	case "MFAAvalonia":
		return "info: " + body
	case "MaaFwApp":
		return body
	}
	return ""
}
