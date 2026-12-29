package episode

import (
	"encoding/json"
	"image"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Repeat owns dispatch, retries and their shared budget. The parent only
// tracks the original result deadline and handoff to a different warning.
type submission struct {
	Node, Successor     string
	Resumed, Dispatched bool
	Deadline            int64
}

const (
	startNode      = "EpisodeStart"
	resultWindow   = 20 * time.Second
	sampleInterval = 500 * time.Millisecond
)

func (s submission) expired(now int64) bool {
	return s.Deadline <= 0 || now >= s.Deadline
}

func (s submission) eligible(node string, hits uint64, now int64) bool {
	if s.Successor != "" && s.Successor != node {
		return false
	}
	if s.Node == "" {
		return node == startNode && (hits == 0 || s.Resumed)
	}
	return !s.expired(now) && s.Dispatched && node != s.Node && node != startNode && (hits == 0 || s.Resumed)
}

type submitFrame struct {
	source string
	box    maa.Rect
}

// EpisodeEnough checks the current cost and balance on the start screen.
func (s submission) matches(node string, f submitFrame) bool {
	return f.source == "__"+node+"Ready"
}

// The result observer runs after Click has returned. A network interruption
// can delay the first observation, but cannot extend the original deadline.
func (s *submission) observeDispatch(hits uint64, now int64) bool {
	if hits == 0 || s.expired(now) {
		return false
	}
	s.Dispatched = true
	return true
}

func (s *submission) observeProgress(next string) {
	if next == s.Node || next == "" {
		return
	}
	if s.Successor != "" && s.Successor != next {
		next = "__EpisodeProgressVisible"
	}
	s.Successor = next
}

func (s *submission) read(ctx *maa.Context, img image.Image, node string, fresh bool) (submitFrame, bool) {
	frame, ok := img.(*image.RGBA)
	if !ok || frame == nil || frame.Bounds() != image.Rect(0, 0, 1280, 720) {
		return submitFrame{}, false
	}
	// On recapture a result can replace the source entirely. Check it before
	// the source, so even a missing source cannot revive the previous request.
	if fresh && s.blocked(ctx, frame, node, true) {
		return submitFrame{}, false
	}
	source := "__" + node + "Ready"
	d, err := ctx.RunRecognition(source, frame)
	if err != nil || d == nil || !d.Hit || d.Name != source {
		return submitFrame{}, false
	}
	if node != startNode {
		s.observeProgress(node)
	}
	if !fresh && s.blocked(ctx, frame, node, false) {
		return submitFrame{}, false
	}
	box := d.Box
	// Keep the original warning visible to progress and conflict checks
	// even when its button text cannot be located for dispatch.
	if node == "EpisodeAcceptWarning" {
		var ok bool
		box, ok = labelBounds(frame, box)
		if !ok {
			return submitFrame{}, false
		}
	}
	if box[0] < 0 || box[1] < 0 || box[2] <= 0 || box[3] <= 0 ||
		box[2] > 1280-box[0] || box[3] > 720-box[1] {
		return submitFrame{}, false
	}
	f := submitFrame{source: d.Name, box: box}
	return f, s.matches(node, f)
}

func (s *submission) blocked(ctx *maa.Context, frame *image.RGBA, node string, fresh bool) bool {
	for _, other := range []string{"__EpisodeProgressVisible", "EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning"} {
		if other == node {
			continue
		}
		source := other
		if other != "__EpisodeProgressVisible" {
			// EpisodeReady already excludes every warning on a positive match.
			if !fresh && node == startNode {
				return false
			}
			source = "__" + other + "Ready"
		}
		d, err := ctx.RunRecognition(source, frame)
		if err != nil || d == nil {
			return true
		}
		if d.Hit {
			s.observeBlock(other, d)
			return true
		}
	}
	return false
}

func (s *submission) observeBlock(other string, d *maa.RecognitionDetail) {
	// Before the first Click a tutorial only cancels this capture. The
	// preparation parent handles it and rechecks the button on return.
	// In v4.1.0 the last Or child identifies the hit; nested Hit is unset.
	if s.Node == "" && s.Successor == "" && other == "__EpisodeProgressVisible" &&
		d != nil && d.Hit && d.Name == other && maa.RecognitionType(d.Algorithm) == maa.RecognitionTypeOr {
		if n := len(d.CombinedResult); n > 0 {
			last := d.CombinedResult[n-1]
			if last != nil && last.Name == "InSkippableTutorial" {
				return
			}
		}
	}
	s.observeProgress(other)
}

func (s submission) confirm(node string, first, last submitFrame, now int64) (submission, bool) {
	// Both captures belong to this dispatch. A later attempt must prove the
	// same business identity again, even when the button has moved.
	if first.source != last.source ||
		!recogtarget.WithinDrift(recogtarget.RiskIrreversible, first.box, last.box) ||
		!s.matches(node, last) || (s.Node != "" && s.expired(now)) ||
		(s.Successor != "" && s.Successor != node) {
		return s, false
	}
	if s.Node != node {
		s.Deadline = now + resultWindow.Milliseconds()
	}
	s.Node, s.Successor = node, ""
	s.Dispatched = false
	return s, true
}

func (*submission) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	data, err := ctx.GetNodeJSON("__EpisodeState")
	var n struct{ Attach progress }
	valid := err == nil && json.Unmarshal([]byte(data), &n) == nil && n.Attach.Kind == fightStage
	s := n.Attach.Submission
	save := func() bool {
		if s == n.Attach.Submission {
			return true
		}
		n.Attach.Submission = s
		if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach}}); err != nil {
			log.Error().Err(err).Msg("保存战前请求信息失败")
			return false
		}
		return true
	}
	now := time.Now().UnixMilli()
	if a.CustomRecognitionName == "EpisodeSubmitExpired" {
		hits, err := ctx.GetHitCount(s.Node)
		// 未见战果候选且期限已到时允许复核未知页，驱动报错沿用同一观察路径。
		if valid && err == nil && hits > 0 && s.Deadline > 0 && s.expired(now) {
			if failed, e := ctx.GetHitCount("__EpisodeAwaitReceipt"); e == nil && failed == 0 {
				if e := ctx.SetAnchor("EpisodeExpiredRecovery", "__EpisodeTimeout"); e != nil {
					log.Warn().Err(e).Msg("无法登记超时复核")
				}
			}
		}
		if !valid || err != nil || !s.observeDispatch(hits, now) || !save() {
			log.Warn().Str("request", s.Node).Msg("战前请求状态不明或已超时，停止提交")
			return &maa.CustomRecognitionResult{Box: a.Roi}, true
		}
		return nil, false
	}
	node := a.CurrentTaskName
	if valid && s.Node != "" && node == "__"+s.Node+"Retry" {
		// The pending action owns its retries. Read the original ready check
		// again, including cost and competing results, without advancing it.
		if s.Successor != "" || s.expired(now) {
			return nil, false
		}
		frame, ok := s.read(ctx, a.Img, s.Node, true)
		if !ok || s.expired(time.Now().UnixMilli()) || task.Stopping() {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: frame.box}, true
	}
	hits, err := ctx.GetHitCount(node)
	if !valid || err != nil || !s.eligible(node, hits, now) {
		return nil, false
	}
	// A confirmation can vanish on the last capture. Preserve any observed
	// progress on a miss too, without selecting a node or charging a hit.
	defer func() {
		if !task.Stopping() && s.Successor != "" && unchanged(ctx, "__EpisodeState", data) {
			save()
		}
	}()
	// Keep changes local to this observation. A fresh successor must still
	// seal the old request even if the original source is no longer there.
	fresh := false
	read := func(img image.Image) (submitFrame, maa.Rect, bool) {
		sample, ok := s.read(ctx, img, node, fresh)
		return sample, sample.box, ok
	}
	capture := func() image.Image {
		if hits > 0 {
			time.Sleep(sampleInterval)
		}
		ctrl := task.GetController()
		if ctrl == nil || task.Stopping() {
			return nil
		}
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			return nil
		}
		img, err := ctrl.CacheImageInto(nil)
		if err != nil || img == nil {
			return nil
		}
		fresh = true
		return img
	}
	var next submission
	same := func(first, last submitFrame) bool {
		var ok bool
		next, ok = s.confirm(node, first, last, time.Now().UnixMilli())
		return ok
	}
	last, _, ok := recogtarget.VerifySeries(ctx, a, recogtarget.RiskIrreversible, read, same, capture)
	if !ok || task.Stopping() || !unchanged(ctx, "__EpisodeState", data) {
		return nil, false
	}
	s = next
	if task.Stopping() || !save() || task.Stopping() || next.expired(time.Now().UnixMilli()) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: last.box}, true
}
