package episode

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type storyMotion struct{}

var _ maa.CustomRecognitionRunner = &storyMotion{}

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

// Run requires four unknown frames with three consecutive changes.
// Keep the entire observation local so no candidate survives a task or a hold.
func (*storyMotion) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	frame, ok := arg.Img.(*image.RGBA)
	if !ok || frame == nil || frame.Rect.Empty() {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return nil, false
	}
	for sample := 0; ; sample++ {
		detail, err := ctx.RunRecognition("EpisodeMotionExcluded", frame)
		if err != nil || detail == nil {
			log.Warn().Err(err).Str("component", "EpisodeStoryMotion").Msg("failed to check story exclusions")
			return nil, false
		}
		if detail.Hit || task.Stopping() {
			return nil, false
		}
		if sample == 3 {
			return &maa.CustomRecognitionResult{Box: arg.Roi}, true
		}
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			return nil, false
		}
		next, err := ctrl.CacheImageInto(nil)
		if err != nil || next == nil || !changed(frame, next) {
			return nil, false
		}
		frame = next
	}
}
