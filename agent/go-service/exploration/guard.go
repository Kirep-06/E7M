package exploration

import (
	"encoding/json"
	"math/rand/v2"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"time"

	"e7m/agent/go-service/common/repeataction"
	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type verify struct{ target *target }

var _ maa.CustomRecognitionRunner = (*target)(nil)
var _ maa.CustomActionRunner = (*verify)(nil)

type settings struct {
	CNLayout                                           bool
	Target                                             int
	Knight, Warrior, SoulWeaver, Thief                 string
	KnightRank, WarriorRank, SoulWeaverRank, ThiefRank int
	Fallback, Shop                                     bool
	Started                                            bool
	dateStart                                          bool
}
type journal struct {
	Request                             *request `json:",omitempty"`
	Clears                              int
	Defeat, Settled, Success            bool
	Party                               [4]string
	Hired, Slot, Swipes                 int
	CostFailed                          bool `json:",omitempty"`
	Route                               string
	Battle, Progress                    int64
	Motion                              sample `json:"-"`
	ProgressHits                        int
	HasMotion                           bool
	Auto, Story, LastChoice             bool
	Offer, Price, RankRole, Rank        int
	Pending, Claimed, Ranked, Continued bool
	Choice                              box
	Portrait                            sample
	Page, Caption                       sample
	Event                               eventGroup
	Departure                           []box
	Slots                               []box
	Items                               []sample
	EventStart                          int64
	Steps                               int
	Close                               lootClose
	Supply                              supply
	Results                             rewardSequence
	Currency                            []byte
	Payment, Cancel                     bool
}

// Evidence is compared across all captures. Select only after the entire
// candidate set has been revalidated. A missed action never rewinds the graph.
type evidence struct {
	Digits    []byte `json:",omitempty"`
	Signature string // compared during recognition, including the post-draw capture
	Anchor    box    // raw detected control when Box is a derived tap area
	Refs      []box  // independent landmarks for fixed actions
	Box       box
	Kind      string
	Role      int
	Value     int
	Choices   []box
	Picture   sample
	SlotItems []sample
	Card      lootCard
}

func tap(b box) evidence { return evidence{Box: b} }
func mark() evidence     { return evidence{Box: point(640, 360), Kind: "observe"} }
func (a evidence) same(b evidence) bool {
	return a.Box != (box{}) && a.Box == b.Box && a.Kind == b.Kind && a.Role == b.Role && a.Value == b.Value && reflect.DeepEqual(a.Choices, b.Choices) &&
		slices.EqualFunc(a.SlotItems, b.SlotItems, func(x, y sample) bool { return x == nil && y == nil || similar(x, y) }) &&
		((len(a.Picture) == 0 && len(b.Picture) == 0) || diff(a.Picture, b.Picture) < 8)
}

func (a evidence) sameForStep(step string, b evidence) bool {
	if step == "CheckBalance" && !currencyMatch(a.Digits, b.Digits, false) {
		return false
	}
	if a.Kind == "observe" {
		return a.same(b) && slices.Equal(a.Refs, b.Refs)
	}
	// 普通按钮按本轮有效框补点。固定点、菜单动画及交易仍核对原参照。
	switch step {
	case "FilterList", "Auto", "CancelSupply", "CloseRank", "CloseLoot", "CancelWarning", "SupplyPopup":
		if step == "SupplyPopup" && a.Kind != "CloseRank" {
			break
		}
		valid := func(b box) bool { return recogtarget.ValidBox(recogtarget.RiskNormal, b) }
		if step == "CancelWarning" {
			if len(a.Refs) != 1 || len(b.Refs) != 1 || !valid(a.Refs[0]) || !valid(b.Refs[0]) {
				return false
			}
			a.Refs, b.Refs = nil, nil // 已在各自画面配对取消和确认按钮。
		}
		return valid(a.Box) && valid(b.Box) && a.sameObject(step, b)
	}
	_, stable := (candidate{evidence: a}).compare(step, b)
	return stable
}

func load(ctx *maa.Context) (settings, journal, bool) {
	var n struct{ Attach settings }
	var s journal
	raw, err := ctx.GetNodeJSON(root)
	if err == nil {
		err = json.Unmarshal([]byte(raw), &n)
	}
	c := n.Attach
	if err == nil {
		// RunAction works on a copied pipeline. Root anchors, unlike attach
		// overrides, are shared with the caller and its network recovery.
		var value string
		value, err = ctx.GetAnchor(journalKey)
		if err == nil && value == root {
			// Only the first entry may initialize the journal. A repeated
			// root must never replace an outstanding request with an empty one.
			if hits, e := ctx.GetHitCount(root); e != nil || hits != 1 {
				return c, s, false
			}
		} else if err == nil {
			c.Started = true
			err = json.Unmarshal([]byte(value), &s)
		} else if hits, e := ctx.GetHitCount(root); e == nil && hits == 0 {
			// Standalone screenshot recognition never enters the task.
			err = nil
		}
	}
	if err != nil || c.Target < 1 || s.Slot < 0 || s.Slot > 3 {
		log.Error().Err(err).Msg("次元探查配置或回执无效")
		return c, s, false
	}
	if s.Party[0] == "" {
		s.Party = [4]string{c.Knight, c.Warrior, c.SoulWeaver, c.Thief}
	}
	return c, s, true
}
func save(ctx *maa.Context, s journal) bool {
	data, err := json.Marshal(s)
	if err == nil {
		err = ctx.SetAnchor(journalKey, string(data))
	}
	if err != nil {
		log.Error().Err(err).Msg("无法记录次元探查回执")
		return false
	}
	return true
}

// Next is tentative. Only the action can commit it after issuing the input.
type candidate struct {
	InputIdentity string `json:",omitempty"`
	Retry         bool   `json:",omitempty"`
	evidence
	taskID    int64
	first     *evidence
	EventPick int         `json:",omitempty"` // one-based, only after the final capture
	Next      *journal    `json:",omitempty"`
	Origin    *lootOrigin `json:",omitempty"`
}

func capture(ctx *maa.Context, task *maa.Tasker) *frame {
	img := recogtarget.FreshImage(task)
	if img == nil || img.Bounds().Dx() != 1280 || img.Bounds().Dy() != 720 {
		return nil
	}
	return &frame{ctx: ctx, img: img}
}

func supplyMenuStep(step string) bool {
	return step == "SupplyLoot" || step == "LeaveSupply"
}

// Count only observations needed after the candidate frame. Keep the
// second sample for supply animation, card and purchase changes.
func firstInputChecks(step string) int {
	switch step {
	case "ScrollForward", "ScrollBack":
		return 2
	case "EventRank", "BattleRank", "SupplyLoot", "LeaveSupply", "CloseLoot", "CancelPurchase":
		return 1
	}
	if positionRisk(step) == recogtarget.RiskNormal {
		return 0
	}
	return 2
}

// A miss keeps the caller's next list alive. A final control conflict or
// capture error retains the hit without Next so the action fails closed.
func (c *candidate) cancelOnTransition(step string, fresh evidence, next journal, valid, clear bool) bool {
	observing := c.Next == nil
	c.Next = nil // A prior stable sample cannot authorize the final capture.
	if !valid {
		return false
	}
	if fresh.Box == (box{}) || !clear || fresh.Kind == "observe" {
		return true
	}
	if same, stable := c.compare(step, fresh); stable {
		if observing {
			initial := c.evidence
			c.first = &initial
		}
		c.evidence, c.Next = fresh, &next
	} else if same {
		return true // Discard the entire moving segment, not just the oldest frame.
	} else if supplyMenuStep(step) {
		// EAB waits for two equal observations before a separate final check.
		// A changing panel can only discard a round, never authorize a tap.
		controls := c.evidence
		controls.Picture = fresh.Picture
		return observing || controls.sameObject(step, fresh)
	} else if step == "CloseLoot" || step == "ClosePurchase" {
		// The close icon can appear before the card or outlive it.
		return true
	} else if step == "ChooseEvent" || step == "Narration" || step == "ScrollForward" || step == "ScrollBack" {
		// A new caption or a settling list requires another full observation.
		return true
	}
	return false
}

func (t *target) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	step := strings.TrimPrefix(arg.CurrentTaskName, prefix)
	if arg.Img == nil || arg.Img.Bounds().Dx() != 1280 || arg.Img.Bounds().Dy() != 720 {
		if step == "Pending" {
			return unknownInput()
		}
		return nil, false
	}
	if step == "Supply" || step == "SupplyMenu" {
		f := frame{ctx: ctx, img: arg.Img}
		menu := f.supplyControls()
		b := menu.loot
		if step == "SupplyMenu" {
			b = menu.leave
		}
		if f.invalid || b == (box{}) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: b, Detail: "{}"}, true
	}
	if step == "BattleTicket" {
		f := frame{ctx: ctx, img: arg.Img}
		controls, ok := f.battleControls()
		if !ok || controls.ticket.Box == (box{}) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: controls.ticket.Box, Detail: "{}"}, true
	}
	if step == "LevelPopup" {
		f := frame{ctx: ctx, img: arg.Img}
		p := f.levelControls()
		if p.Box == (box{}) || f.invalid {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: p.Box, Detail: "{}"}, true
	}
	if step == "Summary" {
		f := frame{ctx: ctx, img: arg.Img}
		closeBox := f.summaryClose()
		if closeBox == (box{}) || f.invalid {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: closeBox, Detail: "{}"}, true
	}
	if step == "Rest" || step == "Upgrade" {
		f := frame{ctx: ctx, img: arg.Img}
		menu := f.restMenu(false)
		b := menu.leave
		if step == "Upgrade" {
			b = menu.upgrade
		}
		if !menu.valid || b == (box{}) {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: b, Detail: "{}"}, true
	}
	// Pending uses a fresh Repeat capture, independent of the parent candidate list.
	if step != "Pending" && !t.available(arg.TaskID) {
		return nil, false
	}
	cfg, s, ok := load(ctx)
	if !ok {
		if step == "Pending" {
			return unknownInput()
		}
		return nil, false
	}
	if step == "Fighting" || step == "Auto" || step == "Pending" {
		t.loadMotion(arg.TaskID, &s)
		if step == "Pending" && s.Request != nil && s.Request.Step == "Auto" {
			t.loadMotion(arg.TaskID, &s.Request.Before)
		}
	}
	f := frame{ctx: ctx, img: arg.Img}
	if step == "Pending" {
		return t.pending(arg.TaskID, &f, cfg, s)
	}
	step, selected := selectedStep(step)
	if step == "ResumeLoot" {
		if t.recoveryMatch(arg.TaskID) {
			return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"Kind":"recover"}`}, true
		}
		if t.awaitingCard(arg.TaskID, s) {
			return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"Kind":"await"}`}, true
		}
		return nil, false
	}
	changes := t.changes(arg.TaskID)
	due := s.Close.expired(time.Now().UnixMilli()) || changes.exhausted() && !s.Close.OnlyResult
	if step == "ObserveLoot" {
		if due || s.Close.OnlyResult && !s.Close.Requested {
			return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"Kind":"observe"}`}, true
		}
		return nil, false
	}
	if due && step != "Stalled" || step == "CloseLoot" && (changes.different || s.Close.OnlyResult) {
		return nil, false
	}
	closing := s.Close.Requested
	started := time.Now()
	first := s
	p := candidate{evidence: f.evaluate(step, cfg, &first)}
	if (step == "PickRank" || step == "PickLoot") && selected != (p.Kind == "observe") {
		return nil, false
	}
	if step == "CloseLoot" && closing && !f.invalid && f.inputClear() && !t.observeCard(arg.TaskID, p.evidence) {
		return nil, false
	}
	if f.invalid || p.Kind == "unready" && !s.Close.Requested {
		t.invalidate(arg.TaskID, arg.CurrentTaskName)
	}
	if f.invalid || p.Box == (box{}) || !f.inputClear() {
		return nil, false
	}
	if step == "ResumeSupply" || step == "PurchaseShelf" || step == "CheckBalance" {
		// A changing room or receipt must remain in the original list.
		// No sibling may act on its stale first observation.
		task := ctx.GetTasker()
		if task == nil || !waitLoot(500*time.Millisecond, task.Stopping) {
			t.invalidate(arg.TaskID, arg.CurrentTaskName)
			return nil, false
		}
		fresh := capture(ctx, task)
		if fresh == nil {
			t.invalidate(arg.TaskID, arg.CurrentTaskName)
			return nil, false
		}
		current := fresh.evaluate(step, cfg, &s)
		if !p.sameForStep(step, current) || !fresh.inputClear() || fresh.invalid || task.Stopping() {
			t.invalidate(arg.TaskID, arg.CurrentTaskName)
			return nil, false
		}
		p.evidence = current
	}
	// All input nodes act immediately. Observations still take their second
	// sample in the action after any configured wait.
	if p.Kind != "observe" {
		task := ctx.GetTasker()
		eventRound := 0
		if step == "ChooseEvent" {
			eventRound = t.beginEventRound(arg.TaskID)
			if eventRound == 0 {
				return nil, false // Keep legal successors in the original list available.
			}
		}
		checks := firstInputChecks(step)
		if checks == 0 {
			p.Next = &first
		}
		searching := s.searching(step)
		if checks > 0 && !searching && (eventRound > 0 || step == "CloseLoot" || step == "OpenOffer" || step == "Buy" || step == "CancelPurchase" || s.Close.OnlyResult || supplyMenuStep(step)) {
			// Preserve the poll interval between the two business observations.
			if task == nil || !waitLoot(500*time.Millisecond, task.Stopping) {
				return nil, false
			}
		}
		reads := f.reads
		var pick eventDraw
		for i := range checks {
			// EAB counts three consecutive missing observations, including
			// the initial one, before each swipe or search exhaustion.
			if (searching || step == "CostReturn") && (task == nil || !waitLoot(300*time.Millisecond, task.Stopping)) {
				t.invalidate(arg.TaskID, arg.CurrentTaskName)
				return nil, false
			}
			fresh := capture(ctx, task)
			if fresh == nil {
				reason := "capture_failed"
				if task == nil || task.Stopping() {
					reason = "stopping"
				}
				t.reject(arg.TaskID, step, p, evidence{}, reason, false, reads, i+1, started)
				p.Next = nil
				break
			}
			next := s
			now := fresh.evaluate(step, cfg, &next)
			clear := fresh.inputClear()
			valid := !fresh.invalid && !task.Stopping()
			if step == "CloseLoot" && closing && valid && clear && !t.observeCard(arg.TaskID, now) {
				now.Box = box{}
			}
			reads.total += fresh.reads.total
			reads.ocr += fresh.reads.ocr
			reads.templates += fresh.reads.templates
			cancel := p.cancelOnTransition(step, now, next, valid, clear)
			if cancel || p.Next == nil {
				reason := ""
				switch {
				case task.Stopping():
					reason = "stopping"
				case !valid:
					reason = "invalid_recognition"
				case !clear:
					reason = "blocked"
				case now.Box == (box{}) || now.Kind == "observe":
					reason = "missing_or_transition"
				}
				t.reject(arg.TaskID, step, p, now, reason, cancel, reads, i+2, started)
			}
			if cancel {
				if step == "CloseLoot" && clear && (i == checks-1 || now.Kind == "otherCard") && !s.Close.expired(time.Now().UnixMilli()) {
					t.changed(arg.TaskID, closing && p.Kind != "nextCard", now.Kind == "otherCard", i == checks-1)
				}
				t.invalidate(arg.TaskID, arg.CurrentTaskName)
				if eventRound > 0 && eventRound < maxEventRounds {
					// Wait before the next outer screenshot, never on a reused frame.
					waitLoot(time.Second, task.Stopping)
				}
				return nil, false
			}
			if p.Next == nil {
				break
			}
			if eventRound > 0 && !pick.check(&p, rand.IntN) {
				p.Next = nil
				break
			}
		}
	}
	checked := time.Now().UnixMilli()
	if s.Close.expired(checked) && step != "Stalled" {
		// A deadline crossed during a recheck. Do not feed the old first
		// frame to siblings. The observation node gets the next round.
		t.invalidate(arg.TaskID, arg.CurrentTaskName)
		return nil, false
	}
	if s.Close.Round > 0 && p.Next != nil {
		p.Origin = t.origin(arg.TaskID, arg.CurrentTaskName, s.Close, checked)
	}
	if p.Next != nil {
		if step == "PickDeparture" && (len(p.Choices) == 0 || !p.selectChoice(step, rand.IntN(len(p.Choices)))) {
			return nil, false
		}
		t.finishRecheck(arg.TaskID, step, "verified")
		p.InputIdentity = s.identity(step, p.evidence)
		p.Next.Request = nil
	}
	return p.result()
}

func (p candidate) result() (*maa.CustomRecognitionResult, bool) {
	data, err := json.Marshal(p)
	if err != nil {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: p.Box, Detail: string(data)}, true
}

func (v *verify) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if arg == nil {
		return false
	}
	if !strings.HasPrefix(arg.CurrentTaskName, prefix) {
		original, ok := repeataction.InnerArg(ctx, arg)
		if !ok || !strings.HasPrefix(original.CurrentTaskName, prefix) {
			return false
		}
		arg = original
	}
	if arg.RecognitionDetail == nil || arg.RecognitionDetail.Results == nil || arg.RecognitionDetail.Results.Best == nil {
		return false
	}
	old, ok := arg.RecognitionDetail.Results.Best.AsCustom()
	var seen candidate
	if !ok || old == nil || json.Unmarshal([]byte(old.Detail), &seen) != nil {
		return false
	}
	cfg, s, ok := load(ctx)
	if !ok {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	step, _ := selectedStep(strings.TrimPrefix(arg.CurrentTaskName, prefix))
	seen.taskID = arg.TaskID
	if seen.Retry {
		if !s.accepts(step, seen) || arg.Box != seen.Box || task.Stopping() {
			return false
		}
		seen.Next = &s
		ok := seen.input(ctx, task, step, cfg.Target, false, nil)
		if ok && step == "CloseLoot" && seen.Next.Close.Delivered {
			v.target.checkGap(ctx, task, arg.TaskID, cfg, seen.Next)
		}
		return ok
	}
	if step == "Buy" && (seen.Next == nil || seen.Next.Payment != s.Payment ||
		s.Route != "Shop" || !cfg.Shop || s.Price <= 0 || seen.Value != s.Price ||
		s.Offer < s.Price || seen.Next.Offer != s.Offer || seen.Kind != "Investment") {
		return false
	}
	if step == "PurchaseShelf" {
		if !s.Payment || !s.Results.returned() {
			return false
		}
		s.Close = lootClose{}
		v.target.progress(arg.TaskID)
		return save(ctx, s)
	}
	if step == "CheckBalance" {
		if !s.Payment || !currencyMatch(s.Currency, seen.Digits, true) {
			return false
		}
		s.Close = lootClose{}
		v.target.progress(arg.TaskID)
		return save(ctx, s)
	}
	if step == "ResumeSupply" {
		return !cfg.Started && s.resumeSupply(seen) && !task.Stopping() && save(ctx, s)
	}
	if step == "ResumeLoot" {
		if seen.Kind == "await" {
			n, err := ctx.GetNode(prefix + "CloseLoot")
			return err == nil && n != nil && lootHandlers(n.OnError) && !task.Stopping() && restoreList(ctx, n.Next)
		}
		return seen.Kind == "recover" && v.target.resume(ctx, arg.TaskID, s.Close, time.Now().UnixMilli()) && !task.Stopping()
	}
	changes := v.target.changes(arg.TaskID)
	if step == "ObserveLoot" {
		return observeLoot(ctx, task, cfg, s, changes.exhausted() && !s.Close.OnlyResult)
	}
	if step == "CloseLoot" && (changes.different || changes.exhausted()) {
		return false
	}
	if step == "CloseLoot" && changes.gone != (seen.Kind == "nextCard") {
		return false
	}
	if seen.Kind != "observe" {
		if seen.Next != nil {
			// A map selection replaces the journal. Keep the live deadline and
			// count until the successor is actually issued.
			seen.Next.Close = s.Close
			if seen.Box != arg.Box || seen.InputIdentity == "" || seen.InputIdentity != s.identity(step, seen.evidence) {
				return false
			}
			serial, err := strconv.ParseUint(seen.InputIdentity, 10, 64)
			if err != nil {
				return false
			}
			s.Request = nil
			seen.Next.Request = &request{Serial: serial, Step: step, Before: s, Target: seen.evidence, EventPick: seen.EventPick}
		}
		ok := seen.input(ctx, task, step, cfg.Target, changes.gone, func(now int64) {
			if !task.Stopping() && seen.Origin.crossed(arg.TaskID, arg.CurrentTaskName, s.Close, now) {
				if !v.target.arm(ctx, seen.Origin) {
					log.Warn().Str("step", step).Msg("关窗跨轮未能恢复原候选列表")
				}
			}
		})
		if ok && (step != "CloseLoot" || seen.Kind == "nextCard") {
			v.target.progress(arg.TaskID)
		}
		if ok && step == "Again" && s.Settled {
			v.target.releaseSettlement(arg.TaskID)
		}
		if ok && step == "CloseLoot" && seen.Next.Close.Delivered {
			v.target.checkGap(ctx, task, arg.TaskID, cfg, seen.Next)
		}
		return ok
	}
	f := capture(ctx, task)
	if f == nil {
		return false
	}
	if step == "Fighting" {
		v.target.loadMotion(arg.TaskID, &s)
	}
	p := f.evaluate(step, cfg, &s)
	// JumpBack only observes the battle or event text. A transition between frames is
	// normal here. Keep the old deadline and let the caller inspect the result.
	if (step == "Fighting" || step == "ReadEvent") && !f.invalid && !seen.same(p) {
		return !task.Stopping()
	}
	if f.invalid || !seen.sameForStep(step, p) || !f.inputClear() || task.Stopping() {
		log.Warn().Str("step", step).Interface("before", seen.Box).Interface("after", p.Box).Int("value", p.Value).Int("change", diff(p.Picture, seen.Picture)).Msg("目标改变或前景遮挡，取消输入")
		return false
	}
	if step == "CostFailed" {
		log.Error().Int64("task_id", arg.TaskID).Str("hero", s.Party[s.Slot]).Msg("次元探查队伍费用超限，无可用替补，已退回职业卡")
		maafocus.Print(ctx, i18n.T("exploration.costExceeded", s.Party[s.Slot]))
		return false
	}
	handoff := s.handoff(step)
	if !save(ctx, s) || task.Stopping() {
		return false
	}
	if handoff {
		v.target.progress(arg.TaskID)
	}
	if step == "Fighting" {
		t := v.target
		t.mu.Lock()
		if t.motion == nil {
			t.motion = make(map[int64]sample)
		}
		t.motion[arg.TaskID] = s.Motion
		t.mu.Unlock()
	} else {
		log.Info().Str("step", step).Str("route", s.Route).Int("clears", s.Clears).Int("target", cfg.Target).Interface("box", p.Box).Str("kind", p.Kind).Int("value", p.Value).Msg("次元探查复核通过")
	}
	return true
}

// A short gap between cards may end during post_wait_freezes.
func (t *target) checkGap(ctx *maa.Context, task *maa.Tasker, id int64, cfg settings, s *journal) {
	if f := capture(ctx, task); f != nil && f.inputClear() {
		current := *s
		p := f.reward("CloseLoot", cfg, &current)
		if !f.invalid && !task.Stopping() {
			t.observeCard(id, p)
		}
	}
}

func (p *candidate) selectChoice(step string, i int) bool {
	if i < 0 || i >= len(p.Choices) {
		return false
	}
	p.Box = p.Choices[i]
	p.Next.Choice = p.Box
	if step == "PickDeparture" {
		// departure concatenates one portrait per choice from the second frame.
		if len(p.Picture) == 0 || len(p.Picture)%len(p.Choices) != 0 {
			return false
		}
		size := len(p.Picture) / len(p.Choices)
		p.Next.Portrait = p.Picture[i*size : (i+1)*size]
		p.Next.Departure = append(p.Next.Departure, p.Box)
	}
	return true
}

func (p candidate) input(ctx *maa.Context, task *maa.Tasker, step string, target int, gone bool, onExpired func(int64)) bool {
	if p.Next == nil || p.Box == (box{}) {
		log.Warn().Str("step", step).Bool("called", false).Msg("缺少有效复拍结果，禁止输入")
		return false
	}
	s := p.Next
	if step == "ChooseEvent" && !p.eventReady(time.Now().Unix()) {
		return false
	}
	action := "Tap"
	if step == "ScrollForward" || step == "ScrollBack" {
		action = step + "List"
	}

	if task.Stopping() {
		return false
	}
	now := time.Now().UnixMilli()
	if s.Close.expired(now) {
		if onExpired != nil {
			onExpired(now)
		}
		return false
	}
	if !p.Retry && step == "CloseLoot" {
		if p.Kind == "nextCard" {
			if !s.Close.beginCard(p.Card, now, gone) {
				return false
			}
		} else if !s.Close.issue(p.Card, now) {
			return false
		}
	}
	if task.Stopping() {
		return false
	}
	started := time.Now()
	if (step == "EventRank" || step == "BattleRank" || step == "BattleLoot") && s.eventExpired(started.Unix()) {
		log.Warn().Int64("task_id", p.taskID).Str("step", step).Bool("called", false).Msg("复拍跨过事件时限，停止输入")
		return false
	}
	d, err := ctx.RunAction(prefix+action, p.Box, "")
	completed := time.Now()
	delivered := err == nil && d != nil && d.Success
	log.Info().Int64("task_id", p.taskID).Str("step", step).Str("route", s.Route).Int("clears", s.Clears).Int("target", target).
		Interface("box", p.Box).Str("kind", p.Kind).Int("value", p.Value).Bool("called", true).
		Bool("driver_ok", delivered).Int64("action_ms", completed.Sub(started).Milliseconds()).Msg("次元探查已调用动作，业务结果由后继画面确认")
	s.recordDelivery(step, delivered)
	if p.Retry {
		// The original proposal is already committed. In particular, another
		// attempt must never advance the slot, event or credit a second run.
		if step == "CloseLoot" {
			s.Close.Delivered = delivered
		}
		return afterInput(step, s.Pending, d, err) && (!s.Request.OnlyResult || save(ctx, *s))
	}
	switch step {
	case "Buy":
		s.Payment = true
		s.Results = rewardSequence{Opened: true}
	case "TakeLoot":
		if s.Claimed && s.Route != "Supply" {
			s.Results = rewardSequence{Opened: true}
		}
	case "CancelPurchase":
		s.Cancel = true
	}
	if step == "CloseLoot" {
		s.Close.receipt(completed.UnixMilli(), delivered)
		log.Info().Int("card", len(s.Close.Previous)+1).Int64("deadline", s.Close.Deadline).Msg("次元探查已请求关闭奖励卡")
	} else {
		s.Close = lootClose{}
	}
	return afterInput(step, s.Pending, d, err) && save(ctx, *s)
}

func afterInput(step string, pending bool, d *maa.ActionDetail, err error) bool {
	if err != nil || d == nil || !d.Success {
		// Never commit a proposed discard authorization on an uncertain input.
		if step == "SkipTicket" || (step == "ContinueBattle" || step == "CompletedRank") && pending {
			log.Warn().Err(err).Str("step", step).Msg("跳过招募券的动作结果不明，停止任务，不确认放弃奖励")
			return false
		}
		switch step {
		case "LeaveSupply", "ConfirmSupply":
			log.Warn().Err(err).Str("step", step).Msg("补给离开操作结果不明，停止任务，不再确认")
			return false
		case "ScrollForward", "ScrollBack":
			log.Warn().Err(err).Str("step", step).Msg("招募滑动结果不明，停止搜索，不触发替补")
			return false
		case "ExecuteDeparture":
			log.Warn().Err(err).Str("step", step).Msg("离队执行结果不明，停止任务，不代确认")
			return false
		case "SkipStory":
			log.Warn().Err(err).Str("step", step).Msg("跳过剧情的动作结果不明，停止任务，不代确认")
			return false
		}
		log.Warn().Err(err).Str("step", step).Msg("动作结果不明，只等待原回执")
	}
	return true
}

func (f *frame) evaluate(k string, c settings, s *journal) evidence {
	// 日切后优先继续原局。只有新开页通过 settlement 的关卡、按钮和遮挡复核，
	// 才能提交新局记录。沿用已完成次数，输入身份仍由原请求计算。
	if k == "Start" && c.Started && !s.Settled {
		if entry, err := f.ctx.GetAnchor("ExploreDateEntry"); err == nil && entry == prefix+"Date" {
			if f.has("ResumeRunSource") || f.invalid {
				return evidence{}
			}
			c.dateStart = true
			*s = journal{Clears: s.Clears, Party: [4]string{c.Knight, c.Warrior, c.SoulWeaver, c.Thief}}
		}
	}
	if k == "ResumeRoom" {
		if c.Started {
			return evidence{}
		}
		// A cold start has no original price. Recognize the investment dialog only
		// to return to the shelf. Buy still requires a verified OpenOffer.
		if f.has("Investment") && f.has("ShopInvestmentConfirmItem") {
			s.Route = "Shop"
			p := mark()
			p.Role = 6
			p.Picture = f.sample(box{480, 300, 320, 115})
			return p
		}
		if f.has("Modal") {
			return evidence{}
		}
		p := mark()
		switch {
		case f.has("BattleUi") && !f.has("BattleOverlay"):
			s.Battle = time.Now().Unix()
			s.Progress = s.Battle
			p.Role = 1
		case f.restMenu(true).valid:
			s.Route = "Rest"
			p.Role = 2
		case f.shopLeave() != (box{}):
			s.Route = "Shop"
			p.Role = 3
		case f.has("EventContinue") && f.has("EventRankMark") && f.has("EventRankFrame") && f.has("RankCard"):
			s.Route = "Event"
			s.EventStart = time.Now().Unix()
			p.Role = 5
		case f.has("EventSide") && !f.has("EventContinue") && !f.has("Tray") && !f.has("CloseCard"):
			s.Route = "Event"
			s.EventStart = time.Now().Unix()
			p.Role = 4
		default:
			return evidence{}
		}
		return p
	}
	if k == "ResumeSupply" {
		if c.Started {
			return evidence{}
		}
		return f.resumeSupply()
	}
	if s.Close.OnlyResult && !s.Close.Requested {
		switch k {
		case "Fill", "Consume", "ExecuteDeparture", "ConfirmDeparture", "Discard", "CancelWarning", "SupplyLoot":
			return evidence{}
		}
	}
	if s.Close.Round > 0 && k != "CloseLoot" && k != "Stalled" && k != "SupplyPopup" && f.has("EventLootClose") {
		return evidence{} // Never act on the page behind a pending card.
	}
	if s.Route == "Shop" && s.Payment {
		// Shared popup nodes cannot authorize a battle, event, or map tap while
		// the investment still needs its outcome on the shelf.
		switch k {
		case "PurchaseShelf", "CheckBalance", "ClosePurchase", "CloseLoot", "SupplyPopup", "ExitShop", "ExitBought", "ConfirmExit":
		case "Map":
			if s.Request == nil || (s.Request.Step != "ExitShop" && s.Request.Step != "ExitBought" && s.Request.Step != "ConfirmExit") {
				return evidence{}
			}
		default:
			return evidence{}
		}
	}
	if s.Route == "Supply" && (s.Supply.Opened || s.Supply.leaving()) {
		// The shared reward nodes also have battle and event successors.
		// A supply claim must never authorize one of those inputs.
		switch k {
		case "Map", "ReadLoot", "PickLoot", "TakeLoot", "SupplyLoot", "SupplyPopup", "CloseLoot", "LeaveSupply", "ConfirmSupply":
		default:
			return evidence{}
		}
		switch k {
		case "Map", "SupplyLoot", "LeaveSupply":
			if f.has("LootChoice") {
				return evidence{}
			}
			fallthrough
		case "ReadLoot", "PickLoot", "TakeLoot":
			if f.has("Modal") || f.has("LevelPopup") || f.has("RankResult") || f.has("EventLootClose") {
				return evidence{}
			}
		}
		if k == "SupplyPopup" && f.has("EventLootClose") {
			if card := f.visibleCard(); card.same(card) {
				return evidence{}
			}
		}
	}
	if s.eventExpired(time.Now().Unix()) && k != "Map" {
		return evidence{}
	}
	if k == "Map" || k == "ResumeMap" {
		return f.route(s)
	}
	if k == "Start" || k == "Again" || k == "Finish" || k == "Score" || k == "Defeat" {
		return f.settlement(k, c, s)
	}
	if strings.HasPrefix(k, "Enter") {
		return f.detail(k, s)
	}
	switch k {
	case "BeginBattle", "Auto", "Fighting", "Stalled", "SkipStory", "ConfirmStory":
		return f.combat(k, c, s)
	case "ContractCard", "ChooseTheme", "OpenSlot", "FilterList", "SelectElement", "CloseFilter", "ScrollForward", "ScrollBack", "PickHero", "Hire", "Fallback", "CostReturn", "CostFailed", "Join":
		return f.recruit(k, c, s)
	case "OpenOffer", "Buy", "CancelPurchase", "PurchaseShelf", "CheckBalance", "ExitShop", "ExitBought", "ConfirmExit", "ClosePurchase":
		return f.shop(k, c, s)
	case "ReadEvent", "ChooseEvent", "Narration", "CancelWarning", "PickDeparture", "ExecuteDeparture", "ConfirmDeparture", "Fill", "Consume":
		return f.event(k, s)
	default:
		return f.reward(k, c, s)
	}
}

func (s *journal) eventExpired(now int64) bool {
	return s.EventStart > 0 && (now-s.EventStart >= 1200 || s.Steps >= 100)
}
