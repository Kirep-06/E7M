package equipmentenhance

import (
	"encoding/json"
	"image"
	"slices"
	"strconv"

	"e7m/agent/go-service/pkg/recogtarget"
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type options struct {
	Limit          int
	Sell, Continue bool
}

// 每次宿主任务保留当前可见队列。只在进入强化页和实际等级更新后评分。
type batch struct {
	options
	View                  grid
	Index                 int
	Seen, Queue           []cell
	Current               equipment
	entry                 itemIdentity
	header                []int
	fields                []textMask
	cache                 panelCache
	Decision              advice
	Enhanced              bool
	refundClosed          bool
	Target                int
	Count, Upgrades, Sold int
	Kept, Reforge         int
	Pending, Stop         string
}

type check struct{}

var _ maa.CustomRecognitionRunner = &check{}

func (f frame) config() (options, bool) {
	var n struct{ Attach options }
	data, err := f.ctx.GetNodeJSON("EquipmentEnhanceStart")
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return options{}, false
	}
	return n.Attach, n.Attach.Limit > 0 && n.Attach.Limit <= 999
}

// 只在锁内复制/提交本次任务数据。框架调用放到锁外，回调之间不保存任何句柄。
func (*check) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil {
		return nil, false
	}
	// 返粉已发起复拍时，本轮后排不得拿旧图评分并清掉强化待决。
	if a.CustomRecognitionName == "EquipmentEvaluate" && !recogtarget.RoundAvailable(a.TaskID) {
		return nil, false
	}
	var s batch
	version := -1
	userlog.Update(ctx, a.TaskID, func(owner userlog.Reporter) userlog.Message {
		if r, ok := owner.(*report); ok {
			s = r.batch
			version = r.version
		}
		return nil
	})
	if version < 0 || a.Img == nil || a.Img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil, false
	}
	f := frame{ctx, a.Img}
	if s.Limit == 0 {
		cfg, ok := f.config()
		if !ok {
			return nil, false
		}
		s.options = cfg
	}
	before := s.cache
	name := a.CustomRecognitionName
	var box maa.Rect
	var hit bool
	if risk := inputRisk(name); risk != 0 {
		if !s.eligible(name) || s.Stop != "" {
			return nil, false
		}
		read := func(img image.Image) (candidate, maa.Rect, bool) {
			return s.candidate(frame{ctx, img}, name)
		}
		last, target, ok := read(a.Img)
		if !ok {
			return nil, false
		}
		task := ctx.GetTasker()
		if task == nil || task.Stopping() {
			return nil, false
		}
		s, box, hit = last.state, target, true
	} else {
		box, hit = s.match(f, name)
	}
	if !hit && s.cache == before {
		return nil, false
	}
	committed := false
	userlog.Update(ctx, a.TaskID, func(owner userlog.Reporter) userlog.Message {
		if r, ok := owner.(*report); ok && r.version == version {
			// 未达目标时仅更新角标缓存；不得提交未命中的候选状态。
			if hit {
				r.batch = s
			} else {
				r.cache = s.cache
			}
			r.version++
			committed = true
		}
		return nil
	})
	if !hit || !committed {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}

func (f frame) box(node string) (maa.Rect, bool) {
	d := f.hit(node)
	if d == nil || d.Box[2] <= 0 || d.Box[3] <= 0 {
		return maa.Rect{}, false
	}
	return d.Box, true
}

// 灰色「解除配戴」「更换」的模板相关度对整体变亮不敏感，再核实文字亮度。
// 82、132.5 秒未配戴样本灰度峰值 137、139。亮字或未知画面不处理。
func (f frame) unequipped() bool {
	for y := 660; y < 694; y += 2 {
		for x := 890; x < 1062; x += 2 {
			r, g, b, _ := f.img.At(x, y).RGBA()
			if (r+2*g+b)>>10 > 160 {
				return false
			}
		}
	}
	return true
}

