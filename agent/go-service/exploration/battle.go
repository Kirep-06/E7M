package exploration

import "time"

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
		if !f.has("Summary") || f.has("Modal") || f.has("Defeated") {
			break
		}
		count := f.number("BossCount")
		if !s.closeRound(count) {
			break
		}
		return evidence{Box: f.find("SummaryClose"), Value: count, Picture: f.sample(box{180, 555, 915, 96})}
	default:
		if !f.has("Home") || !f.active() || f.has("Modal") || !f.has("InBusinessInputClear") {
			break
		}
		if k == "Start" {
			// Only lobby navigation selects a default stage. A direct start
			// keeps the player's choice. Recheck on the final capture too.
			visits, err := f.ctx.GetHitCount("__ExploreOpenPortal")
			if err != nil || visits > 0 && !f.has("StageOne") {
				return evidence{}
			}
			if s.Settled || s.Clears != 0 || s.Route != "" {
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

func (s *journal) battleExpired(now int64) bool {
	return s.Battle > 0 && (now-s.Battle >= 1200 || now-s.Progress >= 90)
}

func (s *journal) canTryAuto(now int64) bool {
	return s.Battle > 0 && !s.Auto && now-s.Progress >= 12 && !s.battleExpired(now)
}

func (f *frame) combat(k string, s *journal) evidence {
	now := time.Now().Unix()
	switch k {
	case "BeginBattle":
		if s.Battle != 0 || !f.active() || !f.has("Setup") || f.has("Modal") {
			break
		}
		s.Battle = now
		s.Progress = now
		s.Motion = nil
		s.Auto = false
		s.Claimed = false
		s.Ranked = false
		s.Continued = false
		return tap(f.find("StartFight"))
	case "SkipStory":
		if s.Story || !f.has("Story") || f.has("Modal") {
			break
		}
		a, b := f.find("Skip"), f.find("StoryHistory")
		if a[0]-b[0] < 175 || a[0]-b[0] > 210 || abs(a[1]-b[1]) > 12 {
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
		if s.Battle == 0 || !f.has("BattleUi") || f.has("BattleOverlay") {
			break
		}
		view := f.sample(box{90, 100, 1100, 450})
		if diff(view, s.Motion) >= 8 {
			s.Progress = now
			s.Motion = view
		}
		if k == "Fighting" {
			return mark()
		}
		if s.canTryAuto(now) && f.has("AutoOff") && !f.has("AutoControls") {
			s.Auto = true
			return tap(f.find("AutoOff"))
		}
	}
	return evidence{}
}
