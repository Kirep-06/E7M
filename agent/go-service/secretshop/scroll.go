package secretshop

import (
	"image"

	"e7m/agent/go-service/daily"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type shopScroll struct{ remember bool }
type shelfSample struct {
	coins          [4]maa.Rect
	prices, titles [4][]byte
	rows           []byte
}

func sameShelf(a, b shelfSample) bool {
	if len(a.rows) != len(b.rows) {
		return false
	}
	if len(a.rows) > 0 {
		mid := len(a.rows) / 2
		if !similar(a.rows[:mid], b.rows[:mid], 80) || !similar(a.rows[mid:], b.rows[mid:], 80) {
			return false
		}
	}
	for i, x := range a.coins {
		if !recogtarget.WithinDrift(recogtarget.RiskNormal, x, b.coins[i]) ||
			!similar(a.prices[i], b.prices[i], 96) || !similar(a.titles[i], b.titles[i], 80) {
			return false
		}
	}
	return true
}

// 用货架四行实际价格锚定位滚动列，补滑时顶部原第 3、4 行须仍在视野内且相邻。
func readShelf(ctx *maa.Context, img image.Image, name string) (shelfSample, maa.Rect, bool) {
	var s shelfSample
	var empty maa.Rect
	a, b := image.Pt(990, 591), image.Pt(990, 371)
	if name == "__SecretShopAlign" || name == "__SecretShopShowRed" {
		a, b = image.Pt(990, 151), image.Pt(990, 591)
	}
	if img == nil || !image.Rect(690, 90, 1068, 710).In(img.Bounds()) || !daily.SwipeMatches(ctx, name, a, b) {
		return s, empty, false
	}
	page, err := ctx.RunRecognition(name+"Source", img)
	if err != nil || page == nil || !page.Hit {
		return s, empty, false
	}
	d, err := ctx.RunRecognition("__SecretShopScrollCoins", img)
	if err != nil || d == nil || !d.Hit || d.Results == nil || len(d.Results.Filtered) < 4 || len(d.Results.Filtered) > 5 {
		return s, empty, false
	}
	// 顶部还可见第 5 行的一部分。仅核覆盖手势的四个完整行。
	for i, r := range d.Results.Filtered[:4] {
		if r == nil {
			return s, empty, false
		}
		coin, ok := r.AsTemplateMatch()
		if !ok || coin == nil {
			return s, empty, false
		}
		s.coins[i] = coin.Box
		y := coin.Box[1]
		if i > 0 && (coin.Box[0] != s.coins[0][0] || y != s.coins[0][1]+145*i) {
			return s, empty, false
		}
		s.prices[i] = ink(img, image.Rect(1122, y, 1234, y+30))
		s.titles[i] = title(img, y)
		if s.prices[i] == nil || s.titles[i] == nil {
			return s, empty, false
		}
	}
	first := s.coins[0]
	// 第一个和最后一个价格须覆盖原顶部到底部的布局范围，手势在标题列与购买列之间。
	if first[1] < 92 || first[1] >= 201 || s.coins[3][1] < 527 || s.coins[3][1] >= 708 {
		return s, empty, false
	}
	switch name {
	case "__SecretShopAlign":
		top, e := ctx.RunRecognition("__SecretShopTop", img)
		if e != nil || top == nil || top.Hit {
			return s, empty, false
		}
	case "__SecretShopSlide":
		third, fourth := title(img, 385), title(img, 530)
		if third == nil || fourth == nil {
			return s, empty, false
		}
		s.rows = append(third, fourth...)
	case "__SecretShopShowRed":
		if !overlap(ctx, img, first[1]) {
			return s, empty, false
		}
	case "__SecretShopRetrySlide", "__SecretShopLastSlide":
		bottom, e := ctx.RunRecognition("__SecretShopBottomLayout", img)
		if e != nil || bottom == nil || (bottom.Hit && overlap(ctx, img, first[1])) || (!overlap(ctx, img, s.coins[1][1]) && !overlap(ctx, img, s.coins[2][1])) {
			return s, empty, false
		}
	default:
		return s, empty, false
	}
	return s, first, true
}

func (s *shopScroll) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || s.remember != (arg.CurrentTaskName == "__SecretShopSlide") {
		return nil, false
	}
	prior, err := ctx.GetNodeJSON("__SecretShopRows")
	if err != nil {
		return nil, false
	}
	sample, box, ok := recogtarget.Verify(ctx, arg, recogtarget.RiskNormal, func(img image.Image) (shelfSample, maa.Rect, bool) {
		return readShelf(ctx, img, arg.CurrentTaskName)
	}, sameShelf)
	if !ok {
		return nil, false
	}
	current, err := ctx.GetNodeJSON("__SecretShopRows")
	task := ctx.GetTasker()
	if err != nil || current != prior || task == nil || task.Stopping() {
		return nil, false
	}
	if s.remember {
		if len(sample.rows) == 0 {
			return nil, false
		}
		if err := ctx.OverridePipeline(map[string]any{"__SecretShopRows": map[string]any{"attach": map[string]any{"rows": sample.rows}}}); err != nil {
			log.Error().Err(err).Msg("保存秘密商店重叠行失败")
			return nil, false
		}
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}

type sameBottom struct{}

// 固定点击仅在原更新按钮文字区域内有效。价签和整页布局由外层同时核对。
func (*sameBottom) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil {
		return nil, false
	}
	node, err := ctx.GetNode("__SecretShopOpenRefresh")
	if err != nil || node == nil || node.Action == nil {
		return nil, false
	}
	p, ok := node.Action.Param.(*maa.ClickParam)
	if !ok || p == nil || p.TargetOffset != (maa.Rect{}) {
		return nil, false
	}
	target, err := p.Target.AsRect()
	if err != nil || target != (maa.Rect{232, 650, 67, 19}) {
		return nil, false
	}
	label, err := ctx.RunRecognition("__SecretShopUpdateText", arg.Img)
	if err != nil || label == nil || !label.Hit {
		return nil, false
	}
	b := label.Box
	if !image.Rect(232, 650, 299, 669).In(image.Rect(b[0], b[1], b[0]+b[2], b[1]+b[3])) {
		return nil, false
	}
	// 外层已核实本帧四行和刷新价签。只取同一首行锚点，复核翻页前后的重叠商品。
	first, err := ctx.RunRecognition("__SecretShopBottomFirstCoin", arg.Img)
	if err != nil || first == nil || !first.Hit || !overlap(ctx, arg.Img, first.Box[1]) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: b}, true
}