// 先排除当前阶段不可能执行的候选。这里只读已核实的状态，不作为点击依据。
func (s *batch) eligible(name string) bool {
	switch name {
	case "EquipmentEvaluate":
		return s.Pending == "enter" || s.Pending == "enhance"
	case "EquipmentTier":
		return s.Pending == "menu"
	case "EquipmentSubmit":
		return s.Pending == "preview"
	case "EquipmentClosePowderRefund":
		return s.Pending == "enhance" && !s.refundClosed && s.Target > s.Current.Enhance && s.Target <= 15
	case "EquipmentConfirm":
		return s.Pending == "dialog" && s.Sell
	case "EquipmentReturned":
		return s.Pending == "back" || s.Pending == "sale"
	case "EquipmentStartItem":
		return s.Count < s.Limit && (s.Pending == "" || s.Pending == "select")
	case "EquipmentSelect":
		return s.Pending == "" && s.Count > 0 && s.Count < s.Limit
	}
	if s.Pending != "" {
		return false
	}
	switch name {
	case "EquipmentAuto":
		kind := s.Decision.Kind
		return kind == "continue" || kind == "gamble"
	case "EquipmentSale":
		return s.Sell && s.Decision.Kind == "discard"
	case "EquipmentBack":
		kind := s.Decision.Kind
		if kind == "discard" {
			return s.Sell
		}
		return s.Continue && (kind == "keep" || kind == "reforge")
	}
	return false
}

func (s *batch) match(f frame, name string) (maa.Rect, bool) {
	var no maa.Rect
	if name == "EquipmentLost" {
		return no, s.Stop == "lost"
	}
	if name == "EquipmentDone" {
		return no, s.Stop != "" && s.Stop != "lost" && s.Pending == ""
	}
	if s.Stop != "" || !s.eligible(name) {
		return no, false
	}
	switch name {
	case "EquipmentStartItem", "EquipmentSelect", "EquipmentReturned":
		if name != "EquipmentStartItem" {
			if f.hit("__EquipBag") == nil {
				return no, false
			}
			blocked, err := f.ctx.RunRecognition("InBusinessInputBlocked", f.img)
			if err != nil || blocked == nil || blocked.Hit {
				return no, false
			}
		}
		return s.bag(f, name)
	case "EquipmentConfirm":
		s.Pending = "sale"
		return f.box("__EquipSaleDialog")
	case "EquipmentClosePowderRefund":
		// JumpBack 返回亮页后，原笔弹窗可能再次闪现。仅末拍提交一次。
		box, ok := f.box("__EquipPowderRefundReady")
		s.refundClosed = ok
		return box, ok
	}

	// 过渡帧先看槽位、菜单和页面。登记、选档和提交沿用当前决策。
	if name == "EquipmentSubmit" {
		s.Pending = "enhance"
		s.refundClosed = false
		return f.previewButton(s.Current.Enhance, s.Target)
	}
	if f.hit("__EquipEmpty") == nil || (f.hit("__EquipMenu") != nil) != (name == "EquipmentTier") {
		return no, false
	}
	auto, ok := f.box("__EquipPage")
	if !ok {
		return no, false
	}
	switch name {
	case "EquipmentEvaluate":
		stage := f.stage(&s.cache.stage)
		if stage < 0 || stage > 15 {
			s.cache = panelCache{}
			return no, false
		}
		if !s.readyToScore(stage) {
			return no, false
		}
		header := f.header()
		if s.Pending == "enhance" && !similar(s.header, header, .96) {
			return no, false
		}
		e := f.panel(stage, &s.cache)
		if s.Pending == "enter" && !s.entry.matches(f.icon(51, 105, 66), e.Level, append([]stat{e.Main}, e.Subs...)) {
			s.cache = panelCache{}
			return no, false
		}
		if !s.evaluate(e) {
			s.cache = panelCache{}
			return no, false
		}
		s.header = header
		s.entry = itemIdentity{}
		s.fields = f.panelFields()
		return no, true
	case "EquipmentAuto":
		s.Target = (s.Current.Enhance/3 + 1) * 3
		s.Pending = "menu"
		return auto, true
	case "EquipmentTier":
		s.Pending = "preview"
		return f.box("__EquipTier" + strconv.Itoa(s.Target))
	case "EquipmentSale":
		s.Pending = "dialog"
		return f.box("__EquipTrash")
	case "EquipmentBack":
		// 出售按钮未命中也可能是遮挡。只有明确识别为灰色才保留淘汰件并返回。
		if s.Decision.Kind == "discard" && f.hit("__EquipTrashDisabled") == nil {
			return no, false
		}
		s.Pending = "back"
		return f.box("__EquipBack")
	}
	return no, false
}

