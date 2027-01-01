package episode

import (
	"encoding/hex"
	"image"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Only compare the three icon cores. Labels, chapter arrows and the moving
// background do not identify a row. A repeated pattern earns no new slides.
func iconBand(img image.Image) string {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return ""
	}
	var pattern [24]byte
	for i, y := range [...]int{132, 232, 332} {
		// The focused icon is white. The neighbours are dimmed.
		cutoff := uint32(120 * 257)
		if i == 1 {
			cutoff = 220 * 257
		}
		for j := 0; j < 32; j += 4 {
			for k := 0; k < 32; k += 4 {
				count := 0
				for py := y - 16 + j; py < y-12+j; py++ {
					for px := 38 + k; px < 42+k; px++ {
						r, g, b, _ := img.At(px, py).RGBA()
						if min(r, g, b) > cutoff {
							count++
						}
					}
				}
				if count >= 8 {
					pattern[8*i+j/4] |= 1 << (k / 4)
				}
			}
		}
	}
	if [8]byte(pattern[8:16]) == ([8]byte{}) {
		return ""
	}
	return hex.EncodeToString(pattern[:])
}

const (
	fightStage = "EpisodePrepare"
	storyStage = "EpisodeReadStory"
)

type receipts struct {
	Wins, Stories, Reentries uint64
}

func readReceipts(ctx *maa.Context) (receipts, bool) {
	wins, e1 := ctx.GetHitCount("EpisodeVictoryConfirmed")
	gold, e4 := ctx.GetHitCount("EpisodeDismissGold")
	stories, e2 := ctx.GetHitCount("EpisodeStoryObserved")
	reentries, e3 := ctx.GetHitCount("__EpisodeReconcile")
	return receipts{wins + gold, stories, reentries}, e1 == nil && e2 == nil && e3 == nil && e4 == nil
}

func (s progress) canFinish(current receipts) bool {
	switch s.Kind {
	case fightStage:
		return s.Submission.Node != "" && current.Wins > s.Before.Wins
	case storyStage:
		// A normal story needs no reward. A forced date return does not
		// establish that the interrupted video ended.
		return current.Stories > s.Before.Stories && current.Reentries == s.Before.Reentries
	}
	return false
}

// Run on the actual EpisodeAdvanced candidate, not an inline Custom child:
// GuardCapture must find this node in the parent list. A pending request with
// no successor still needs the original frame for the date recovery guard.
func (s progress) stableReturn(ctx *maa.Context, a *maa.CustomRecognitionArg) (maa.Rect, bool) {
	task := ctx.GetTasker()
	if task == nil || task.Stopping() || !recogtarget.RoundAvailable(a.TaskID) {
		return maa.Rect{}, false
	}
	page := func(img image.Image) (maa.Rect, bool) {
		d, err := ctx.RunRecognition("EpisodeProgressRow", img)
		if err != nil || d == nil || !d.Hit || d.Name != "EpisodeProgressRow" {
			return maa.Rect{}, false
		}
		return d.Box, true
	}
	if _, ok := page(a.Img); !ok {
		return maa.Rect{}, false
	}
	current, ok := readReceipts(ctx)
	if !ok || !s.canFinish(current) || task.Stopping() {
		return maa.Rect{}, false
	}
	capture := recogtarget.GuardCapture(ctx, a, func() image.Image {
		ctrl := task.GetController()
		if ctrl == nil || task.Stopping() {
			return nil
		}
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			return nil
		}
		next, err := ctrl.CacheImageInto(nil)
		if err != nil {
			return nil
		}
		return next
	})
	if capture == nil {
		return maa.Rect{}, false
	}
	next := capture()
	if next == nil || task.Stopping() {
		return maa.Rect{}, false
	}
	return page(next)
}
