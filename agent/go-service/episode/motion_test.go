package episode

import (
	"image"
	"image/color"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func motionFrame(value uint8) *image.RGBA {
	img := image.NewRGBA(image.Rect(0, 0, 1, 1))
	img.SetRGBA(0, 0, color.RGBA{R: value, G: value, B: value, A: 255})
	return img
}

func TestStoryMotionAcrossMissedRounds(t *testing.T) {
	s := &storyMotion{observations: make(map[int64]storyObservation)}
	const taskID = 1
	// The change from 20 to 21 is too small. 22 must then be compared to
	// 21, so the first run of three changes starts on the next frame.
	for i, value := range []uint8{0, 10, 20, 21, 22, 40, 60, 80, 100, 120, 140, 160} {
		want := i == 7 || i == 11
		if got := s.observe(taskID, motionFrame(value)); got != want {
			t.Fatalf("frame %d (%d): got %v, want %v", i, value, got, want)
		}
		if !want {
			s.OnNodeNextList(nil, maa.EventStatusFailed, maa.NodeNextListDetail{
				TaskID: taskID, ContextEventDetail: maa.ContextEventDetail{Reason: "no_candidate_selected"},
			})
		}
	}
}

func TestStoryMotionResetsOnInterruption(t *testing.T) {
	for name, interrupt := range map[string]func(*storyMotion, int64){
		"known page": func(s *storyMotion, taskID int64) {
			s.OnNodeNextList(nil, maa.EventStatusSucceeded, maa.NodeNextListDetail{TaskID: taskID})
		},
		"unexpected failure": func(s *storyMotion, taskID int64) {
			s.OnNodeNextList(nil, maa.EventStatusFailed, maa.NodeNextListDetail{
				TaskID: taskID, ContextEventDetail: maa.ContextEventDetail{Reason: "unexpected_failure"},
			})
		},
		"cancelled recognition": func(s *storyMotion, taskID int64) {
			s.OnNodeNextList(nil, maa.EventStatusCancelled, maa.NodeNextListDetail{TaskID: taskID})
		},
		"cancelled task": func(s *storyMotion, taskID int64) {
			s.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: taskID})
		},
	} {
		t.Run(name, func(t *testing.T) {
			s := &storyMotion{observations: make(map[int64]storyObservation)}
			for _, value := range []uint8{10, 20, 30} {
				if s.observe(1, motionFrame(value)) || s.observe(2, motionFrame(value)) {
					t.Fatal("matched before three changes")
				}
			}
			interrupt(s, 1)
			if s.observe(1, motionFrame(40)) {
				t.Fatal("matched across an interruption")
			}
			if !s.observe(2, motionFrame(40)) {
				t.Fatal("interruption reset a different task")
			}
		})
	}
}

func TestMotionWaitBoundaries(t *testing.T) {
	s := &storyMotion{observations: make(map[int64]storyObservation)}
	start := func(name string) {
		s.OnNodeNextList(nil, maa.EventStatusStarting, maa.NodeNextListDetail{TaskID: 1, Name: name})
	}
	for _, phase := range []string{"__EpisodeWaitStory", "EpisodeStoryReturn", "__EpisodeAwaitStart", "__EpisodeWaitExpired", "EpisodeWaitBattleResult"} {
		for i, value := range []uint8{2, 4, 6} {
			start(phase)
			if s.observe(1, motionFrame(value)) || s.observations[1].changes != i {
				t.Fatalf("%s inherited another phase or lost a sample at %d", phase, i)
			}
		}
	}
	start("EpisodeSettlement")
	if _, found := s.observations[1]; found {
		t.Fatal("settlement retained a dynamic hold candidate")
	}
}
