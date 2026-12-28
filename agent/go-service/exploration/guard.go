package exploration

import (
	"encoding/json"
	"math/rand/v2"
	"reflect"
	"slices"
	"strings"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type verify struct{ target *target }

var _ maa.CustomRecognitionRunner = (*target)(nil)
var _ maa.CustomActionRunner = (*verify)(nil)

type settings struct {
	Target                                             int
	Knight, Warrior, SoulWeaver, Thief                 string
	KnightRank, WarriorRank, SoulWeaverRank, ThiefRank int
	Fallback, Shop                                     bool
	Journal                                            string
}
type journal struct {
	Clears                              int
	Defeat, Settled, Success            bool
	Party                               [4]string
	Hired, Slot, Swipes                 int
	Route                               string
	Battle, Progress                    int64
	Motion                              sample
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
	Payment, Cancel                     investmentPayment
	CancelTarget                        *evidence
}

// Evidence is compared across all captures. Select only after the entire
// candidate set has been revalidated. A missed action never rewinds the graph.
type evidence struct {
	signature string // compared during recognition, including the post-draw capture
	anchor    box    // raw detected control when Box is a derived tap area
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
	if a.Kind == "observe" {
		return a.same(b) && slices.Equal(a.Refs, b.Refs)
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
	if err == nil && c.Journal != "" {
		err = json.Unmarshal([]byte(c.Journal), &s)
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
		err = ctx.OverridePipeline(map[string]any{root: map[string]any{"attach": map[string]any{"Journal": string(data)}}})
	}
	if err != nil {
		log.Error().Err(err).Msg("无法记录次元探查回执")
		return false
	}
	return true
}

// Next is tentative. Only the action can commit it after issuing the input.
type candidate struct {
	evidence
	first     *evidence
	EventPick int         `json:",omitempty"` // one-based, only after the final capture
	Next      *journal    `json:",omitempty"`
	Origin    *lootOrigin `json:",omitempty"`
}

func capture(ctx *maa.Context, task *maa.Tasker) *frame {
	if task == nil || task.Stopping() {
		return nil
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return nil
	}
	job, err := ctrl.PostScreencap()
	if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
		return nil
	}
	img, err := ctrl.CacheImage()
	if err != nil || img == nil || img.Bounds().Dx() != 1280 || img.Bounds().Dy() != 720 {
		return nil
	}
	return &frame{ctx: ctx, img: img}
}

func supplyMenuStep(step string) bool {
	return step == "SupplyLoot" || step == "LeaveSupply"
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
	} else if step == "ChooseEvent" || step == "Narration" || step == "ScrollForward" || step == "ScrollBack" || step == "CloseLevel" {
		// A new caption or a settling list requires another full observation.
		return true
	}
	return false
}

