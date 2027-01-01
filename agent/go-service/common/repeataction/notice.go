package repeataction

import (
	"image"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const noticeSource = "__ScenePrivateNoticeReady"

// sceneNoticeStable 只在当前父级识别轮内复核，不预占点击次数，也不重新启动等待。
type sceneNoticeStable struct{}

func (*sceneNoticeStable) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	read := func(img image.Image) *maa.CustomRecognitionResult {
		d, err := ctx.RunRecognition(noticeSource, img)
		if err != nil || d == nil || d.Name != noticeSource {
			log.Error().Err(err).Msg("开放通知识别异常，拒绝输入")
			return nil
		}
		if !d.Hit {
			// 主线其他通知也使用“点击关闭”。正文只用于逐帧身份核对，不按标题穷举。
			const general = "__ScenePrivateGeneralNotice"
			d, err = ctx.RunRecognition(general, img)
			if err != nil || d == nil || d.Name != general || !d.Hit {
				return nil
			}
		}
		return &maa.CustomRecognitionResult{Box: d.Box, Detail: noticeID(d)}
	}
	fresh := recogtarget.GuardCapture(ctx, arg, func() image.Image { return recogtarget.FreshImage(task) })
	if fresh == nil {
		return nil, false
	}
	r, ok := checkNotice(arg.Img, read, fresh, task.Stopping)
	if !ok {
		return nil, false
	}
	// 父级会回跳重识别。仅相同正文等待原补点窗口，后续不同通知可直接分流。
	hits, err := ctx.GetHitCount(arg.CurrentTaskName)
	if err != nil {
		return nil, false
	}
	if hits > 0 {
		policy := inputPolicy{After: []string{}}
		u := policy.usage(ctx, arg.CurrentTaskName, defaultRepeatCount, false)
		if u == nil || (u.Sent[r.Detail] > 0 && (u.NoticeUntil[r.Detail] <= 0 || time.Now().UnixMilli() < u.NoticeUntil[r.Detail])) {
			return nil, false
		}
	}
	return r, true
}

func checkNotice(img image.Image, read func(image.Image) *maa.CustomRecognitionResult,
	fresh func() image.Image, stopping func() bool,
) (*maa.CustomRecognitionResult, bool) {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) || stopping() {
		return nil, false
	}
	bounds := img.Bounds()
	valid := func(r *maa.CustomRecognitionResult) bool {
		return r != nil && r.Detail != "" && inside(r.Box, bounds)
	}
	first := read(img)
	if !valid(first) || stopping() {
		return nil, false
	}
	next := fresh()
	if stopping() {
		return nil, false
	}
	if next == nil || next.Bounds() != bounds {
		log.Error().Msg("开放通知复拍失败或图像尺寸改变，拒绝输入")
		return nil, false
	}
	current := read(next)
	if !valid(current) || current.Detail != first.Detail ||
		!recogtarget.WithinDrift(recogtarget.RiskNormal, first.Box, current.Box) || stopping() {
		return nil, false
	}
	return current, true
}
