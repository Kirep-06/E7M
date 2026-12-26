package taskfail

import (
	"encoding/json"
	"sync"

	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/pienv"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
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

// RecordSubTaskError records only a malformed root launch with no recovery path.
func RecordSubTaskError(ctx *maa.Context, arg *maa.CustomActionArg, err error) {
	if ctx != nil {
		active.record(arg, err, ctx.GetNode, ctx.GetHitCount)
	}
}

func (s *sink) record(arg *maa.CustomActionArg, err error, getNode func(string) (*maa.Node, error), count func(string) (uint64, error)) {
	if _, ok := err.(*json.UnmarshalTypeError); !ok || arg == nil ||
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
func (s *sink) consume(event maa.EventStatus, d maa.TaskerTaskDetail, controller string) int64 {
	s.Lock()
	defer s.Unlock()
	if event == maa.EventStatusStarting {
		delete(s.roots, d.TaskID)
		switch d.Entry {
		case launch, "CloseGame", "SecretShopStart", "ArenaNpcStart", "ArenaPvpStart", "EpisodePushStart", "ArtenaForgeStart":
			if d.TaskID != 0 {
				s.roots[d.TaskID] = root{entry: d.Entry}
			}
		}
		return 0
	}
	r := s.roots[d.TaskID]
	delete(s.roots, d.TaskID)
	if event != maa.EventStatusFailed || !d.Status.Failure() || d.Reason != "action_failed" ||
		r.entry != d.Entry || (controller != pienv.ControllerKindAdb && controller != pienv.ControllerKindNativeAndroid) {
		return 0
	}
	return r.typeErrorRecoID
}

// OnTaskerTask relies only on terminal fields. A reverse task query from
// this notification can block the agent connection.
func (s *sink) OnTaskerTask(_ *maa.Tasker, event maa.EventStatus, d maa.TaskerTaskDetail) {
	if s.consume(event, d, pienv.ControllerKind()) == 0 {
		return
	}
	if line := feedback(pienv.ClientName()); line != "" {
		maafocus.PrintLargeContentTrimNewline(line)
	}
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
