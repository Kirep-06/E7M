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
	if len(boxes) < 2 || !validBox(risk, boxes[0]) {
		return false
	}
	first := boxes[0]
	w, h := first[2], first[3]
	minX, maxX, minY, maxY := first[0], first[0], first[1], first[1]
	for _, b := range boxes {
		x, y := b[0], b[1]
		if b[2] != w || b[3] != h || x < 0 || y < 0 || x > 1280-w || y > 720-h {
			return false
		}
		minX, maxX = min(minX, x), max(maxX, x)
		minY, maxY = min(minY, y), max(maxY, y)
	}
	return maxX-minX <= int(risk) && maxY-minY <= int(risk)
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
