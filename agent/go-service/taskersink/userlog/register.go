// Package userlog routes borrowed framework callbacks to their root task.
package userlog

import (
	"encoding/json"
	"sync"
	"time"

	"e7m/agent/go-service/taskersink/taskfail"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Reporter belongs to one execution. Finish returns a message only at an
// explicit business exit. Both methods run under the sink lock without Maa calls.
type Reporter interface {
	Action(name string, starting bool) Message
	Finish(name string, success bool) Message
}

type entry struct {
	create  func() Reporter
	observe func(*maa.Context, maa.NodeActionDetail)
}

type run struct {
	id            int64
	business      Reporter
	observe       func(*maa.Context, maa.NodeActionDetail)
	scene         recovery
	relogins      int
	loggingIn     bool
	loginEpoch    uint64
	standalone    bool
	openGameOnly  bool
	episode       bool
	recoveryUntil time.Time
	stalledStage  string
}

type sink struct {
	sync.Mutex
	tasks map[int64]*run
}

var (
	entries                      = map[string]entry{}
	active                       = &sink{tasks: make(map[int64]*run)}
	_       maa.TaskerEventSink  = (*sink)(nil)
	_       maa.ContextEventSink = (*sink)(nil)
)

// RegisterEntry binds a root entry during startup. The optional observer can
// read existing action details outside the lock, only during Action.Starting.
func RegisterEntry(name string, create func() Reporter, observe func(*maa.Context, maa.NodeActionDetail)) {
	entries[name] = entry{create, observe}
}

// Register installs the two lifecycle listeners before tasks can run.
func Register() {
	if maa.AgentServerAddContextSink(active) == 0 || maa.AgentServerAddTaskerSink(active) == 0 {
		log.Error().Str("component", "userlog").Msg("failed to register task log sinks")
	}
}

func (s *sink) remove(r *run) {
	for id, other := range s.tasks {
		if other == r {
			delete(s.tasks, id)
		}
	}
}

func (s *sink) OnTaskerTask(_ *maa.Tasker, event maa.EventStatus, d maa.TaskerTaskDetail) {
	s.Lock()
	defer s.Unlock()
	if event == maa.EventStatusStarting {
		if e, ok := entries[d.Entry]; ok {
			s.tasks[d.TaskID] = &run{id: d.TaskID, business: e.create(), observe: e.observe}
		} else if taskfail.IsFormalEntry(d.Entry) || d.Entry == "SceneEnterMailbox" || d.Entry == "SceneEnterSecretShop" {
			// Some tasks have no business reporter, but still share the login exit.
			s.tasks[d.TaskID] = &run{id: d.TaskID}
		}
		if r := s.tasks[d.TaskID]; r != nil {
			r.episode = d.Entry == "EpisodePushStart"
			r.openGameOnly = d.Entry == "OpenGameToHome"
			r.standalone = r.openGameOnly || d.Entry == "CloseGame" || d.Entry == "EquipmentEnhanceStart"
		}
		return
	}
	r := s.tasks[d.TaskID]
	if r == nil || r.id != d.TaskID {
		return
	}
	s.remove(r)
	if !r.recoveryUntil.IsZero() {
		log.Info().Int64("task_id", r.id).Str("stage", r.stalledStage).Bool("success", event == maa.EventStatusSucceeded).Bool("cancelled", d.Status.Cancelled()).Msg("恢复后任务结束")
	}
	// No live context remains. Do not send a second summary or delay cancellation.
	if r.business != nil && event == maa.EventStatusFailed && !d.Status.Cancelled() {
		diag := log.Warn().Int64("task_id", d.TaskID).Str("entry", d.Entry)
		if p, ok := r.business.(interface{ Partial() Message }); ok {
			diag.Str("confirmed", plain(p.Partial()))
		}
		diag.Msg("task ended outside a business exit")
	}
}

func (s *sink) OnContextTask(_ *maa.Context, event maa.EventStatus, d maa.ContextTaskDetail) {
	if d.ParentTaskID == 0 || d.TaskID == d.ParentTaskID {
		return
	}
	s.Lock()
	defer s.Unlock()
	if event == maa.EventStatusStarting {
		if parent := s.tasks[d.ParentTaskID]; parent != nil {
			s.tasks[d.TaskID] = parent
		}
	} else if r := s.tasks[d.TaskID]; r != nil && r == s.tasks[d.ParentTaskID] {
		if child, ok := r.business.(interface{ Child(string, bool) }); ok && d.ParentTaskID == r.id {
			child.Child(d.Entry, event == maa.EventStatusSucceeded)
		}
		delete(s.tasks, d.TaskID)
	}
}

// Update commits observations made by a business callback. The callback must
// not access Maa or retain the reporter. Rendering and Focus run after unlock.
func Update(ctx *maa.Context, id int64, change func(Reporter) Message) {
	active.Lock()
	var msg Message
	if r := active.tasks[id]; r != nil && r.business != nil {
		msg = change(r.business)
	}
	active.Unlock()
	send(ctx, msg)
}

func (s *sink) OnNodeAction(ctx *maa.Context, event maa.EventStatus, d maa.NodeActionDetail) {
	starting := event == maa.EventStatusStarting
	if d.Name == "_GO_SERVICE_FOCUS_" || (!starting && event != maa.EventStatusSucceeded) {
		return
	}
	s.Lock()
	r := s.tasks[d.TaskID]
	if r != nil && !starting {
		if d.Name == "__ScenePrivateAnyEnterHomeSuccess" && r.loggingIn {
			r.loginEpoch++
			r.loggingIn = false
		} else if businessProgress(d.Name) {
			r.relogins, r.loggingIn = 0, false
		}
		if (businessProgress(d.Name) || d.Name == "EpisodeVictoryConfirmed") && !r.recoveryUntil.IsZero() {
			log.Info().Int64("task_id", r.id).Str("stage", r.stalledStage).Str("progress", d.Name).Msg("恢复后已确认业务进展")
			r.recoveryUntil = time.Time{}
			r.stalledStage = ""
		}
	}
	s.Unlock()
	if r == nil {
		return
	}
	root := r.id == d.TaskID
	if root && starting && r.observe != nil {
		r.observe(ctx, d)
	}
	login := starting && (d.Name == "OpenGameLoginRequired" || d.Name == "SceneLoginRequired")
	if root && !starting {
		taskfail.ManualActionReported(r.id, d.Name)
	}
	if r.business == nil && !login {
		return
	}
	restricted := false
	if login && ctx != nil {
		if task := ctx.GetTasker(); task != nil {
			if task.Stopping() {
				return
			}
			hit, err := task.GetRecognitionDetail(d.RecognitionID)
			restricted = err == nil && hit != nil && hit.Hit && hit.Name == d.Name &&
				len(hit.CombinedResult) == 1 && hit.CombinedResult[0] != nil && hit.CombinedResult[0].Name == "InLoginIpRestricted"
		}
	}
	s.Lock()
	var msg Message
	if s.tasks[d.TaskID] == r {
		msg = r.scene.action(d.Name, starting)
		if login && len(msg) > 0 {
			if restricted {
				msg[0].Text = Text("ipRestricted")
			}
			taskfail.LoginReported(r.id)
		}
		if root && r.business != nil {
			msg = append(msg, r.business.Action(d.Name, starting)...)
		} else if obs, ok := r.business.(interface{ Recovery(string) }); starting && ok {
			obs.Recovery(d.Name)
		}
	}
	s.Unlock()
	send(ctx, msg)
}

// NodeDetails names the hit. The parent name alone can only identify a
// timeout, never a successful leaf or the owner of a failed action.
func hitName(d maa.NodePipelineNodeDetail, success bool) string {
	if len(d.NodeDetails) == 0 {
		if !success && d.Reason == "recognition_timeout" {
			return d.Name
		}
		return ""
	}
	var hit struct{ Name string }
	if json.Unmarshal(d.NodeDetails, &hit) != nil {
		return ""
	}
	return hit.Name
}

func (s *sink) OnNodePipelineNode(ctx *maa.Context, event maa.EventStatus, d maa.NodePipelineNodeDetail) {
	ok := event == maa.EventStatusSucceeded
	if (!ok && event != maa.EventStatusFailed) || d.Name == "_GO_SERVICE_FOCUS_" {
		return
	}
	s.Lock()
	r := s.tasks[d.TaskID]
	s.Unlock()
	if r == nil || r.id != d.TaskID || r.business == nil {
		return
	}
	name := hitName(d, ok)
	if name == "" || name == "_GO_SERVICE_FOCUS_" {
		return
	}
	if !ok {
		if ctx == nil || d.Reason != "action_failed" && d.Reason != "recognition_timeout" {
			return
		}
		node, err := ctx.GetNode(name)
		if err != nil || node == nil || len(node.OnError) > 0 {
			return
		}
	}
	s.Lock()
	var msg Message
	if s.tasks[d.TaskID] == r && !r.scene.login {
		msg = r.business.Finish(name, ok)
		// Take the data once. This says nothing about delivery or panel visibility.
		if len(msg) > 0 {
			s.remove(r)
		}
	}
	s.Unlock()
	send(ctx, msg)
}

// E7MSkipEmptyNodeEvents 仅允许构建适配跳过下方三个空回调。增加处理逻辑时移除此声明。
func (*sink) E7MSkipEmptyNodeEvents() {}

func (*sink) OnNodeRecognitionNode(*maa.Context, maa.EventStatus, maa.NodeRecognitionNodeDetail) {}
func (*sink) OnNodeActionNode(*maa.Context, maa.EventStatus, maa.NodeActionNodeDetail)           {}
func (*sink) OnNodeRecognition(*maa.Context, maa.EventStatus, maa.NodeRecognitionDetail)         {}
func (*sink) OnNodeNextList(*maa.Context, maa.EventStatus, maa.NodeNextListDetail)               {}

// RecoveryWindow 共用根任务的无进展预算。回厅、画面变化、重登和换阶段均不续时。
func RecoveryWindow(id int64, stage string, now time.Time, wait time.Duration) (time.Time, bool, bool) {
	active.Lock()
	defer active.Unlock()
	r := active.tasks[id]
	// 独立启动只在受控返回连续两次无效后复用恢复预算，其他独立任务仍不参与。
	if r == nil || stage == "" || (r.standalone && !(r.openGameOnly && stage == "__ScenePrivateHomeBack")) {
		return time.Time{}, false, false
	}
	if r.recoveryUntil.IsZero() {
		r.recoveryUntil = now.Add(max(90*time.Second, wait+15*time.Second))
	}
	repeated := r.stalledStage == stage
	r.stalledStage = stage
	return r.recoveryUntil, repeated, r.episode
}

// RecoveryExpired 让回厅中的加载自循环遵守同一个截止时刻。
func RecoveryExpired(id int64, now time.Time) bool {
	active.Lock()
	defer active.Unlock()
	r := active.tasks[id]
	return r != nil && !r.recoveryUntil.IsZero() && !now.Before(r.recoveryUntil)
}
