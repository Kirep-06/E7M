package exploration

import (
	"time"

	"e7m/agent/go-service/pkg/battleauto"
)

func (s *journal) closeRound(bosses int) bool {
	if s.Settled || bosses < 0 || bosses > 3 {
		return false
	}
	s.Settled = true
	s.Success = !s.Defeat && bosses == 3
	return true
}
func (s *journal) credit() bool {
	if !s.Settled {
		return false
	}
	if s.Success {
		s.Clears++
	}
	*s = journal{Clears: s.Clears}
	return true
}

// 国服次元主页的主按钮下半部较暗，仅在该页面取紫色上沿。
func (f *frame) homeButtonActive(c settings) bool {
	if c.CNLayout {
		return f.light(box{945, 627, 68, 18}) >= 54
	}
	return f.active()
}

func (f *frame) settlement(k string, c settings, s *journal) evidence {
	switch k {
	case "Defeat":
		if s.Defeat {
			break
		}
		// 与 DefeatCrest 同序。两个模板可能命中同一徽章，不能合并后按两个目标拒绝。
		// find 遇到多目标会使本帧失效，只有确实未命中时才尝试另一种背景。
		a := f.find("DefeatMark")
		if a == (box{}) && !f.invalid {
			a = f.find("DefeatElite")
		}
		if a == (box{}) {
			break
		}
		b := f.find("DefeatOrnament")
		if b == (box{}) && !f.invalid {
			b = f.find("DefeatOrnamentElite")
		}
		if abs(b[0]-a[0]+72) > 4 || abs(b[1]-a[1]-98) > 4 || f.has("Modal") {
			break
		}
		s.Defeat = true
		return tap(a)
	case "Score":
		closeBox := f.summaryClose()
		if closeBox == (box{}) || f.has("Modal") || f.has("Defeated") {
			break
		}
		count, ok := s.score(func() int { return f.number("BossCount") })
		if !ok {
			break
		}
		return evidence{Box: closeBox, Value: count, Picture: f.sample(box{180, 555, 915, 96})}
	default:
		if !f.has("Home") || !f.homeButtonActive(c) || f.has("Modal") || !f.inputClear() {
			break
		}
		if k == "Start" {
			// Only lobby navigation selects a default stage. A direct start
			// keeps the player's choice. Recheck on the final capture too.
			visits, err := f.ctx.GetHitCount("__ExploreOpenPortal")
			if err != nil || visits > 0 && !f.has("StageOne") {
				return evidence{}
			}
			if s.Settled || s.Clears >= c.Target || s.Clears != 0 && !c.dateStart || s.Route != "" {
				break
			}
		} else {
			if !s.credit() {
				break
			}
			if k == "Finish" && s.Clears >= c.Target {
				return mark()
			}
			if k != "Again" || s.Clears >= c.Target {
				break
			}
		}
		// Keep the currently selected stage, including direct starts on a
		// stage other than the lobby default. Use the existing stage label ROI.
		return evidence{Box: f.find("StartButton"), Picture: f.sample(box{960, 568, 100, 48})}
	}
	return evidence{}
}

// Keep the two RGB strips out of the serialized journal and recognition logs.
// Only a committed Fighting observation replaces the immutable reference.
func (t *target) loadMotion(id int64, s *journal) {
	if !s.HasMotion {
		return
	}
	t.mu.Lock()
	s.Motion = t.motion[id]
	t.mu.Unlock()
}

// EAB node_observer.py progress_signature excludes skill and battlefield animations.
func (f *frame) battleSignature() sample {
	view := make(sample, 0, 3*(72*375+280*35))
	for _, area := range []box{{0, 115, 72, 375}, {205, 628, 280, 35}} {
		for y := area[1]; y < area[1]+area[3]; y++ {
			for x := area[0]; x < area[0]+area[2]; x++ {
				r, g, b := f.rgb(x, y)
				view = append(view, byte(r), byte(g), byte(b))
			}
		}
	}
	return view
}

func (s *journal) observeBattle(view sample, now int64) {
	// EAB _battle: the first frame after a story is a new reference,
	// not evidence of progress or permission to toggle auto again.
	if s.Story {
		if s.Battle == 0 {
			s.Battle = now
			s.ProgressHits = 0
		}
		s.Story = false
		s.Motion = nil
	}
	if len(s.Motion) == len(view) {
		total := 0
		for i, v := range view {
			total += abs(int(v) - int(s.Motion[i]))
		}
		if total <= 8*len(view) {
			return
		}
		s.ProgressHits++
	}
	s.HasMotion = true
	s.Progress = now
	s.Motion = view
}

// Only a confirmed reward or return to the event ends a battle. Story and
// network interruptions keep both the attempted toggle and the progress count.
func (s *journal) endBattle() {
	s.Battle = 0
	s.Auto = false
	s.ProgressHits = 0
}

func (s *journal) battleExpired(now int64) bool {
	return s.Battle > 0 && (now-s.Battle >= 1200 || !s.Story && now-s.Progress >= 90)
}

func (s *journal) canTryAuto(now int64) bool {
	return s.Battle > 0 && !s.Story && !s.Auto && s.ProgressHits < 2 && now-s.Progress >= 12 && !s.battleExpired(now)
}

func (c settings) storyButtonsAligned(skip, history box) bool {
	if abs(skip[1]-history[1]) > 12 {
		return false
	}
	dx := skip[0] - history[0]
	if c.CNLayout {
		return dx >= 150 && dx <= 160
	}
	return dx >= 175 && dx <= 210
}

func (f *frame) combat(k string, c settings, s *journal) evidence {
	now := time.Now().Unix()
	switch k {
	case "BeginBattle":
		if s.Battle != 0 || !f.active() || !f.has("Setup") || f.has("Modal") {
			break
		}
		s.Battle = now
		s.Story = false
		s.Progress = now
		s.Motion = nil
		s.HasMotion = false
		s.ProgressHits = 0
		s.Claimed = false
		s.Ranked = false
		s.Continued = false
		return tap(f.find("StartFight"))
	case "SkipStory":
		if s.Story || !f.has("Story") || f.has("Modal") {
			break
		}
		a, b := f.find("Skip"), f.find("StoryHistory")
		if !c.storyButtonsAligned(a, b) {
			break
		}
		s.Story = true
		return tap(a)
	case "ConfirmStory":
		if s.Story && f.has("SkipQuestion") && !f.has("DiscardPrompt") && !f.has("ExitPrompt") && !f.has("BuyTitle") {
			return evidence{Box: f.find("Confirm"), Choices: []box{f.find("Cancel"), f.find("StoryPrompt")}}
		}
	case "Stalled":
		if s.battleExpired(now) {
			return mark()
		}
	case "Fighting", "Auto":
		if (s.Battle == 0 && !s.Story) || !f.has("BattleUi") || f.has("BattleOverlay") {
			break
		}
		s.observeBattle(f.battleSignature(), now)
		// The skill bar can appear after the manual controls disappear.
		if f.invalid {
			break
		}
		on, valid := battleauto.Check(f.ctx, f.img, "")
		if k == "Fighting" {
			return mark()
		}
		if !valid {
			f.invalid = true
			break
		}
		if on {
			break
		}
		if s.canTryAuto(now) {
			if off := f.read("AutoOff"); off != nil && !f.has("AutoControls") {
				s.Auto = true
				s.Progress = now
				return tap(f.unique(off))
			}
		}
	}
	return evidence{}
}
