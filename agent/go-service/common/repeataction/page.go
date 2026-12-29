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

// 独立启动可能在标题前后分别走公共回厅和登录观察。只共享同页次数，
// 公共入口仍用原本的标题和按钮复核，其他任务不启用页面计次。
func signInPeer(ctx inputContext, name string) (string, error) {
	switch name {
	case loginSignIn:
		return publicSignIn, nil
	case publicSignIn:
		hits, err := ctx.GetHitCount("OpenGameToHome")
		if err != nil || hits == 0 {
			return "", err
		}
		return loginSignIn, nil
	}
	return "", nil
}

// 同一根任务可能重新看到旧签到。保留每页首次稳定的主体，按钮位移、局部动画
// 和暂时失认均不能开新额度。只有所有分区都换过结构才认作下一页。
func (u *inputUsage) signInIdentity(body pageBody) string {
	if u == nil || !body.stable(body) || len(u.SignIns) != len(u.Sent) {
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
