package secretshop

import (
	"encoding/json"
	"image"
	"math/bits"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type rememberRows struct{}
type stableShelf struct{ bottom bool }

var _ maa.CustomRecognitionRunner = &rememberRows{}
var _ maa.CustomRecognitionRunner = &stableShelf{}

// 沿用 E7M 6fcb737f2 shop_run.go 的亮字轮廓与 Dice 相似度。
// 按各自峰值归一化，售罄变暗仍能比较。空白与遮罩不能作为相同商品。
func ink(img image.Image, r image.Rectangle) []byte {
	if img == nil || !r.In(img.Bounds()) {
		return nil
	}
	rgba, _ := img.(*image.RGBA)
	green := func(x, y int) int {
		if rgba != nil {
			return int(rgba.RGBAAt(x, y).G)
		}
		_, g, _, _ := img.At(x, y).RGBA()
		return int(g >> 8)
	}
	peak := 0
	for y := r.Min.Y; y < r.Max.Y; y++ {
		for x := r.Min.X; x < r.Max.X; x++ {
			peak = max(peak, green(x, y))
		}
	}
	if peak < 65 {
		return nil
	}
	mask := make([]byte, (r.Dx()*r.Dy()+7)/8)
	n, count := 0, 0
	for y := r.Min.Y; y < r.Max.Y; y++ {
		for x := r.Min.X; x < r.Max.X; x++ {
			if green(x, y)*10 >= peak*7 {
				mask[n/8] |= 1 << (n % 8)
				count++
			}
			n++
		}
	}
	if count < 18 {
		return nil
	}
	return mask
}

func similar(a, b []byte, percent int) bool {
	if len(a) == 0 || len(a) != len(b) {
		return false
	}
	total, both := 0, 0
	for i, v := range a {
		total += bits.OnesCount8(v) + bits.OnesCount8(b[i])
		both += bits.OnesCount8(v & b[i])
	}
	return total > 0 && 200*both >= percent*total
}

func title(img image.Image, y int) []byte {
	return ink(img, image.Rect(690, y+28, 985, y+58))
}

// 只在首次上滑前覆盖任务内的两行轮廓。补滑不能把半屏当作新的顶部。
func (*rememberRows) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	a, b := title(arg.Img, 385), title(arg.Img, 530)
	if a == nil || b == nil {
		return nil, false
	}
	rows := append(a, b...)
	if err := ctx.OverridePipeline(map[string]any{"__SecretShopRows": map[string]any{"attach": map[string]any{"rows": rows}}}); err != nil {
		log.Error().Err(err).Msg("保存秘密商店重叠行失败")
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}

func overlap(ctx *maa.Context, img image.Image, first int) bool {
	data, err := ctx.GetNodeJSON("__SecretShopRows")
	if err != nil {
		log.Error().Err(err).Msg("读取秘密商店重叠行失败")
		return false
	}
	var node struct{ Attach struct{ Rows []byte } }
	if err := json.Unmarshal([]byte(data), &node); err != nil {
		log.Error().Err(err).Msg("解析秘密商店重叠行失败")
		return false
	}
	rows := node.Attach.Rows
	mid := len(rows) / 2
	return similar(rows[:mid], title(img, first), 80) && similar(rows[mid:], title(img, first+145), 80)
}

// Pipeline 已在第一帧核实完整布局。只再取一帧，失败时不读取旧缓存。
// 顶部只判价格稳定，底部另核对原第 3、4 行，避免短滑漏掉第 6 行。
func (s *stableShelf) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil || arg.Img == nil {
		return nil, false
	}
	t := ctx.GetTasker()
	if t == nil || t.Stopping() {
		return nil, false
	}
	ctrl := t.GetController()
	if ctrl == nil {
		return nil, false
	}
	logger := log.With().Int64("task_id", arg.TaskID).Str("component", arg.CustomRecognitionName).Logger()
	job, err := ctrl.PostScreencap()
	if err != nil || job == nil || !job.Wait().Success() || t.Stopping() {
		logger.Debug().Err(err).Msg("货架复核截图未完成")
		return nil, false
	}
	img, err := ctrl.CacheImage()
	if err != nil || img == nil {
		logger.Debug().Err(err).Msg("货架复核截图不可用")
		return nil, false
	}
	layout := "__SecretShopTop"
	if s.bottom {
		layout = "__SecretShopBottomLayout"
	}
	d, err := ctx.RunRecognition(layout, img)
	if err != nil || d == nil || !d.Hit {
		logger.Debug().Err(err).Str("node", layout).Msg("货架复核布局未命中")
		return nil, false
	}
	first := int(d.Box[1])
	for i := 0; i < 4; i++ {
		y := first + i*145
		rect := image.Rect(1122, y, 1234, y+30)
		if !similar(ink(arg.Img, rect), ink(img, rect), 96) {
			logger.Debug().Int("row", i+1).Msg("货架价格区域尚未稳定")
			return nil, false
		}
	}
	if s.bottom && !overlap(ctx, img, first) {
		logger.Debug().Msg("货架底部重叠行未通过校验")
		return nil, false
	}
	logger.Debug().Str("node", layout).Msg("货架稳定性校验通过")
	// 货架判定到此已完成。两张原帧只供报告使用，读数缺失也返回原命中框。
	observeBalances(ctx, arg.TaskID, t, arg.Img, img)
	return &maa.CustomRecognitionResult{Box: d.Box}, true
}
