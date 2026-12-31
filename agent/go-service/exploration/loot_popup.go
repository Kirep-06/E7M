package exploration

import (
	"slices"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Item and hero cards share the same close control. Hero portraits animate,
// so use the lower name and stars for identity verification.
type lootCard struct {
	Art, Name, Text sample
}

func (a lootCard) same(b lootCard) bool {
	stable := func(x, y sample) bool { return diff(x, y) < 8 && similar(x, y) }
	return stable(a.Art, b.Art) && stable(a.Name, b.Name) &&
		(len(a.Text) == 0 && len(b.Text) == 0 || stable(a.Text, b.Text))
}

// EAB exploration.py _settle_reward_popups closes at most three layers in
// one sequence. A different popup acknowledges the old one. Repeating a
// frame cannot renew its action, even on a JumpBack or network interruption.
type rewardSequence struct {
	Opened         bool
	Layers, Groups int
	Last           string
}

func (r *rewardSequence) layer(kind string, nextCard bool) bool {
	if !r.Opened || r.Layers >= 3 || r.Groups >= 4 || kind == r.Last && !(kind == "CloseLoot" && nextCard) {
		return false
	}
	r.Layers++
	r.Last = kind
	return true
}

// Only a verified return to the shop ends a sequence. If the fourth outcome
// was also a popup, EAB stops instead of starting a fifth observation.
func (r *rewardSequence) returned() bool {
	if !r.Opened || r.Layers == 0 {
		return false
	}
	r.Groups++
	r.Layers, r.Last = 0, ""
	return r.Groups < 4
}

func (s *journal) rewardLayer(kind string, p evidence) bool {
	if s.Route == "Supply" {
		return s.Supply.layer(kind, p.Card)
	}
	return s.Results.layer(kind, p.Kind == "nextCard")
}

type lootClose struct {
	Card                 lootCard
	Previous             []lootCard
	Requested, Delivered bool
	Deadline             int64
	Round                int
	OnlyResult           bool
	FinalNetwork         bool
}

// Different text alone can be animation. Require distinct names and, for
// two items, distinct illustrations. Hero stars are not an identity.
func (a lootCard) distinct(b lootCard) bool {
	if !a.same(a) || !b.same(b) {
		return false
	}
	if (len(a.Text) == 0) != (len(b.Text) == 0) {
		return true
	}
	if similar(a.Name, b.Name) || diff(a.Name, b.Name) < 8 {
		return false
	}
	return len(a.Text) == 0 || !similar(a.Art, b.Art)
}

func (c lootClose) nextCard(card lootCard) bool {
	return !c.OnlyResult && c.Requested && c.Delivered && len(c.Previous) < 2 &&
		card.distinct(c.Card) && !slices.ContainsFunc(c.Previous, func(old lootCard) bool { return !old.distinct(card) })
}

func (c *lootClose) beginCard(card lootCard, now int64, gone bool) bool {
	if !gone || c.expired(now) || !c.nextCard(card) {
		return false
	}
	*c = lootClose{Previous: append(slices.Clone(c.Previous), c.Card)}
	return c.issue(card, now)
}

func (c lootClose) expired(now int64) bool {
	return c.Round > 0 && now >= c.Deadline
}

// Only a new card can enter the outer graph. The same card (including a
// hero) can only be retried by Repeat against the original request.
func (c lootClose) allows(card lootCard, now int64) bool {
	return !c.OnlyResult && !c.Requested && !c.expired(now) && card.same(card)
}

func (c *lootClose) issue(card lootCard, now int64) bool {
	if !c.allows(card, now) {
		return false
	}
	c.Card, c.Requested = card, true
	return true
}

func (c *lootClose) receipt(now int64, delivered bool) {
	c.Round, c.Deadline, c.Delivered = 1, now+30_000, delivered
}

// Only the observation action can advance a round. The framework's list
// timeout restarts on JumpBack, but this deadline survives those returns.
func (c *lootClose) advance(now int64, resultOnly bool) bool {
	if resultOnly && !c.OnlyResult {
		c.OnlyResult, c.Round = true, 1
	} else if !resultOnly && c.expired(now) && c.Round < 3 {
		c.Round++
	} else {
		return false
	}
	c.Deadline = now + 30_000
	return true
}

func waitLoot(d time.Duration, stopped func() bool) bool {
	end := time.Now().Add(d)
	for !stopped() {
		if left := time.Until(end); left > 0 {
			time.Sleep(min(left, 50*time.Millisecond))
		} else {
			return true
		}
	}
	return false
}

// A final capture can justify another observation group, never an input.
// Check only legal successors on copies so that a transient map or event
// cannot commit state.
func (f *frame) lateLootResult(cfg settings, s journal) bool {
	for _, k := range []string{"PurchaseShelf", "SupplyPopup", "ReadLoot", "LeaveSupply", "BattleRank", "ContinueBattle", "ReadEvent", "ChooseEvent", "Narration", "Map"} {
		next := s
		if f.evaluate(k, cfg, &next).Box != (box{}) && !f.invalid {
			return true
		}
	}
	return false
}

func (c *lootClose) interruptFinal(network bool) bool {
	if !network || c.FinalNetwork || c.Round != 3 || c.OnlyResult {
		return false
	}
	c.FinalNetwork = true
	return true
}

func observeLoot(ctx *maa.Context, task *maa.Tasker, cfg settings, s journal, cancelled bool) bool {
	c := &s.Close
	if !cancelled && !c.expired(time.Now().UnixMilli()) {
		// Before the first click the original parent can have a 30s timeout.
		// Poll only after its own legal successors missed, with no deadline reset.
		return c.OnlyResult && !c.Requested && waitLoot(500*time.Millisecond, task.Stopping)
	}
	only := cancelled
	if !only && c.Round == 3 {
		if c.OnlyResult {
			log.Warn().Msg("奖励后继未稳定，停止次元探查")
			return false
		}
		f := capture(ctx, task)
		if f == nil {
			return false
		}
		if !f.inputClear() {
			// One interrupted final sample. Return to public recovery without
			// renewing the window or authorizing any more taps.
			network := f.has("InNetworkDiamond") || f.has("InNetworkPrompt")
			return !f.invalid && !task.Stopping() && c.interruptFinal(network) && save(ctx, s)
		}
		if f.recognize("EnterGame") != nil {
			// Return to the original candidate list without renewing the reward deadline.
			return !task.Stopping()
		}
		only = f.lateLootResult(cfg, s)
		if !only {
			log.Warn().Msg("奖励关窗末次复核未见合法后继")
			return false
		}
	}
	if !only && !waitLoot(time.Second, task.Stopping) {
		return false
	}
	if task.Stopping() || !c.advance(time.Now().UnixMilli(), only) {
		return false
	}
	log.Info().Int("round", c.Round).Bool("onlyResult", only).Int64("deadline", c.Deadline).Msg("次元探查观察奖励后继")
	return save(ctx, s)
}

// Require visible strokes in each region, not just a high normalized match
// on a darkened close icon. All coordinates refer to the 1280x720 card.
func (f *frame) lit(b box, level, count int) bool {
	for y := b[1]; y < b[1]+b[3]; y += 2 {
		for x := b[0]; x < b[0]+b[2]; x += 2 {
			r, g, v := f.rgb(x, y)
			if r+g+v >= 3*level {
				count--
				if count == 0 {
					return true
				}
			}
		}
	}
	return false
}

func (f *frame) visibleCard() lootCard {
	if !f.lit(box{490, 232, 9, 12}, 120, 3) || !f.lit(box{781, 232, 9, 12}, 120, 3) {
		return lootCard{}
	}
	hero := box{538, 498, 204, 44}
	stars := box{550, 549, 170, 31}
	if f.lit(hero, 185, 20) && f.lit(stars, 135, 20) {
		return lootCard{Art: f.sample(stars), Name: f.sample(hero)}
	}
	icon, name, text := box{518, 125, 244, 141}, box{524, 281, 232, 58}, box{529, 341, 222, 146}
	if !f.lit(icon, 135, 4) || !f.lit(box{538, 290, 204, 42}, 185, 20) || !f.lit(box{538, 347, 204, 120}, 115, 20) {
		return lootCard{}
	}
	return lootCard{Art: f.sample(icon), Name: f.sample(name), Text: f.sample(text)}
}

// Pending checks the live card and the original request against one image.
// Only the visual evidence is shared. Deadlines and card history differ.
type lootControl struct {
	button box
	card   lootCard
}

func (f *frame) lootPopup(c lootClose) evidence {
	if f.invalid {
		return evidence{}
	}
	if f.lootControl == nil {
		buttons := f.all("EventLootClose")
		if len(buttons) == 0 || f.has("RankResultArrow") || f.has("Summary") || f.has("RankResult") || f.has("LevelPopup") || f.invalid {
			return evidence{}
		}
		if len(buttons) != 1 || !f.lit(buttons[0], 90, 5) {
			return evidence{Kind: "unready"}
		}
		f.lootControl = &lootControl{button: buttons[0], card: f.visibleCard()}
	}
	button, card := f.lootControl.button, f.lootControl.card
	if c.Requested {
		if f.has("LootChoice") || f.has("Tray") || f.has("TicketButton") || f.has("EventContinue") {
			return evidence{Kind: "unready"}
		}
		// E16E5A3C 3014: the close control and HUD remain on the same layer,
		// while both borders and both possible title rows have disappeared.
		if c.Delivered && !f.lit(box{490, 232, 9, 12}, 90, 1) && !f.lit(box{781, 232, 9, 12}, 90, 1) &&
			!f.lit(box{524, 281, 232, 58}, 120, 1) && !f.lit(box{538, 498, 204, 44}, 120, 1) &&
			f.lit(box{0, 0, 400, 75}, 80, 10) && f.lit(box{621, 684, 72, 22}, 85, 20) {
			return evidence{Kind: "cardGap"}
		}
		if c.nextCard(card) {
			return evidence{Box: button, Card: card, Kind: "nextCard"}
		}
		if card.same(card) && !c.Card.same(card) {
			return evidence{Kind: "otherCard"}
		}
	}
	if !c.allows(card, time.Now().UnixMilli()) {
		return evidence{Kind: "unready", Card: card}
	}
	return evidence{Box: button, Card: card}
}
