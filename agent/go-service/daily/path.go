package daily

import (
	"encoding/json"
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// SwipeMatches 校验实际动作仍在本业务核实过的直线路径上。
// 控件、可滚区域与内容由调用者逐帧另核，常量只限定方向和允许的轨迹。
func SwipeMatches(ctx *maa.Context, name string, from, to image.Point) bool {
	n, err := ctx.GetNode(name)
	if err != nil || n == nil || n.Action == nil {
		return false
	}
	p, ok := n.Action.Param.(*maa.SwipeParam)
	if custom, wrapped := n.Action.Param.(*maa.CustomActionParam); wrapped && custom != nil && custom.CustomAction == "RepeatUntilFoundAction" {
		raw, err := json.Marshal(custom.CustomActionParam)
		var action struct {
			Action string          `json:"action"`
			Param  *maa.SwipeParam `json:"action_param"`
		}
		if err != nil || json.Unmarshal(raw, &action) != nil || action.Action != "Swipe" {
			return false
		}
		p, ok = action.Param, true
	}
	if !ok || p == nil || len(p.End) != 1 || p.BeginOffset != (maa.Rect{}) || len(p.EndOffset) > 1 || len(p.EndOffset) == 1 && p.EndOffset[0] != (maa.Rect{}) {
		return false
	}
	a, e1 := p.Begin.AsRect()
	b, e2 := p.End[0].AsRect()
	return e1 == nil && e2 == nil && a == (maa.Rect{from.X, from.Y, 1, 1}) && b == (maa.Rect{to.X, to.Y, 1, 1})
}
