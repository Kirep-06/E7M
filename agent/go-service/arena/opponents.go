// Refresh timing and receipts adapted from epic7-automation@59b4f0c35e58b1d09492da4a22d38f1fe5bceeba,
// games/epic7/arena.py and core/supervisor.py (MIT).
package arena

import (
	"image"
	"image/draw"
	"sync"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const refreshConflict = "__ArenaChoiceVisible"
const batchWindow = 30 * time.Second

type opponents struct{ tasks sync.Map }

type refresh struct {
	source                      []byte
	previous                    *image.RGBA
	still, paid, limit, batches int
	phase                       string
	awaitingChange              bool
	batchEnd, end, progress     time.Time
}

// 同一任务的 Pipeline 串行观察，重登保留这批头像和期限。
func (o *opponents) OnTaskerTask(_ *maa.Tasker, status maa.EventStatus, d maa.TaskerTaskDetail) {
	if status == maa.EventStatusSucceeded || status == maa.EventStatusFailed || status == maa.EventStatusCancelled {
		o.tasks.Delete(d.TaskID)
	}
}

func (o *opponents) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	if a.CustomRecognitionName == "ArenaOpponentAim" {
		return o.pick(ctx, a)
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	if a.CustomRecognitionName == "ArenaNewOpponents" || a.CustomRecognitionName == "ArenaRefreshInTime" {
		v, ok := o.tasks.Load(a.TaskID)
		if !ok {
			return nil, false
		}
		s := v.(*refresh)
		// Pipeline 在观察与验收之间重新取帧，换组也必须来自已经落定的画面。
		now := time.Now()
		if s.expired(now) {
			return nil, false
		}
		// 网络等待可能跨过本批期限。确认报价后再核原期限，不重开批次。
		if a.CustomRecognitionName == "ArenaRefreshInTime" {
			return &maa.CustomRecognitionResult{Box: a.Roi}, true
		}
		title, err := ctx.RunRecognition("__ArenaRefreshTitle", a.Img)
		if err != nil || title == nil || title.Hit || !s.stable(a.Img, now) || !changedPortraits(s.source, portraits(a.Img)) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: a.Roi}, true
	}
	d, err := ctx.RunRecognition("__ArenaRefreshSource", a.Img)
	if err != nil || d == nil || !d.Hit {
		return nil, false
	}
	choice, err := ctx.RunRecognition(refreshConflict, a.Img)
	if err != nil || choice == nil || choice.Hit {
		return nil, false
	}
	node, err := ctx.GetNode("__ArenaRefreshGold")
	if err != nil || node == nil {
		return nil, false
	}
	limit, ok := node.Attach["limit"].(float64)
	if !ok {
		return nil, false
	}
	v, _ := o.tasks.LoadOrStore(a.TaskID, &refresh{limit: int(limit)})
	s := v.(*refresh)
	s.source = portraits(a.Img)
	if s.source == nil {
		return nil, false
	}
	s.batchEnd = time.Now().Add(batchWindow)
	s.batches++
	s.phase = ""
	s.still = 0
	return &maa.CustomRecognitionResult{Box: d.Box}, true
}

func (s *refresh) stable(img image.Image, now time.Time) bool {
	b := img.Bounds()
	rect := image.Rect(b.Dx()*6/100, b.Dy()*16/100, b.Dx()*94/100, b.Dy()*78/100)
	previous := s.previous
	if previous == nil || previous.Rect != rect {
		s.previous = image.NewRGBA(rect)
		draw.Draw(s.previous, rect, img, rect.Min, draw.Src)
		s.still = 0
		s.progress = now
		return false
	}
	// 只持有上一帧的私有副本。按行比较，兼容原图的 stride，不保留回调截图。
	current, ok := img.(*image.RGBA)
	if !ok || !rect.In(b) {
		current = image.NewRGBA(rect)
		draw.Draw(current, rect, img, rect.Min, draw.Src)
	}
	sum := 0
	for y := rect.Min.Y; y < rect.Max.Y; y++ {
		start := current.PixOffset(rect.Min.X, y)
		row := current.Pix[start : start+previous.Stride]
		offset := previous.PixOffset(rect.Min.X, y)
		last := previous.Pix[offset : offset+previous.Stride]
		for x := 0; x < len(row); x += 4 {
			for i := x; i < x+3; i++ {
				d := int(row[i]) - int(last[i])
				sum += max(d, -d)
			}
		}
		copy(last, row)
	}
	if sum >= 2*3*rect.Dx()*rect.Dy() {
		s.awaitingChange = false
		s.still = 0
		s.progress = now
		return false
	}
	s.still++
	return s.still >= 2
}

