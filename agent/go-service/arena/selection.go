package arena

import (
	"strings"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

var ranks = [...]string{"First", "Second", "Third"}

// 复用底部挑战文字中心。偏移源自 epic7-automation arena.py 的 _OPPONENT_OFFSETS。
// 1280×720 实测锚点 (641,661)，三行落点 (501,235)、(501,362)、(501,490)。
func (o *opponents) pick(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if a.Img == nil {
		return nil, false
	}
	locked, err := ctx.GetAnchor("ArenaSelectedRow")
	if err != nil {
		return nil, false
	}
	for i, rank := range ranks {
		if a.CurrentTaskName != "__ArenaAim"+rank {
			continue
		}
		// 原行仍可用时优先沿用。重入后原行失效，按列表顺序重新选人。
		if locked != "__ArenaPvpList" && locked != "__Arena"+rank {
			old, err := ctx.RunRecognition("__ArenaCan"+strings.TrimPrefix(locked, "__Arena"), a.Img)
			if err != nil || old == nil || old.Hit {
				return nil, false
			}
		}
		d, err := ctx.RunRecognition("__ArenaCan"+rank, a.Img)
		if err != nil || d == nil || !d.Hit || len(d.CombinedResult) != 3 || d.CombinedResult[2] == nil || d.CombinedResult[2].Name != "__ArenaListAnchor" {
			return nil, false
		}
		anchor := d.CombinedResult[2].Box
		x := anchor[0] + anchor[2]/2 - 140
		y := anchor[1] + anchor[3]/2 - [3]int{426, 299, 171}[i]
		// 落点必须在该行的名称/积分区域，不能随错误锚点偏移到相邻控件。
		if x < 400 || x >= 547 || y < 179+128*i || y >= 269+128*i {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: maa.Rect{x, y, 1, 1}}, true
	}
	return nil, false
}
