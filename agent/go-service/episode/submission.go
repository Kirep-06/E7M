package episode

import (
	"encoding/json"
	"image"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Only the currently pending request can be retried. Native Click owns dispatch
// and max_hit, including driver failures. These observations reserve no hits.
type submission struct {
	Node, Energy, Successor string
	Deadline, RetryAt       int64
}

const (
	startNode      = "EpisodeStart"
	resultWindow   = 20 * time.Second
	retryWindow    = 3 * time.Second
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
		return node == startNode && hits == 0
	}
	if s.expired(now) || s.RetryAt == 0 {
		return false
	}
	if node != s.Node {
		return node != startNode && hits == 0
	}
	return hits > 0 && hits < 3 && now >= s.RetryAt
}

type submitFrame struct {
	source, energy string
	box            maa.Rect
}

// The stage was chosen on the list. Only verify the action itself here.
// An energy change is a possible debit, never permission to resubmit.
func (s submission) matches(node string, f submitFrame) bool {
	return f.source == "__"+node+"Ready" && f.energy != "" && (s.Node == "" || s.Energy == f.energy)
}

// The result observer runs after Click has returned. A network interruption
// can delay the first observation, but cannot extend the original deadline.
func (s *submission) observeDispatch(hits uint64, now int64) bool {
	if hits == 0 || hits > 3 || s.expired(now) {
		return false
	}
	if s.RetryAt == 0 {
		s.RetryAt = now + retryWindow.Milliseconds()
	}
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
	f := submitFrame{source: d.Name, energy: text(ctx, frame, "EpisodeEnergy"), box: box}
	if s.Node != "" && f.energy != "" && s.Energy != f.energy {
		// Even a later return to the old balance cannot void a possible debit.
		s.observeProgress("__EpisodeProgressVisible")
	}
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
	if *s == (submission{}) && other == "__EpisodeProgressVisible" &&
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
	if first.source != last.source || first.energy != last.energy ||
		!recogtarget.WithinDrift(recogtarget.RiskIrreversible, first.box, last.box) ||
		!s.matches(node, last) || (s.Node != "" && s.expired(now)) ||
		(s.Successor != "" && s.Successor != node) {
		return s, false
	}
	if s.Node != node {
		s.Deadline = now + resultWindow.Milliseconds()
	}
	if s.Node == "" {
		s.Energy = last.energy
	}
	s.Node, s.Successor = node, ""
	s.RetryAt = 0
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
		// 只有正常发出且等待期限已到的请求才允许复核未知页。输入异常只查回执。
		if valid && err == nil && hits > 0 && hits <= 3 && s.Deadline > 0 && s.expired(now) {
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
