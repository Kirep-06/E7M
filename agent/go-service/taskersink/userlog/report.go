package userlog

// Milestone tracks the last emitted tenth or unlimited ten-minute interval.
type Milestone uint64

// Reached reports the current value once even when several thresholds were
// crossed. The last threshold belongs only to the business summary.
func (m *Milestone) Reached(n, total uint64) bool {
	step := n / 10
	if total != 0 {
		if n >= total {
			return false
		}
		step = n * 10 / total
	}
	if step <= uint64(*m) {
		return false
	}
	*m = Milestone(step)
	return true
}

// Scene transitions span nested navigation, network and startup sub-tasks.
type recovery struct{ network, date, login, blocked bool }

func (s *recovery) action(name string, starting bool) Message {
	if starting {
		switch name {
		case "OpenGameLoginRequired", "SceneLoginRequired":
			if !s.login {
				s.login = true
				return Message{{Text: Text("login"), Style: "failure"}}
			}
		case "OpenGameBlocked":
			if !s.blocked {
				s.blocked = true
				return Message{{Text: Text("blocked"), Style: "failure"}}
			}
		case "StartUpGameWait":
			return Message{{Text: Text("loading")}}
		case "StuckRepairAction":
			return Message{{Text: Text("restart"), Style: "warn"}}
		case "SceneWaitNetworkExit", "SceneArenaWaitNetworkExit", "__ScenePrivateLoginNetworkForeground",
			"__ScenePrivateDiamond", "__ScenePrivateLoginPrompt", "__ScenePrivateLoginNetworkError",
			"__ScenePrivateNetworkWait", "__ScenePrivateRetry", "__ScenePrivateDisconnectClose":
			if !s.network {
				s.network = true
				return Message{{Text: Text("network"), Style: "warn"}}
			}
		case "__ExploreDate", "__WorldBossDate", "__WorldBossRoundDate", "SceneRecoverDateChange", "__ScenePrivateDateClose", "__SecretShopDateChange", "__SecretShopDateExitPurchase", "__ForgeDateChange",
			"__ArenaDateResume", "__ArenaDateFinish", "__EpisodeDateSeek", "__EpisodeDateEnter", "__EpisodeDateSubmitted", "__EpisodeDateUnwind", "__EpisodeDateDefeat":
			if !s.date {
				s.date = true
				return Message{{Text: Text("date"), Style: "warn"}}
			}
		}
		return nil
	}
	var msg Message
	// A disappearing retry button alone does not establish connectivity.
	if s.network {
		switch name {
		case "__ScenePrivateNetworkClearReached", "__ScenePrivateAnyEnterHomeSuccess", "__SecretShopFresh", "__SecretShopPurchased", "__SecretShopTopReady", "__SecretShopBottomReady",
			"__ArenaQuickWon", "__ArenaWon", "__ArenaLost", "__ArenaNpcList", "__ArenaPvpList",
			"__ForgeHome", "__ForgeFinish", "EpisodePush", "EpisodeStart", "SecretShop", "ArenaNpc", "ArenaPvp", "ArtenaForge":
			s.network = false
			msg = append(msg, Line{Text: Text("online"), Style: "warn"})
		}
	}
	if name == "__ScenePrivateAnyEnterHomeSuccess" && s.date {
		s.date = false
		msg = append(msg, Line{Text: Text("home"), Style: "warn"})
	}
	return msg
}
