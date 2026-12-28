package recogtarget

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Verify 在原识别轮内以当前图和一次新截图复核同一操作。
// read 须只读，逐帧确认页面、意图、可用性、无遮挡和业务条件，返回样本及真实目标框。
// same 核对业务身份和状态。复核通过后，调用方才可用末样检查版本并提交一次。
func Verify[T any](ctx *maa.Context, arg *maa.CustomRecognitionArg, risk Risk,
	read func(image.Image) (T, maa.Rect, bool), same func(T, T) bool,
) (T, maa.Rect, bool) {
	return VerifySeries(ctx, arg, risk, read, same, func() image.Image {
		return FreshImage(ctx.GetTasker())
	})
}

// FreshImage 仅返回本次成功复拍的图。失败或停止时禁止回退到控制器旧缓存。
func FreshImage(task *maa.Tasker) image.Image {
	if task == nil || task.Stopping() {
		return nil
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return nil
	}
	job, err := ctrl.PostScreencap()
	if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
		return nil
	}
	img, err := ctrl.CacheImage()
	if err != nil {
		return nil
	}
	return img
}

// VerifySeries 供已有多拍时序的业务使用。每个 next 按原节拍取一张新图，
// 不得退回缓存或跨轮拼帧。失效即撤销本次候选，不在此处重开业务等待。
func VerifySeries[T any](ctx *maa.Context, arg *maa.CustomRecognitionArg, risk Risk,
	read func(image.Image) (T, maa.Rect, bool), same func(T, T) bool, next ...func() image.Image,
) (T, maa.Rect, bool) {
	var zero T
	if ctx == nil || arg == nil {
		return zero, maa.Rect{}, false
	}
	task := ctx.GetTasker()
	if task == nil {
		return zero, maa.Rect{}, false
	}
	if len(next) == 0 {
		return zero, maa.Rect{}, false
	}
	// 只在开始复拍时撤销首图。首图未命中时后续候选仍可正常识别。
	captures := append([]func() image.Image(nil), next...)
	captures[0] = GuardCapture(ctx, arg, next[0])
	if captures[0] == nil {
		return zero, maa.Rect{}, false
	}
	return verifySeries(arg.Img, risk, read, same, task.Stopping, captures...)
}

// GuardCapture 让已有独立复拍判据与 VerifySeries 使用同一轮次。
// 仅在真正取新图前消费本轮，外层首图未中不妨碍下一候选。
func GuardCapture(ctx *maa.Context, arg *maa.CustomRecognitionArg, first func() image.Image) func() image.Image {
	if ctx == nil || arg == nil || first == nil {
		return nil
	}
	take := reserveRound(ctx, arg)
	if take == nil {
		return nil
	}
	return func() image.Image {
		if !take() {
			return nil
		}
		return first()
	}
}

// reserveRound 记录原列表身份。开始复拍时检查同一轮仍有效，并且只允许消费一次。
func reserveRound(ctx *maa.Context, arg *maa.CustomRecognitionArg) func() bool {
	r := Rounds.current(arg.TaskID)
	if r == nil || !r.contains(ctx, arg.CurrentTaskName) {
		return nil
	}
	return func() bool { return Rounds.consume(arg.TaskID, r) }
}

func verifySeries[T any](img image.Image, risk Risk,
	read func(image.Image) (T, maa.Rect, bool), same func(T, T) bool, stopping func() bool, next ...func() image.Image,
) (T, maa.Rect, bool) {
	var zero, first, last T
	var box maa.Rect
	bounds := image.Rect(0, 0, 1280, 720)
	if len(next) == 0 || read == nil || same == nil || img == nil || img.Bounds() != bounds || stopping() {
		return zero, maa.Rect{}, false
	}
	first, box, ok := read(img)
	if !ok || stopping() || !validBox(risk, box) {
		return zero, maa.Rect{}, false
	}
	boxes := make([]maa.Rect, 1, len(next)+1)
	boxes[0] = box
	for _, fresh := range next {
		if fresh == nil || stopping() {
			return zero, maa.Rect{}, false
		}
		img = fresh()
		if img == nil || img.Bounds() != bounds || stopping() {
			return zero, maa.Rect{}, false
		}
		last, box, ok = read(img)
		boxes = append(boxes, box)
		if !ok || stopping() || !WithinDrift(risk, boxes...) || Moving(boxes) || !same(first, last) || stopping() {
			return zero, maa.Rect{}, false
		}
	}
	return last, box, true
}

// Moving 同一轴连续两次朝同方向移动，即使总距离很短也不视为已经停稳。
func Moving(boxes []maa.Rect) bool {
	n := len(boxes)
	if n < 3 {
		return false
	}
	for axis := 0; axis < 2; axis++ {
		a, b, c := boxes[n-3][axis], boxes[n-2][axis], boxes[n-1][axis]
		if a < b && b < c || a > b && b > c {
			return true
		}
	}
	return false
}
