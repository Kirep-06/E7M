package repeataction

import (
	"image"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 主体上沿和四个内容分区排除顶栏、箭头、底栏和边角。只有各区都稳定且各区均换过结构，
// 才允许在没有不同页标的情况下重新计次。亮度和局部动画不应产生新额度。
type pageBody [][]byte

func sampleBody(img image.Image) pageBody {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil
	}
	body := pageBody{recogtarget.LumaGrid(img, maa.Rect{338, 83, 134, 48})}
	for _, y := range []int{140, 370} {
		for _, x := range []int{320, 760} {
			body = append(body, recogtarget.LumaGrid(img, maa.Rect{x, y, 440, 230}))
		}
	}
	return body
}
func (a pageBody) matches(b pageBody, same bool) bool {
	if len(a) != 5 || len(b) != 5 {
		return false
	}
	for i, v := range a {
		if len(v) != 288 || len(b[i]) != 288 || !recogtarget.Similar(v, v) || !recogtarget.Similar(b[i], b[i]) || recogtarget.Similar(v, b[i]) != same {
			return false
		}
	}
	return true
}
func (a pageBody) stable(b pageBody) bool  { return a.matches(b, true) }
func (a pageBody) changed(b pageBody) bool { return a.matches(b, false) }
func (u *inputUsage) enterPage(layer string, body pageBody) {
	if u.Body.changed(body) {
		clear(u.Sent)
		u.Pending = nil
		u.Layer = ""
	}
	u.enterLayer(layer)
	if body != nil {
		u.Body = body
	}
}
