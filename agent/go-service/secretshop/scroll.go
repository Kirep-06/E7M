package secretshop

import (
	"encoding/json"
	"fmt"
	"image"
	"strings"

	"e7m/agent/go-service/daily"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type shopScroll struct{ remember bool }
type shelfSample struct {
	Coins          [4]maa.Rect
	Prices, Titles [4][]byte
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
	for i, x := range a.Coins {
		if !recogtarget.WithinDrift(recogtarget.RiskNormal, x, b.Coins[i]) ||
			!similar(a.Prices[i], b.Prices[i], 96) || !similar(a.Titles[i], b.Titles[i], 80) {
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
		s.Coins[i] = coin.Box
		y := coin.Box[1]
		if i > 0 && (coin.Box[0] != s.Coins[0][0] || y != s.Coins[0][1]+145*i) {
			return s, empty, false
		}
		s.Prices[i] = ink(img, image.Rect(1122, y, 1234, y+30))
		s.Titles[i] = title(img, y)
		if s.Prices[i] == nil || s.Titles[i] == nil {
			return s, empty, false
		}
	}
	first := s.Coins[0]
	// 第一个和最后一个价格须覆盖原顶部到底部的布局范围，手势在标题列与购买列之间。
	if first[1] < 92 || first[1] >= 201 || s.Coins[3][1] < 527 || s.Coins[3][1] >= 708 {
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
		if e != nil || bottom == nil || (bottom.Hit && overlap(ctx, img, first[1])) || (!overlap(ctx, img, s.Coins[1][1]) && !overlap(ctx, img, s.Coins[2][1])) {
			return s, empty, false
		}
	default:
		return s, empty, false
	}
	return s, first, true
}

// 首滑与两次补滑共用三次额度。日切重入仍读原次数，仅已验证到底后由 Pipeline 清除。
func canSlide(ctx interface{ GetHitCount(string) (uint64, error) }) bool {
	var total uint64
	for _, name := range []string{"__SecretShopSlide", "__SecretShopRetrySlide", "__SecretShopLastSlide"} {
		hits, err := ctx.GetHitCount(name)
		if err != nil || hits >= 3-total {
			return false
		}
		total += hits
	}
	return true
}

func (s *shopScroll) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || s.remember != (arg.CurrentTaskName == "__SecretShopSlide") {
		return nil, false
	}
	// 两个回顶手势只在原四行没有滚动时补滑。轮询只读当前帧，不另取截图或更新基准。
	if name, retry := strings.CutSuffix(arg.CurrentTaskName, "Retry"); retry && (name == "__SecretShopAlign" || name == "__SecretShopShowRed") {
		raw, err := ctx.GetNodeJSON(name)
		var original struct{ Attach struct{ Shelf shelfSample } }
		if err != nil || json.Unmarshal([]byte(raw), &original) != nil {
			return nil, false
		}
		sample, box, ok := readShelf(ctx, arg.Img, name)
		if !ok || !sameShelf(original.Attach.Shelf, sample) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: box}, true
	}
	if strings.HasSuffix(arg.CurrentTaskName, "Slide") && !canSlide(ctx) {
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
	if arg.CurrentTaskName == "__SecretShopAlign" || arg.CurrentTaskName == "__SecretShopShowRed" {
		if err := ctx.OverridePipeline(map[string]any{arg.CurrentTaskName: map[string]any{"attach": map[string]any{"shelf": sample}}}); err != nil {
			return nil, false
		}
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

type offerRow struct{}

// 取同行价签、图标和可购标记推导出的按钮框。两屏重叠两行，按实际货架行号绑定原商品。
func (*offerRow) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil {
		return nil, false
	}
	for i, page := range []string{"__SecretShopTop", "__SecretShopBottomLayout"} {
		d, err := ctx.RunRecognition(page, arg.Img)
		if err != nil || d == nil {
			return nil, false
		}
		if !d.Hit {
			continue
		}
		row, ok := shelfRow(d.Box, arg.Roi, i*2)
		if !ok {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: arg.Roi, Detail: fmt.Sprintf(`{"InputIdentity":"row-%d"}`, row)}, true
	}
	return nil, false
}

func shelfRow(first, button maa.Rect, offset int) (int, bool) {
	const spacing = 145
	y := button[1] - first[1]
	if y < 0 || y >= 4*spacing || button[3] <= 0 || y%spacing+button[3] > spacing {
		return 0, false
	}
	return offset + y/spacing, true
}
