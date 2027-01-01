package secretshop

import (
	"encoding/json"
	"fmt"
	"image"
	"image/draw"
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
	if err != nil || page == nil || !page.Hit || page.Name != name+"Source" || page.Algorithm != "And" || len(page.CombinedResult) != 2 {
		return s, empty, false
	}
	// 页面与金币使用同一帧。组合子项没有独立 Hit，必须先核实父节点命中。
	d := page.CombinedResult[1]
	if d == nil || d.Name != "__SecretShopScrollCoins" || d.Algorithm != "TemplateMatch" || d.Results == nil || len(d.Results.Filtered) < 4 || len(d.Results.Filtered) > 5 {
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

// 首滑与两次补滑共用三次额度。仅在日切回厅或已验证到底后由 Pipeline 清除。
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
	sample, box, ok := readShelf(ctx, arg.Img, arg.CurrentTaskName)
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
	// 原图的两个 ROI 原样拼接，局部覆盖只用于本次识别。避免回传整张 1280×720。
	text, coin := image.Rect(180, 630, 353, 687), image.Rect(1068, 165, 1106, 201)
	if !text.In(arg.Img.Bounds()) || !coin.In(arg.Img.Bounds()) {
		return nil, false
	}
	x := text.Dx()
	sheet := image.NewRGBA(image.Rect(0, 0, x+coin.Dx(), text.Dy()))
	draw.Draw(sheet, image.Rect(0, 0, x, text.Dy()), arg.Img, text.Min, draw.Src)
	draw.Draw(sheet, image.Rect(x, 0, x+coin.Dx(), coin.Dy()), arg.Img, coin.Min, draw.Src)
	evidence, err := ctx.RunRecognition("__SecretShopUpdateEvidence", sheet, map[string]any{
		"__SecretShopUpdateText":      map[string]any{"roi": maa.Rect{0, 0, x, text.Dy()}},
		"__SecretShopBottomFirstCoin": map[string]any{"roi": maa.Rect{x, 0, coin.Dx(), coin.Dy()}},
	})
	if err != nil || evidence == nil || !evidence.Hit || evidence.Name != "__SecretShopUpdateEvidence" || evidence.Algorithm != "And" || len(evidence.CombinedResult) != 2 {
		return nil, false
	}
	label, first := evidence.CombinedResult[0], evidence.CombinedResult[1]
	if label == nil || first == nil || label.Name != "__SecretShopUpdateText" || first.Name != "__SecretShopBottomFirstCoin" || first.Box[2] <= 0 || first.Box[3] <= 0 {
		return nil, false
	}
	b, c := label.Box, first.Box
	if b[0] < 0 || b[1] < 0 || b[0]+b[2] > x || b[1]+b[3] > text.Dy() || c[0] < x || c[1] < 0 || c[0]+c[2] > x+coin.Dx() || c[1]+c[3] > coin.Dy() {
		return nil, false
	}
	b[0] += text.Min.X
	b[1] += text.Min.Y
	if !image.Rect(232, 650, 299, 669).In(image.Rect(b[0], b[1], b[0]+b[2], b[1]+b[3])) {
		return nil, false
	}
	// 外层已核实本帧四行和刷新价签。只取同一首行锚点，复核翻页前后的重叠商品。
	if !overlap(ctx, arg.Img, coin.Min.Y+c[1]) {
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
	// Or 按原顺序先查顶部再查底部。只使用本次命中的分支及其首行框。
	d, err := ctx.RunRecognition("__SecretShopOfferPage", arg.Img)
	if err != nil || d == nil || !d.Hit || d.Name != "__SecretShopOfferPage" || d.Algorithm != "Or" || len(d.CombinedResult) == 0 {
		return nil, false
	}
	page := d.CombinedResult[len(d.CombinedResult)-1]
	if page == nil || page.Algorithm != "And" || page.Box != d.Box || page.Box[2] <= 0 || page.Box[3] <= 0 {
		return nil, false
	}
	offset := 0
	switch page.Name {
	case "__SecretShopTop":
	case "__SecretShopBottomLayout":
		offset = 2
	default:
		return nil, false
	}
	row, ok := shelfRow(page.Box, arg.Roi, offset)
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi, Detail: fmt.Sprintf(`{"InputIdentity":"row-%d"}`, row)}, true
}

func shelfRow(first, button maa.Rect, offset int) (int, bool) {
	const spacing = 145
	y := button[1] - first[1]
	if y < 0 || y >= 4*spacing || button[3] <= 0 || y%spacing+button[3] > spacing {
		return 0, false
	}
	return offset + y/spacing, true
}
