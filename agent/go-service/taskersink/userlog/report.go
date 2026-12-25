package userlog

import (
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type report struct {
	rootID                             int64
	reported                           bool
	name                               string
	network, date, entered, red, login bool
	pending                            string
	limit, refreshed                   uint64
	items                              [3]int
	wins, losses                       int
	battle, announced                  bool
	stage                              string
	completed                          int
	started                            int64
	lastStep                           uint64
}

// Report the current value once, even when several thresholds are crossed at once.
// The final threshold belongs to the task summary.
func (r *report) milestone(n, total uint64) bool {
	step := n / 10
	if total != 0 {
		if n >= total {
			return false
		}
		step = n * 10 / total
	}
	if step <= r.lastStep {
		return false
	}
	r.lastStep = step
	return true
}

func (r *report) starting(name string) string {
	switch name {
	case "CloseGame":
		if r.name == "CloseGame" {
			return text("close")
		}
	case "OpenGameLoginRequired", "SceneLoginRequired":
		if !r.login {
			r.login = true
			return failure(text("login"))
		}
	case "StartUpGameWait":
		return text("loading")
	case "StuckRepairAction":
		return warn(text("restart"))
	case "SceneWaitNetworkExit", "SceneArenaWaitNetworkExit":
		if !r.network {
			r.network = true
			return warn(text("network"))
		}
	case "SceneWaitDateHome", "SceneRecoverDateChange",
		"__SecretShopDateChange", "__SecretShopDateExitPurchase", "__ForgeDateChange",
		"__ArenaDateResume", "__ArenaDateFinish",
		"__EpisodeDateSeek", "__EpisodeDateEnter", "__EpisodeDateSubmitted", "__EpisodeDateUnwind", "__EpisodeDateDefeat":
		r.pending = ""
		if !r.date {
			r.date = true
			return warn(text("date"))
		}
	case "__ArenaQuickStart", "__ArenaNpcStart", "__ArenaPvpStart", "__ArenaBuyFriendship", "__ArenaBuySky":
		r.battle, r.announced = true, false
	case "__ArenaChanged", "__ArenaNpcList", "__ArenaPvpList":
		r.battle, r.announced = false, false
	case "__ArenaEnableAuto":
		if r.battle && !r.announced {
			r.announced = true
			return text("battle", r.wins+r.losses+1)
		}
	case "__ArenaQuickWon", "__ArenaWon", "__ArenaLost":
		// The result is already visible before RepeatUntilNotFoundAction dismisses it.
		if !r.battle {
			return ""
		}
		r.battle, r.announced = false, false
		if name == "__ArenaLost" {
			r.losses++
			return failure(text("loss")) + " · " + r.score()
		}
		r.wins++
		key := "win"
		if name == "__ArenaQuickWon" {
			key = "quick"
		}
		return gain(text(key)) + " · " + r.score()
	case "EpisodeDefeatStop":
		return failure(text("loss"))
	}
	return ""
}

// A retry can jump back without running InNetworkClear. Wait for confirmed
// business progress; a disappearing retry button alone is inconclusive.
func (r *report) confirmed(name string) string {
	msg := r.succeeded(name)
	if !r.network {
		return msg
	}
	switch name {
	case "InNetworkClear", "__ScenePrivateAnyEnterHomeSuccess", "__SecretShopFresh", "__SecretShopPurchased", "__SecretShopTopReady", "__SecretShopBottomReady",
		"__ArenaQuickWon", "__ArenaWon", "__ArenaLost", "__ArenaNpcList", "__ArenaPvpList",
		"__ForgeHome", "__ForgeFinish", "EpisodePush", "EpisodeStart", "SecretShop", "ArenaNpc", "ArenaPvp", "ArtenaForge":
		r.network = false
		if msg != "" {
			return text("online") + "<br>" + msg
		}
		return text("online")
	}
	return msg
}

func (r *report) succeeded(name string) string {
	switch name {
	case "__EpisodeDateSeek":
		r.stage = ""
	case "__ScenePrivateAnyEnterHomeSuccess":
		if r.date {
			r.date = false
			return text("home")
		}
	case "ArenaNpc", "ArenaPvp":
		if !r.entered {
			r.entered = true
			return text("arena")
		}
	case "ArtenaForge":
		if !r.entered {
			r.entered = true
			return text("forge")
		}
	case "SecretShop":
		r.pending = ""
		if !r.entered {
			r.entered = true
			if r.limit > 0 {
				return text("shop") + "<br>" + text("plan", r.limit)
			}
		}
		return text("shop")
	case "__SecretShopConfirmRefresh", "__SecretShopBookPay", "__SecretShopMedalPay", "__SecretShopPointsPay":
		r.pending = name
	case "__SecretShopFresh":
		if r.pending == "__SecretShopConfirmRefresh" {
			r.pending = ""
			r.refreshed++
			if r.limit > 0 && r.milestone(r.refreshed, r.limit) {
				return progress(text("progress", r.refreshed, r.limit, r.refreshed*100/r.limit))
			}
		}
	case "__SecretShopPurchased":
		for i, item := range products {
			if r.pending == item.payment {
				r.pending = ""
				r.items[i] += item.quantity
				return gain(text("bought", text(item.key), item.quantity))
			}
		}
	case "__SecretShopRedAbove", "__SecretShopStopRed":
		r.red = true
	}
	return ""
}

// Episode observes the committed title and stable-return count, including story stages.
func Episode(ctx *maa.Context, id int64, title string, completed int) {
	active.update(ctx, id, func(r *report) string {
		if r.name != "EpisodePush" {
			return ""
		}
		if completed > r.completed {
			r.completed = completed
			r.stage = ""
			return progress(text("pushed", completed))
		}
		if title != "" && title != r.stage {
			r.stage = title
			return text("stage", title)
		}
		return ""
	})
}

// Forge uses the original start time retained by the forge across day changes.
func Forge(ctx *maa.Context, id int64, started int64, minutes int) {
	if started <= 0 {
		return
	}
	active.update(ctx, id, func(r *report) string {
		if r.name != "ArtenaForge" {
			return ""
		}
		if r.started == 0 {
			r.started = started
			if minutes == 0 {
				return text("unlimited")
			}
			return text("minutes", minutes)
		}
		elapsed := uint64(max(time.Now().UnixMilli()-r.started, 0) / 60000)
		if !r.milestone(elapsed, uint64(minutes)) {
			return ""
		}
		if minutes == 0 {
			return progress(text("elapsed", elapsed))
		}
		return progress(text("timed", elapsed, minutes, elapsed*100/uint64(minutes)))
	})
}
