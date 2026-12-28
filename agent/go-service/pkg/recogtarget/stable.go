package recogtarget

import (
	"bytes"
	"image"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// WaitListStable 消费当前候选轮次。后续目标必须由下一轮重新识别。
func WaitListStable(ctx *maa.Context, arg *maa.CustomRecognitionArg, box maa.Rect, p *maa.WaitFreezesParam) bool {
	if ctx == nil || arg == nil {
		return false
	}
	take := reserveRound(ctx, arg)
	return take != nil && take() && WaitStable(ctx, arg.Img, box, p)
}

// WaitStable 仅在原配置恰好只需比较两帧时复用当前识别帧。
// 区域非逐字节一致时仍由框架按原阈值判断，不能复用等稳帧授权点击。
func WaitStable(ctx *maa.Context, first image.Image, box maa.Rect, p *maa.WaitFreezesParam) bool {
	task := ctx.GetTasker()
	if task == nil || task.Stopping() || p == nil || p.Time <= 0 {
		return false
	}
	roi, err := p.Target.AsRect()
	img, ok := first.(*image.RGBA)
	if err != nil || !ok || p.TargetOffset != (maa.Rect{}) || p.Time != p.RateLimit || (p.Method != 0 && p.Method != 5) {
		return ctx.WaitFreezes(0, &box, p) == nil && !task.Stopping()
	}
	region := image.Rect(roi[0], roi[1], roi[0]+roi[2], roi[1]+roi[3])
	if roi[2] <= 0 || roi[3] <= 0 || !region.In(img.Bounds()) {
		return false
	}
	params := *p
	if params.Timeout == 0 {
		params.Timeout = 20 * time.Second
	}
	start := time.Now()
	if params.Timeout <= p.Time {
		return ctx.WaitFreezes(0, &box, p) == nil && !task.Stopping()
	}
	for remaining := p.Time; remaining > 0; remaining = p.Time - time.Since(start) {
		time.Sleep(min(remaining, 50*time.Millisecond))
		if task.Stopping() {
			return false
		}
	}
	next, ok := FreshImage(task).(*image.RGBA)
	if !ok || next.Bounds() != img.Bounds() || task.Stopping() {
		return false
	}
	same := sameRegion(img, next, region)
	params.Timeout -= time.Since(start)
	if params.Timeout < time.Millisecond {
		return false
	}
	return same || (ctx.WaitFreezes(0, &box, &params) == nil && !task.Stopping())
}

func sameRegion(a, b *image.RGBA, r image.Rectangle) bool {
	if r.Empty() || !r.In(a.Bounds()) || !r.In(b.Bounds()) {
		return false
	}
	width := 4 * r.Dx()
	for y := r.Min.Y; y < r.Max.Y; y++ {
		i, j := a.PixOffset(r.Min.X, y), b.PixOffset(r.Min.X, y)
		if !bytes.Equal(a.Pix[i:i+width], b.Pix[j:j+width]) {
			return false
		}
	}
	return true
}
