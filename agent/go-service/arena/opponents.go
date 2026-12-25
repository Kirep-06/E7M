package arena

import (
	"encoding/json"
	"image"
	"math/bits"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type opponents struct{ compare bool }

var _ maa.CustomRecognitionRunner = &opponents{}

// 只比较玩家名的亮字轮廓。积分会变，英雄数量也不固定。
// 沿用 SecretShop 的任务内 attach 和 Dice 相似度，避免共享账号或任务状态。
type names [3][]byte

func readNames(img image.Image) (names, bool) {
	var rows names
	if img == nil || !image.Rect(394, 198, 553, 488).In(img.Bounds()) {
		return rows, false
	}
	for i := range rows {
		top := 198 + 128*i
		mask := make([]byte, (159*34+7)/8)
		n, count := 0, 0
		for y := top; y < top+34; y++ {
			for x := 394; x < 553; x++ {
				_, g, _, _ := img.At(x, y).RGBA()
				if g>>8 > 159 {
					mask[n/8] |= 1 << (n % 8)
					count++
				}
				n++
			}
		}
		if count < 18 {
			return rows, false
		}
		rows[i] = mask
	}
	return rows, true
}

func changed(before, after names) bool {
	different := 0
	for i, a := range before {
		b := after[i]
		if len(a) == 0 || len(a) != len(b) {
			return false
		}
		total, both := 0, 0
		for j, v := range a {
			total += bits.OnesCount8(v) + bits.OnesCount8(b[j])
			both += bits.OnesCount8(v & b[j])
		}
		if 200*both < 65*total {
			different++
		}
	}
	// 允许一位重复出现，单行闪光或变化不足以判定换组。
	return different >= 2
}

func (o *opponents) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	rows, ok := readNames(arg.Img)
	if !ok {
		return nil, false
	}
	const node = "__ArenaPvpList"
	if o.compare {
		data, err := ctx.GetNodeJSON(node)
		if err != nil {
			log.Error().Err(err).Msg("读取竞技场对手列表失败")
			return nil, false
		}
		var saved struct{ Attach struct{ Rows names } }
		if err = json.Unmarshal([]byte(data), &saved); err != nil {
			log.Error().Err(err).Msg("解析竞技场对手列表失败")
			return nil, false
		}
		if !changed(saved.Attach.Rows, rows) {
			return nil, false
		}
	} else if err := ctx.OverridePipeline(map[string]any{node: map[string]any{"attach": map[string]any{"rows": rows}}}); err != nil {
		log.Error().Err(err).Msg("保存竞技场对手列表失败")
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}