func (s *refresh) expired(now time.Time) bool {
	return !now.Before(s.batchEnd) || !now.Before(s.end) || now.Sub(s.progress) >= 40*time.Second
}

func (o *opponents) watch(ctx *maa.Context, a *maa.CustomActionArg) bool {
	v, ok := o.tasks.Load(a.TaskID)
	if !ok {
		return false
	}
	s := v.(*refresh)
	phase, err := ctx.GetAnchor("ArenaRefreshPhase")
	if err != nil {
		return false
	}
	if phase != s.phase {
		s.phase = phase
		s.awaitingChange = phase != "__ArenaRefresh" || s.batches > 1
		s.still = 0
	}
	now := time.Now()
	if s.end.IsZero() {
		batches := 1 + s.limit
		if s.limit == 0 {
			batches = 2
		}
		s.end = now.Add(5*time.Second + time.Duration(batches)*batchWindow)
		s.progress = now
	}
	if s.expired(now) {
		log.Warn().Int("paid", s.paid).Str("phase", phase).Msg("竞技场刷新未在期限内确认换组")
		return false
	}
	img, err := ctx.GetTasker().GetController().CacheImage()
	if err != nil || img == nil {
		return false
	}
	next := "__ArenaRefreshWatch"
	hit := func(name string) bool { d, e := ctx.RunRecognition(name, img); return e == nil && d != nil && d.Hit }
	if s.stable(img, now) {
		if phase == "__ArenaRefresh" {
			switch {
			case hit("__ArenaRefreshFreeSource"):
				next = "__ArenaRefreshFree"
			case hit("__ArenaRefreshGoldSource"):
				next = "__ArenaRefreshGold"
				if s.paid >= s.limit {
					next = "__ArenaCancelRefresh"
				}
			}
		} else if !s.awaitingChange {
			// 原报价确认发出后只收结果。即使原框未退或换了报价，也不再授权点击。
			next = "__ArenaChanged"
		}
	}
	return ctx.SetAnchor("ArenaRefreshNext", next) == nil
}

func (s *refresh) finish(hasOpponent bool) string {
	if s.phase == "__ArenaRefreshGold" {
		s.paid++
	}
	s.phase = ""
	if hasOpponent {
		s.batches = 0
		s.end = time.Time{}
		s.previous = nil
	} else if s.limit > 0 && (s.paid >= s.limit || s.batches >= 1+s.limit) {
		return "__ArenaLeaveList"
	}
	return "__ArenaPvpList"
}

func (o *opponents) receipt(ctx *maa.Context, a *maa.CustomActionArg) bool {
	v, ok := o.tasks.Load(a.TaskID)
	if !ok {
		return false
	}
	s := v.(*refresh)
	img, err := ctx.GetTasker().GetController().CacheImage()
	if err != nil || img == nil {
		return false
	}
	available := false
	for _, name := range []string{"__ArenaAvailable1", "__ArenaAvailable2", "__ArenaAvailable3"} {
		d, err := ctx.RunRecognition(name, img)
		if err != nil || d == nil {
			return false
		}
		if d.Hit {
			available = true
			break
		}
	}
	next := s.finish(available)
	log.Info().Int("paid", s.paid).Int("limit", s.limit).Msg("竞技场刷新已确认换组")
	if next == "__ArenaLeaveList" && ctx.SetAnchor("ArenaExit", "__ArenaFinish") != nil {
		return false
	}
	return ctx.SetAnchor("ArenaAfterRefresh", next) == nil
}
