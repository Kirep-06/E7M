package recogtarget

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Risk 表示一次操作在 1280×720 识别图上允许的最大位置偏差。
// 调用方按实际操作显式选择，零值和未知档位都不接受。
type Risk int

const (
	RiskMap          Risk = 10
	RiskNormal       Risk = 5
	RiskSelection    Risk = 3
	RiskIrreversible Risk = 2
)

// WithinDrift 仅比较同一段独立观察从首帧到临发帧的所有实际目标框。
// 调用方另核业务身份、可操作性和稳定性，成功后只能使用最后一帧的原框。
func WithinDrift(risk Risk, boxes ...maa.Rect) bool {
	r := CheckPosition(risk, boxes...)
	return r.Reason == "" || r.Reason == "moving"
}

// Position 描述同一业务目标的几何证据，空原因表示通过。DX、DY 为全段极差。
type Position struct {
	Reason string
	DX, DY int
}

// CheckPosition 不决定对象身份、是否重新观察或是否可以输入。
func CheckPosition(risk Risk, boxes ...maa.Rect) Position {
	if len(boxes) < 2 {
		return Position{Reason: "invalid_box"}
	}
	first := boxes[0]
	minX, maxX, minY, maxY := first[0], first[0], first[1], first[1]
	sizeChanged, moving := false, false
	for i, b := range boxes {
		if !validBox(risk, b) {
			return Position{Reason: "invalid_box"}
		}
		sizeChanged = sizeChanged || b[2] != first[2] || b[3] != first[3]
		minX, maxX = min(minX, b[0]), max(maxX, b[0])
		minY, maxY = min(minY, b[1]), max(maxY, b[1])
		moving = moving || Moving(boxes[:i+1])
	}
	r := Position{DX: maxX - minX, DY: maxY - minY}
	switch {
	case sizeChanged:
		r.Reason = "size_changed"
	case r.DX > int(risk) || r.DY > int(risk):
		r.Reason = "drift"
	case moving:
		r.Reason = "moving"
	}
	return r
}

func validBox(risk Risk, first maa.Rect) bool {
	switch risk {
	case RiskMap, RiskNormal, RiskSelection, RiskIrreversible:
	default:
		return false
	}
	w, h := first[2], first[3]
	if w <= 0 || h <= 0 || w > 1280 || h > 720 {
		return false
	}
	return first[0] >= 0 && first[1] >= 0 && first[0] <= 1280-w && first[1] <= 720-h
}
