package repeataction

import (
	"encoding/json"
	"image"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 地图必须显式声明。缺少业务声明时不能按普通操作处理。
func repeatRisk(name string) recogtarget.Risk {
	switch name {
	case "map":
		return recogtarget.RiskMap
	case "normal":
		return recogtarget.RiskNormal
	case "selection":
		return recogtarget.RiskSelection
	case "irreversible":
		return recogtarget.RiskIrreversible
	}
	return 0
}

// 等待和补点必须取自同一张新图。若等待的就是来源，只用这一帧已有的识别结果。
type retryFrame struct {
	started   time.Time
	bounds    image.Rectangle
	source    string
	recognize func(string) (*maa.RecognitionDetail, error)
	detail    *maa.RecognitionDetail
	refs      []maa.Rect
}

// 业务识别可提供固定落点依赖的参照框。未知帧不能授权输入或证明成功。
func (f *retryFrame) readEvidence() bool {
	if f.detail == nil || f.detail.Results == nil || f.detail.Results.Best == nil {
		return false
	}
	c, ok := f.detail.Results.Best.AsCustom()
	var v struct {
		InputUnknown bool
		Refs         []maa.Rect
		Anchor       maa.Rect
	}
	if !ok || c == nil || json.Unmarshal([]byte(c.Detail), &v) != nil || v.InputUnknown {
		return false
	}
	f.refs = v.Refs
	if len(f.refs) == 0 && v.Anchor != (maa.Rect{}) {
		f.refs = []maa.Rect{v.Anchor}
	}
	return true
}

// Only returning from an over-budget exploration hire has six attempts.
// The same root-task ledger, deadline and position checks still apply.
func inputLimit(name string) int {
	if name == loginSignIn || name == publicSignIn {
		return 4
	}
	if name == "__ExploreCostReturn" {
		return 6
	}
	return defaultRepeatCount
}

func attemptLimit(source string, count int) int {
	if source == "" {
		return 1
	}
	if count <= 0 {
		return defaultRepeatCount
	}
	return min(count, defaultRepeatCount)
}

func (f *retryFrame) lookup(name string) (*maa.RecognitionDetail, error) {
	d, err := f.recognize(name)
	if name == f.source && err == nil {
		f.detail = d
	}
	return d, err
}

// 仅支持直接以当前命中框为输入的点击。引用节点、固定坐标和偏移均不能套用新框。
func selfTarget(node *maa.Node) bool {
	if node == nil || node.Action == nil {
		return false
	}
	p, ok := node.Action.Param.(*maa.CustomActionParam)
	if !ok || p == nil || p.TargetOffset != (maa.Rect{}) {
		return false
	}
	self, _ := p.Target.AsBool()
	return p.Target.IsZero() || self
}

func inside(b maa.Rect, bounds image.Rectangle) bool {
	return b[0] >= bounds.Min.X && b[1] >= bounds.Min.Y &&
		b[2] > 0 && b[3] > 0 && b[2] <= bounds.Max.X-b[0] && b[3] <= bounds.Max.Y-b[1]
}

// retry_node 须由业务绑定唯一、仍可操作且未完成的目标。含写状态识别的动作另配只读来源。
// 同名来源还要保留原识别分支，避免同一弹窗区域换了内容后继续点击。
func (f *retryFrame) target(arg *maa.CustomActionArg) (maa.Rect, bool) {
	first := arg.RecognitionDetail
	if f.source == "" || first == nil || !first.Hit || first.Name != arg.CurrentTaskName ||
		first.Box != arg.Box || !inside(arg.Box, f.bounds) {
		return maa.Rect{}, false
	}
	if f.detail == nil {
		if _, err := f.lookup(f.source); err != nil {
			return maa.Rect{}, false
		}
	}
	d := f.detail
	if d == nil || !d.Hit || d.Name != f.source || !inside(d.Box, f.bounds) ||
		(f.source == first.Name && !sameBranch(first, d)) {
		return maa.Rect{}, false
	}
	return d.Box, true
}

// 不保留截图。同一段连续有效观察从第一帧到临发均保留原框。
// 首击后可移动，但必须在新位置重新稳定；同一识别结果不能计作两帧。
type retrySamples struct {
	risk       recogtarget.Risk
	boxes      []maa.Rect
	landmarks  [][]maa.Rect
	last       *maa.RecognitionDetail
	bounds     image.Rectangle
	started    time.Time
	stable     bool
	rebuilding bool
	changed    bool
}

// 清除连续帧时保留已经看见的读数变化，不把暂时失认当作变值。
func (s *retrySamples) reset() {
	*s = retrySamples{risk: s.risk, changed: s.changed}
}

func (s *retrySamples) reject(first, current retryIdentity) {
	s.changed = s.changed || first.changed(current)
	s.reset()
}

// 普通点击只用本帧的业务命中，不积累位置序列。固定点的参照与其他档位保留原复核。
func (s *retrySamples) accept(f *retryFrame) bool {
	if s.risk != recogtarget.RiskNormal || len(f.refs) != 0 {
		return s.record(f)
	}
	s.reset()
	d := f.detail
	if s.changed || d == nil || !d.Hit || d.ID <= 0 || f.bounds != image.Rect(0, 0, 1280, 720) || !inside(d.Box, f.bounds) {
		return false
	}
	s.started, s.stable = f.started, true
	return true
}

func (s *retrySamples) record(f *retryFrame) bool {
	d := f.detail
	if s.changed || d == nil || !d.Hit || d.ID <= 0 || f.bounds != image.Rect(0, 0, 1280, 720) || !inside(d.Box, f.bounds) ||
		(s.last != nil && (s.last.ID == d.ID || f.bounds != s.bounds || !sameBranch(s.last, d))) {
		s.reset()
		return false
	}
	if len(s.boxes) == 0 {
		s.landmarks = make([][]maa.Rect, len(f.refs))
	}
	if len(s.landmarks) != len(f.refs) {
		s.reset()
		return false
	}
	for i, b := range f.refs {
		track := append(s.landmarks[i], b)
		if !inside(b, f.bounds) || len(track) > 1 && recogtarget.CheckPosition(s.risk, track...).Reason != "" {
			s.reset()
			s.rebuilding = true
			return false
		}
		s.landmarks[i] = track
	}
	s.boxes = append(s.boxes, d.Box)
	if len(s.boxes) >= 2 {
		if recogtarget.CheckPosition(s.risk, s.boxes...).Reason != "" {
			// 越界帧不能充当下一段的首帧，避免滚动基准掩盖累计漂移。
			s.reset()
			s.rebuilding = true
			return false
		}
		// 运动后新段若仍有位移，至少等到有停顿或反向证据。
		s.stable = !s.rebuilding || len(s.boxes) > 2 || s.last.Box == d.Box
	}
	s.last, s.bounds, s.started = d, f.bounds, f.started
	return true
}

func (s *retrySamples) fresh(window time.Duration) bool {
	return !s.changed && s.stable && time.Since(s.started) < window
}

// v4.1.0 不填组合子节点 Hit。Or 的前几项是未命中的候选，
// 只核对真正命中的末分支。不能从未命中的 OCR 的 all 中挑选文字。
func sameBranch(a, b *maa.RecognitionDetail) bool {
	if a == nil || b == nil || a.Name != b.Name || a.Algorithm != b.Algorithm ||
		len(a.CombinedResult) != len(b.CombinedResult) {
		return false
	}
	switch maa.RecognitionType(a.Algorithm) {
	case maa.RecognitionTypeOCR:
		text := matchedText(a)
		return text != "" && text == matchedText(b)
	case maa.RecognitionTypeOr:
		last := len(a.CombinedResult) - 1
		return last >= 0 && sameBranch(a.CombinedResult[last], b.CombinedResult[last])
	}
	for i, child := range a.CombinedResult {
		if !sameBranch(child, b.CombinedResult[i]) {
			return false
		}
	}
	return true
}

func matchedText(d *maa.RecognitionDetail) string {
	r := d.Results
	if r == nil || r.Best == nil || len(r.Filtered) != 1 || r.Filtered[0] == nil {
		return ""
	}
	best, ok := r.Best.AsOCR()
	selected, valid := r.Filtered[0].AsOCR()
	if !ok || !valid || best == nil || selected == nil || best.Box != selected.Box || best.Text != selected.Text {
		return ""
	}
	return strings.TrimSpace(best.Text)
}