// 选 +3 可能实际达到 +4。动画中仍是旧等级时不用读完整属性。
func (s *batch) readyToScore(stage int) bool {
	if s.Pending == "enter" {
		return stage >= 0 && stage < 15
	}
	return s.Pending == "enhance" && stage >= s.Target && stage <= 15
}

func (s *batch) evaluate(e equipment) bool {
	if s.Pending == "enhance" && !s.Current.upgradedTo(e) {
		return false
	}
	a := advise(e)
	if a.Kind == "unknown" {
		return false
	}
	if s.Pending == "enhance" {
		s.Upgrades++
		s.Enhanced = true
	}
	s.Pending = ""
	s.Current = e
	s.Decision = a
	log.Info().Int("item", s.Count).Int("level", e.Enhance).Float64("score", a.Score).Float64("reforged", a.Reforged).Str("decision", a.Kind).Str("reason", a.Reason).Msg("装备强化判断")
	switch a.Kind {
	case "discard":
		if !s.Sell {
			s.Stop = "prompt"
		}
	case "reforge", "keep":
		s.Kept++
		if a.Kind == "reforge" {
			s.Reforge++
		}
		if !s.Continue {
			s.Stop = "keep"
		} else if s.Count >= s.Limit {
			s.Stop = "limit"
		}
	}
	return true
}

// 实际等级可能超过目标，已有词条仍须属于原件。新开词条由评分器核实。
func (e equipment) upgradedTo(next equipment) bool {
	if e.Level != next.Level || e.Quality != next.Quality || e.Part != next.Part || e.Set != next.Set ||
		e.Enhance >= next.Enhance || e.Main.Name != next.Main.Name || e.Main.Percent != next.Main.Percent ||
		next.Main.Value < e.Main.Value || len(next.Subs) < len(e.Subs) {
		return false
	}
	for i, old := range e.Subs {
		now := next.Subs[i]
		if old.Name != now.Name || old.Percent != now.Percent || now.Rolls < old.Rolls ||
			now.Value < old.Value || now.Rolls == old.Rolls && now.Value != old.Value {
			return false
		}
	}
	return true
}

func (s *batch) bag(f frame, name string) (maa.Rect, bool) {
	var no maa.Rect
	if name == "EquipmentReturned" {
		g, ok := f.grid()
		if !ok || !s.advance(g, s.Pending == "sale") {
			return no, false
		}
		s.cache = panelCache{}
		s.Pending = ""
		return no, true
	}
	var enter maa.Rect
	if name == "EquipmentStartItem" {
		var ok bool
		enter, ok = f.bagEntry()
		if !ok {
			return no, false
		}
	}
	g, ok := f.grid()
	if !ok {
		return no, false
	}
	i := s.Index
	if s.Count == 0 {
		i = g.Selected
	}
	if i < 0 || i >= len(g.Cells) {
		return no, false
	}
	if s.Count > 0 && (i >= len(s.View.Cells) || !same(s.View.Cells[i], g.Cells[i])) {
		return no, false
	}
	if name == "EquipmentSelect" {
		if i == g.Selected {
			return no, false
		}
		box, ok := f.selectionBox(g.Cells[i].Box)
		if !ok {
			return no, false
		}
		s.View = g
		s.Pending = "select"
		return box, true
	}
	if g.Selected != i || !g.Matched {
		return no, false
	}
	id, ok := f.bagIdentity()
	if !ok {
		return no, false
	}
	s.entry = id
	if s.Count == 0 {
		s.Queue = slices.Clone(g.Cells[i+1:])
		s.Seen = slices.Clone(g.Cells[:i])
	}
	s.Index = i
	s.View = g
	s.Count++
	s.header = nil
	s.fields = nil
	s.cache = panelCache{}
	s.Pending = "enter"
	return enter, true
}