func (t *target) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil || arg.Img == nil || arg.Img.Bounds().Dx() != 1280 || arg.Img.Bounds().Dy() != 720 || t.blocked(arg.TaskID) {
		return nil, false
	}
	cfg, s, ok := load(ctx)
	if !ok {
		return nil, false
	}
	f := frame{ctx: ctx, img: arg.Img}
	step := strings.TrimPrefix(arg.CurrentTaskName, prefix)
	if step == "ResumeLoot" {
		if t.recoveryMatch(arg.TaskID) {
			return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"Kind":"recover"}`}, true
		}
		return nil, false
	}
	changes := t.changes(arg.TaskID)
	due := s.Close.expired(time.Now().UnixMilli()) || changes.exhausted() && !s.Close.OnlyResult
	if step == "ObserveLoot" {
		if due || s.Close.OnlyResult && s.Close.Attempts == 0 {
			return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"Kind":"observe"}`}, true
		}
		return nil, false
	}
	if due && step != "Stalled" || step == "CloseLoot" && (changes.different || s.Close.OnlyResult) {
		return nil, false
	}
	closing := s.Close.Attempts > 0
	first := s
	p := candidate{evidence: f.evaluate(step, cfg, &first)}
	if step == "CloseLoot" && closing && !f.invalid && f.has("InBusinessInputClear") && !t.observeCard(arg.TaskID, p.evidence) {
		return nil, false
	}
	if f.invalid || p.Kind == "unready" && s.Close.Attempts == 0 {
		t.invalidate(arg.TaskID, arg.CurrentTaskName)
	}
	if f.invalid || p.Box == (box{}) || !f.has("InBusinessInputClear") {
		return nil, false
	}
	if step == "ResumeSupply" {
		// Stay in the entry list on a changing room. No action, including a
		// fallback start on the shared old screenshot, may consume this round.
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
		current := fresh.resumeSupply()
		if !p.same(current) || !fresh.has("InBusinessInputClear") || fresh.invalid || task.Stopping() {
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
		checks := 1
		searching := s.searching(step)
		if searching {
			checks = 2
		} else if eventRound > 0 || step == "CloseLoot" || step == "Buy" || step == "CancelPurchase" || s.Close.OnlyResult || supplyMenuStep(step) {
			// EAB _guarded_tap and _dismiss_popup both require two observations
			// one poll apart, plus another capture immediately before input.
			if task == nil || !waitLoot(500*time.Millisecond, task.Stopping) {
				return nil, false
			}
			checks++
		}
		var pick eventDraw
		for i := range checks {
			// EAB counts three consecutive missing observations, including
			// the initial one, before each swipe or search exhaustion.
			if searching && (task == nil || !waitLoot(300*time.Millisecond, task.Stopping)) {
				t.invalidate(arg.TaskID, arg.CurrentTaskName)
				return nil, false
			}
			fresh := capture(ctx, task)
			if fresh == nil {
				p.Next = nil
				break
			}
			next := s
			now := fresh.evaluate(step, cfg, &next)
			clear := fresh.has("InBusinessInputClear")
			valid := !fresh.invalid && !task.Stopping()
			if step == "CloseLoot" && closing && valid && clear && !t.observeCard(arg.TaskID, now) {
				now.Box = box{}
			}
			if p.cancelOnTransition(step, now, next, valid, clear) {
				if step == "CloseLoot" && clear && (i == 1 || now.Kind == "otherCard") && !s.Close.expired(time.Now().UnixMilli()) {
					t.changed(arg.TaskID, closing && p.Kind != "nextCard", now.Kind == "otherCard", i == 1)
				}
				t.invalidate(arg.TaskID, arg.CurrentTaskName)
				log.Info().Str("step", step).Msg("复拍目标消失或遮挡，取消旧候选，等待原列表重新识别")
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
	data, err := json.Marshal(p)
	if err != nil {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: p.Box, Detail: string(data)}, true
}

func (v *verify) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if arg == nil || arg.RecognitionDetail == nil || arg.RecognitionDetail.Results == nil || arg.RecognitionDetail.Results.Best == nil {
		return false
	}
	old, ok := arg.RecognitionDetail.Results.Best.AsCustom()
	var seen candidate
	if !ok || json.Unmarshal([]byte(old.Detail), &seen) != nil {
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
	step := strings.TrimPrefix(arg.CurrentTaskName, prefix)
	if step == "Buy" && (seen.Next == nil || seen.Next.Payment != s.Payment ||
		s.Route != "Shop" || !cfg.Shop || s.Price != 50 || seen.Value != s.Price ||
		s.Offer < s.Price || seen.Next.Offer != s.Offer || seen.Kind != "Investment") {
		return false
	}
	if step == "ResumeSupply" {
		return cfg.Journal == "" && s.resumeSupply(seen) && !task.Stopping() && save(ctx, s)
	}
	if step == "ResumeLoot" {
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
		if ok && step == "CloseLoot" && seen.Next.Close.RetryAt > 0 {
			// A short gap between cards may end during post_wait_freezes.
			// This capture is read-only, and never replaces the regular guards.
			if f := capture(ctx, task); f != nil && f.has("InBusinessInputClear") {
				p := f.reward(step, cfg, seen.Next)
				if !f.invalid && !task.Stopping() {
					v.target.observeCard(arg.TaskID, p)
				}
			}
		}
		return ok
	}
	f := capture(ctx, task)
	if f == nil {
		return false
	}
	p := f.evaluate(step, cfg, &s)
	// JumpBack only observes the battle or event text. A transition between frames is
	// normal here. Keep the old deadline and let the caller inspect the result.
	if (step == "Fighting" || step == "ReadEvent") && !f.invalid && !seen.same(p) {
		return !task.Stopping()
	}
	if f.invalid || !seen.sameForStep(step, p) || !f.has("InBusinessInputClear") || task.Stopping() {
		log.Warn().Str("step", step).Interface("before", seen.Box).Interface("after", p.Box).Int("value", p.Value).Int("change", diff(p.Picture, seen.Picture)).Msg("目标改变或前景遮挡，取消输入")
		return false
	}
	handoff := s.handoff(step)
	if !save(ctx, s) || task.Stopping() {
		return false
	}
	if handoff {
		v.target.progress(arg.TaskID)
	}
	if step != "Fighting" {
		log.Info().Str("step", step).Str("route", s.Route).Int("clears", s.Clears).Int("target", cfg.Target).Interface("box", p.Box).Str("kind", p.Kind).Int("value", p.Value).Msg("次元探查复核通过")
	}
	return true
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
		log.Warn().Str("step", step).Msg("复拍失败、目标冲突或任务停止，禁止输入")
		return false
	}
	s := p.Next
	if step == "ChooseEvent" && !p.eventReady(time.Now().Unix()) {
		return false
	}
	if step == "PickDeparture" {
		if len(p.Choices) == 0 || !p.selectChoice(step, rand.IntN(len(p.Choices))) {
			return false
		}
	}
	action := "Tap"
	if step == "ScrollForward" || step == "ScrollBack" {
		action = step + "List"
	}
	log.Info().Str("step", step).Str("route", s.Route).Int("clears", s.Clears).Int("target", target).Interface("box", p.Box).Str("kind", p.Kind).Int("value", p.Value).Msg("次元探查复核通过")
	if task.Stopping() {
		return false
	}
	now := time.Now().UnixMilli()
	if s.Close.expired(now) {
		onExpired(now)
		return false
	}
	if step == "CloseLoot" {
		if p.Kind == "nextCard" {
			if !s.Close.beginCard(p.Card, now, gone) {
				return false
			}
		} else if !s.Close.issue(p.Card, now) {
			return false
		}
	}
	if step == "CancelPurchase" && !s.Cancel.ready(now) || step == "Buy" && !s.Payment.ready(now) {
		return false
	}
	d, err := ctx.RunAction(prefix+action, p.Box, "")
	if step == "Buy" {
		s.Payment.issued(time.Now().UnixMilli(), err == nil && d != nil && d.Success)
	} else if step == "CancelPurchase" {
		if s.CancelTarget == nil {
			s.CancelTarget = &p.evidence
		}
		s.Cancel.issued(time.Now().UnixMilli(), err == nil && d != nil && d.Success)
	}
	if step == "SupplyLoot" && err == nil && d != nil && d.Success {
		s.Supply.RetryAt = time.Now().UnixMilli() + 3000
	}
	if step == "CloseLoot" {
		s.Close.receipt(time.Now().UnixMilli(), err == nil && d != nil && d.Success)
		log.Info().Int("card", len(s.Close.Previous)+1).Int("attempts", s.Close.Attempts).Int64("deadline", s.Close.Deadline).Msg("次元探查已请求关闭奖励卡")
	} else {
		s.Close = lootClose{}
	}
	return afterInput(step, s.Pending, d, err) && save(ctx, *s)
}

func afterInput(step string, pending bool, d *maa.ActionDetail, err error) bool {
	if err != nil || d == nil || !d.Success {
		// Never commit a proposed discard authorization on an uncertain input.
		if step == "SkipTicket" || step == "ContinueBattle" && pending {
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
	if k == "ResumeSupply" {
		if c.Journal != "" {
			return evidence{}
		}
		return f.resumeSupply()
	}
	if s.Close.OnlyResult && s.Close.Attempts == 0 {
		switch k {
		case "Fill", "Consume", "ExecuteDeparture", "ConfirmDeparture", "Discard", "CancelWarning", "SupplyLoot":
			return evidence{}
		}
	}
	if s.Close.Round > 0 && k != "CloseLoot" && k != "Stalled" && k != "SupplyPopup" && f.has("EventLootClose") {
		return evidence{} // Never act on the page behind a pending card.
	}
	if s.Route == "Supply" && (s.Supply.Opens > 0 || s.Supply.leaving()) {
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
	if s.EventStart > 0 && (time.Now().Unix()-s.EventStart >= 1200 || s.Steps >= 100) && k != "Map" {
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
		return f.combat(k, s)
	case "ContractCard", "ChooseTheme", "OpenSlot", "FilterList", "SelectElement", "CloseFilter", "ScrollForward", "ScrollBack", "PickHero", "Hire", "Fallback", "Join":
		return f.recruit(k, c, s)
	case "OpenOffer", "Buy", "CancelPurchase", "CheckBalance", "ExitShop", "ExitBought", "ConfirmExit", "ClosePurchase":
		return f.shop(k, c, s)
	case "ReadEvent", "ChooseEvent", "Narration", "CancelWarning", "PickDeparture", "ExecuteDeparture", "ConfirmDeparture", "Fill", "Consume":
		return f.event(k, s)
	default:
		return f.reward(k, c, s)
	}
}
