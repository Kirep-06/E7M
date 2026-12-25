// Package userlog reports confirmed outcomes without controlling the pipeline.
package userlog

import (
	"sync"
	"time"

	"e7m/agent/go-service/pkg/maafocus"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

var entries = map[string]string{
	"OpenGameToHome":   "AndroidOpenGame",
	"CloseGame":        "CloseGame",
	"SecretShopStart":  "SecretShop",
	"ArtenaForgeStart": "ArtenaForge",
	"ArenaNpcStart":    "ArenaNpc",
	"ArenaPvpStart":    "ArenaPvp",
	"EpisodePushStart": "EpisodePush",
}

type sink struct {
	sync.Mutex
	tasks map[int64]*report
}

var active = &sink{tasks: make(map[int64]*report)}

func Register() {
	if maa.AgentServerAddContextSink(active) == 0 || maa.AgentServerAddTaskerSink(active) == 0 {
		log.Error().Str("component", "userlog").Msg("failed to register task log sinks")
	}
}

// Avoid calling back into Maa while holding the lock. Focus actions themselves emit events.
func (s *sink) OnTaskerTask(_ *maa.Tasker, event maa.EventStatus, d maa.TaskerTaskDetail) {
	if event == maa.EventStatusStarting {
		if name, ok := entries[d.Entry]; ok {
			s.Lock()
			s.tasks[d.TaskID] = &report{name: name}
			s.Unlock()
		}
		return
	}
	s.Lock()
	r := s.tasks[d.TaskID]
	if r != nil {
		for id, other := range s.tasks {
			if other == r {
				delete(s.tasks, id)
			}
		}
	}
	s.Unlock()
	if r == nil {
		return
	}
	// The terminal event has no live context. Use MaaEnd's tasker sink output path.
	cancelled := d.Status.Cancelled() || event == maa.EventStatusCancelled
	ok := d.Status.Success() || (!d.Status.Done() && event == maa.EventStatusSucceeded)
	maafocus.PrintLargeContentTrimNewline(r.summary(ok, cancelled, time.Now()))
}

// SubTask launches a child task; route its network and login events to the owner.
func (s *sink) OnContextTask(_ *maa.Context, event maa.EventStatus, d maa.ContextTaskDetail) {
	s.Lock()
	defer s.Unlock()
	if d.ParentTaskID == 0 || d.TaskID == d.ParentTaskID {
		return
	}
	if event == maa.EventStatusStarting {
		if r := s.tasks[d.ParentTaskID]; r != nil {
			s.tasks[d.TaskID] = r
		}
	} else if s.tasks[d.TaskID] == s.tasks[d.ParentTaskID] {
		delete(s.tasks, d.TaskID)
	}
}

func (s *sink) update(ctx *maa.Context, id int64, change func(*report) string) {
	s.Lock()
	var msg string
	if r := s.tasks[id]; r != nil {
		msg = change(r)
	}
	s.Unlock()
	if msg != "" {
		maafocus.Print(ctx, msg)
	}
}

func (s *sink) OnNodeAction(ctx *maa.Context, event maa.EventStatus, d maa.NodeActionDetail) {
	if d.Name == "_GO_SERVICE_FOCUS_" {
		return
	}
	if event != maa.EventStatusSucceeded && event != maa.EventStatusStarting {
		return
	}
	var limit uint64
	if d.Name == "SecretShopStart" && event == maa.EventStatusStarting {
		node, err := ctx.GetNode("__SecretShopRefresh")
		if err != nil {
			log.Warn().Err(err).Msg("cannot read secret shop refresh limit")
		} else if node != nil && node.MaxHit != nil {
			limit = *node.MaxHit
		}
	}
	s.update(ctx, d.TaskID, func(r *report) string {
		if event == maa.EventStatusStarting {
			if d.Name == "SecretShopStart" {
				r.limit = limit
			}
			return r.starting(d.Name)
		}
		return r.confirmed(d.Name)
	})
}

func (*sink) OnNodePipelineNode(*maa.Context, maa.EventStatus, maa.NodePipelineNodeDetail)       {}
func (*sink) OnNodeRecognitionNode(*maa.Context, maa.EventStatus, maa.NodeRecognitionNodeDetail) {}
func (*sink) OnNodeActionNode(*maa.Context, maa.EventStatus, maa.NodeActionNodeDetail)           {}
func (*sink) OnNodeRecognition(*maa.Context, maa.EventStatus, maa.NodeRecognitionDetail)         {}
func (*sink) OnNodeNextList(*maa.Context, maa.EventStatus, maa.NodeNextListDetail)               {}
