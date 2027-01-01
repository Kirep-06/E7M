package repeataction

import (
	"image"
	"strconv"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 主体上沿和四个内容分区排除顶栏、箭头、底栏和边角。只有各区都稳定且各区均换过结构，
// 才允许在没有不同页标的情况下重新计次。亮度和局部动画不应产生新额度。
type pageBody [][]byte

const (
	loginSignIn  = "__ScenePrivateLoginSignInConfirm"
	publicSignIn = "__ScenePrivateSignInConfirm"
)

// 登录和公共回厅跨重入共享同页次数。已识别标题优先，避免成就飘条改变签到页身份。
func signInPeer(name string) string {
	switch name {
	case loginSignIn:
		return publicSignIn
	case publicSignIn:
		return loginSignIn
	}
	return ""
}

type signInPage struct {
	Title string
	Body  pageBody
}

func readSignIn(ctx *maa.Context, img image.Image) signInPage {
	page := signInPage{Body: sampleBody(img)}
	if r, err := ctx.RunRecognition("InLoginSignIn", img); err == nil && r != nil && r.Hit && len(r.CombinedResult) > 0 {
		if title := r.CombinedResult[len(r.CombinedResult)-1]; title != nil {
			page.Title = title.Name
		}
	}
	return page
}

func (a signInPage) stable(b signInPage) bool {
	if a.Title != "" && b.Title != "" {
		return a.Title == b.Title
	}
	return a.Body.stable(b.Body)
}
func (a signInPage) changed(b signInPage) bool {
	if a.Title != "" && b.Title != "" {
		return a.Title != b.Title
	}
	return a.Body.changed(b.Body)
}

// 同一根任务可能重新看到旧签到。保留每页首次稳定的主体，按钮位移、局部动画
// 和暂时失认均不能开新额度。标题不明时仍要求所有分区都换过结构。
func (u *inputUsage) signInIdentity(body signInPage) string {
	if u == nil || !body.Body.stable(body.Body) || len(u.SignIns) != len(u.Sent) {
		return ""
	}
	for i, previous := range u.SignIns {
		if previous.stable(body) {
			return strconv.Itoa(i)
		}
		if !previous.changed(body) {
			return ""
		}
	}
	u.SignIns = append(u.SignIns, body)
	return strconv.Itoa(len(u.SignIns) - 1)
}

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
