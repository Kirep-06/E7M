package episode

import (
	"image"
	"sync"

	"e7m/agent/go-service/common/repeataction"
	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// 重进时节点命中次数会重置，同段剧情的实际输入额度仍由公共组件保留。
// 长按用尽后继续等待剧情或战果，不能再选中一个必然失败的输入动作。
func videoInput(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil || !repeataction.VideoHoldAvailable(ctx) {
		return nil, false
	}
	d, err := ctx.RunRecognition("__EpisodeVideoBlocked", a.Img)
	if err != nil || d == nil || d.Hit {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: a.Roi}, true
}

type storyObservation struct {
	previous *image.RGBA
	changes  int
	phase    string
}

type storyMotion struct {
	mu           sync.Mutex
	observations map[int64]storyObservation
}

var (
	_ maa.CustomRecognitionRunner = &storyMotion{}
	_ maa.ContextEventSink        = &storyMotion{}
	_ maa.TaskerEventSink         = &storyMotion{}
)

// Story motion follows Bria 02ac0f2ac app/flows/story_fallback.py.
// Compare RGB only. MaaFramework adds an opaque alpha channel on decode.
func changed(a, b *image.RGBA) bool {
	if a.Rect != b.Rect || a.Rect.Empty() {
		return false
	}
	const meanThreshold = 2
	width, height := a.Rect.Dx(), a.Rect.Dy()
	threshold := meanThreshold * 3 * width * height
	sum := 0
	for y := 0; y < height; y++ {
		left, right := a.Pix[y*a.Stride:], b.Pix[y*b.Stride:]
		for x := 0; x < width*4; x += 4 {
			for channel := range 3 {
				d := int(left[x+channel]) - int(right[x+channel])
				if d < 0 {
					d = -d
				}
				sum += d
			}
		}
		if sum >= threshold {
			return true
		}
	}
	return false
}

// Like Bria 02ac0f2ac, compare each unknown frame with the previous round's
// frame. A still frame resets the count and becomes the new baseline.
func (s *storyMotion) observe(taskID int64, frame *image.RGBA) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	observation := s.observations[taskID]
	if observation.previous != nil && changed(observation.previous, frame) {
		observation.changes++
	} else {
		observation.changes = 0
	}
	if observation.changes == 3 {
		delete(s.observations, taskID)
		return true
	}
	// The Go binding gives the recognizer an owned copy of the image.
	observation.previous = frame
	s.observations[taskID] = observation
	return false
}

func (s *storyMotion) reset(taskID int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.observations, taskID)
}

func (s *storyMotion) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.TaskID <= 0 || !recogtarget.RoundAvailable(arg.TaskID) {
		return nil, false
	}
	// Only the outer story/battle wait can accumulate evidence for a hold.
	// An action's nested retry check must never authorize itself from motion.
	if arg.CustomRecognitionName == "EpisodeVideoMotion" {
		s.mu.Lock()
		phase := s.observations[arg.TaskID].phase
		s.mu.Unlock()
		if phase != "EpisodeStoryReturn" && phase != "EpisodeWaitBattleResult" {
			return nil, false
		}
	}
	frame, ok := arg.Img.(*image.RGBA)
	if !ok || frame == nil || frame.Rect.Empty() {
		s.reset(arg.TaskID)
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		s.reset(arg.TaskID)
		return nil, false
	}
	detail, err := ctx.RunRecognition("EpisodeMotionExcluded", frame)
	if err != nil || detail == nil {
		log.Warn().Err(err).Str("component", "EpisodeStoryMotion").Msg("failed to check story exclusions")
		s.reset(arg.TaskID)
		return nil, false
	}
	if detail.Hit || task.Stopping() {
		s.reset(arg.TaskID)
		return nil, false
	}
	if !s.observe(arg.TaskID, frame) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}

// A normal match can bypass the motion recognizer entirely. Keep the sample
// only across ordinary candidate misses, not a selection or cancellation.
func (s *storyMotion) OnNodeNextList(_ *maa.Context, status maa.EventStatus, detail maa.NodeNextListDetail) {
	if status == maa.EventStatusStarting && detail.TaskID > 0 {
		// Never carry changes across two different waits, even on re-entry.
		switch detail.Name {
		case "EpisodeStoryReturn", "EpisodeWaitBattleResult", "__EpisodeAwaitStart", "__EpisodeWaitExpired", "__EpisodeWaitStory":
			s.mu.Lock()
			if s.observations[detail.TaskID].phase != detail.Name {
				s.observations[detail.TaskID] = storyObservation{phase: detail.Name}
			}
			s.mu.Unlock()
		default:
			s.reset(detail.TaskID)
		}
	}
	if status == maa.EventStatusSucceeded || status == maa.EventStatusCancelled ||
		(status == maa.EventStatusFailed && detail.Reason != "no_candidate_selected") {
		s.reset(detail.TaskID)
	}
}

func (s *storyMotion) OnTaskerTask(_ *maa.Tasker, _ maa.EventStatus, detail maa.TaskerTaskDetail) {
	s.reset(detail.TaskID)
}

func (*storyMotion) OnNodePipelineNode(*maa.Context, maa.EventStatus, maa.NodePipelineNodeDetail) {}

// E7MSkipEmptyNodeEvents 仅允许构建适配跳过下方三个空回调。增加处理逻辑时移除此声明。
func (*storyMotion) E7MSkipEmptyNodeEvents() {}

func (*storyMotion) OnNodeRecognitionNode(*maa.Context, maa.EventStatus, maa.NodeRecognitionNodeDetail) {
}
func (*storyMotion) OnNodeActionNode(*maa.Context, maa.EventStatus, maa.NodeActionNodeDetail) {}
func (*storyMotion) OnNodeRecognition(*maa.Context, maa.EventStatus, maa.NodeRecognitionDetail) {
}
func (*storyMotion) OnNodeAction(*maa.Context, maa.EventStatus, maa.NodeActionDetail) {}
