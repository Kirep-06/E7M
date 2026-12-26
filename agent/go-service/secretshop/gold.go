package secretshop

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// CommonGoldAmount 的 And 在首项未命中时只返回 icon。数字失败或缺失详情均不补读。
func missedGoldIcon(d *maa.RecognitionDetail) bool {
	if d == nil || d.Hit || d.Name != "CommonGoldAmount" || d.Algorithm != "And" || len(d.CombinedResult) != 1 {
		return false
	}
	icon := d.CombinedResult[0]
	return icon != nil && icon.Name == "icon" && icon.Algorithm == "TemplateMatch" &&
		icon.Box == (maa.Rect{}) && icon.Results != nil && icon.Results.Best == nil && len(icon.Results.Filtered) == 0
}

// 参考 MaaEnd bd22e81 IMS/item/item_gold.json 的颜色定位。商店两个图标会随
// 数字长度移动，按本帧边界限定白字区域，数字仍由公共 CurrencyAmount 读取。
func (f *barFrame) colorGold(ctx *maa.Context, task *maa.Tasker) amount {
	run := func(rec *maa.Recognition) *maa.RecognitionDetail {
		if task.Stopping() {
			return nil
		}
		d, err := ctx.RunRecognitionDirect(rec.Type, rec.Param, f.img)
		if err != nil {
			log.Warn().Err(err).Str("recognition", string(rec.Type)).Msg("cannot locate shop gold")
			return nil
		}
		if d == nil || !d.Hit || d.Algorithm != string(rec.Type) {
			return nil
		}
		return d
	}
	gold := run(maa.RecColorMatch(maa.ColorMatchParam{
		ROI: maa.NewTargetRect(maa.Rect{620, 19, 260, 27}), Connected: true,
		Lower: [][]int{{160, 80, 0}}, Upper: [][]int{{255, 220, 105}}, Count: 140,
	}))
	if gold == nil || gold.Results == nil {
		return amount{}
	}
	sky := f.skyIcon
	if !f.skyChecked {
		icon := run(maa.RecTemplateMatch(maa.TemplateMatchParam{
			ROI:      maa.NewTargetRect(maa.Rect{300, 0, 800, 60}),
			Template: []string{"Common/Skystone.png"}, Threshold: []float64{0.86},
		}))
		if icon == nil {
			return amount{}
		}
		sky = icon.Box
	}
	// ColorMatch 默认从左到右排列，V2403A 同帧先返回 24×12 的装饰，
	// 再返回 27×26 的金币。只接受唯一满足尺寸和位置要求的连通域。
	var roi maa.Rect
	for _, result := range gold.Results.Filtered {
		if result == nil {
			return amount{}
		}
		hit, ok := result.AsColorMatch()
		if !ok || hit == nil || hit.Count < 140 {
			return amount{}
		}
		if candidate, valid := goldTextROI(hit.Box, sky); valid {
			if roi != (maa.Rect{}) {
				return amount{}
			}
			roi = candidate
		}
	}
	if roi == (maa.Rect{}) {
		return amount{}
	}
	d := run(maa.RecAnd(
		maa.Inline(maa.RecColorMatch(maa.ColorMatchParam{
			ROI: maa.NewTargetRect(roi), Count: 10,
			Lower: [][]int{{158, 158, 158}}, Upper: [][]int{{255, 255, 255}},
		}), "txt"),
		maa.Inline(maa.RecCustom(maa.CustomRecognitionParam{
			CustomRecognition: "CurrencyAmount", ROI: maa.NewTargetString("txt"),
			ROIOffset: maa.Rect{-2, -1, 5, 1},
		})),
	).SetBoxIndex(1))
	if d == nil || len(d.CombinedResult) != 2 || task.Stopping() {
		return amount{}
	}
	txt, digits := d.CombinedResult[0], d.CombinedResult[1]
	if txt == nil || txt.Algorithm != "ColorMatch" || txt.Name != "txt" ||
		digits == nil || digits.Algorithm != "Custom" || digits.Box != d.Box ||
		digits.Results == nil || digits.Results.Best == nil {
		return amount{}
	}
	value, ok := digits.Results.Best.AsCustom()
	if !ok || value == nil || value.Box != digits.Box || !wholeGold(f.img, roi, txt.Box, digits.Box) {
		return amount{}
	}
	return parseAmount(value.Detail)
}

func goldTextROI(gold, sky maa.Rect) (maa.Rect, bool) {
	if gold[2] < 22 || gold[2] > 30 || gold[3] < 22 || gold[3] > 30 ||
		gold[0] < 620 || gold[0]+gold[2] > 880 || gold[1] < 19 || gold[1]+gold[3] > 46 ||
		sky[2] <= 0 || sky[3] <= 0 || sky[0] < 300 || sky[0]+sky[2] > 1100 ||
		sky[1] < 0 || sky[1]+sky[3] > 60 {
		return maa.Rect{}, false
	}
	x := gold[0] + gold[2] + 2
	if sky[0]-x <= 8 {
		return maa.Rect{}, false
	}
	return maa.Rect{x, 25, sky[0] - x - 6, 17}, true
}

// 白字框和数字框必须覆盖同一串。仅靠间距仍可能把被截断的 63 读成 53。
func wholeGold(img image.Image, roi, text, digits maa.Rect) bool {
	left, right := roi[0], roi[0]+roi[2]
	x, end := digits[0], digits[0]+digits[2]
	dl, dr := x-text[0], end-(text[0]+text[2])
	if img == nil || !image.Rect(left, 25, right, 42).In(img.Bounds()) ||
		text[2] <= 0 || text[3] != 16 || text[1] != 26 || text[0] < left || text[0]+text[2] > right ||
		digits[2] <= 0 || digits[1] != 25 || digits[3] != 17 ||
		x-left < 1 || x-left > 5 || right-end < 8 || right-end > 19 ||
		dl < -2 || dl > 2 || dr < -2 || dr > 2 {
		return false
	}
	// 与 CurrencyAmount 相同的白色阈值。两侧有残留笔画说明可能丢了首尾数字。
	for _, gap := range [][2]int{{left, x}, {end, right}} {
		for i := gap[0]; i < gap[1]; i++ {
			for y := 25; y < 42; y++ {
				r, g, b, _ := img.At(i, y).RGBA()
				if min(r, g, b)>>8 > 135 {
					return false
				}
			}
		}
	}
	return true
}
