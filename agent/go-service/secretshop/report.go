package secretshop

import (
	"fmt"
	"strconv"

	"e7m/agent/go-service/taskersink/userlog"
)

// 亚服简中购买框的固定包量和金币价。Items.json 同时约束货架标价和
// PayBook / PayMedal / PayPoints 模板，只有原付款路径的同行售罄才记账。
var products = [...]struct {
	buy, pay, key string
	quantity      uint64
	quote
}{
	{"__SecretShopBookBuy", "__SecretShopBookPay", "book", 5,
		quote{"__SecretShopBookDialog", "PayBook.png", 184000, "e1479134132b42061f5c89cc7369d60a3c892fe0caff2f8f2dd1e534d557ab43"}},
	{"__SecretShopMedalBuy", "__SecretShopMedalPay", "medal", 50,
		quote{"__SecretShopMedalDialog", "PayMedal.png", 280000, "8fbcfba2d48f2063f66d2ab6bbcf5f5348250da0a56190886436993135c9d84c"}},
	{"__SecretShopPointsBuy", "__SecretShopPointsPay", "points", 50,
		quote{"__SecretShopPointsDialog", "PayPoints.png", 18000, "af4f6df491249c0e3b744cc3a61de21e4b60ffb8e5f9afbc0cb6ba55f7710143"}},
}

type report struct {
	entered          bool
	limit, refreshed uint64
	milestone        userlog.Milestone
	pending          string
	items            [len(products)]uint64
	price            uint64
	gold, sky        currency
	freshSky         amount
}

var _ userlog.Reporter = (*report)(nil)

func (r *report) invalidate() {
	r.price = 0
	r.freshSky = amount{}
	r.gold.invalidate()
	r.sky.invalidate()
}

// Recovery invalidates observations even when the interruption was handled by
// the nested return-home task. A network wait can still resume the same row.
func (r *report) Recovery(name string) {
	switch name {
	case "SceneWaitNetworkExit", "__ScenePrivateDiamond", "__ScenePrivateRetry", "__ScenePrivateNetworkWait",
		"__ScenePrivateLoginPrompt", "__ScenePrivateLoginNetworkError":
		r.invalidate()
	case "SceneLoginRequired", "__ScenePrivateLoginNetworkForeground", "__ScenePrivateDisconnectClose",
		"SceneRecoverDateChange", "SceneWaitDateHome", "SceneCloseForRestart", "__ScenePrivateDateClose", "__ScenePrivateLoginContinue":
		r.pending = ""
		r.invalidate()
	}
}

// Action links each sale or refresh to one outstanding request in this root task.
func (r *report) Action(name string, starting bool) userlog.Message {
	if starting {
		r.Recovery(name)
		switch name {
		case "SecretShop", "__SecretShopDateChange", "__SecretShopDateExitPurchase",
			"__SecretShopReenter", "__SecretShopRestart":
			r.pending = ""
			r.invalidate()
		case "__SecretShopConfirmRefresh":
			r.freshSky = amount{}
			r.sky.begin()
		}
		for _, p := range products {
			if name == p.pay {
				r.gold.begin()
			}
		}
		return nil
	}

	switch name {
	case "SecretShop":
		msg := userlog.Message{{Text: userlog.Text("shop")}}
		if !r.entered && r.limit > 0 {
			msg = append(msg, userlog.Line{Text: userlog.Text("plan", r.limit)})
		}
		r.entered = true
		return msg
	case "__SecretShopTopReady", "__SecretShopBottomReady", "__SecretShopRefresh":
		r.pending = ""
		r.price = 0
	case "__SecretShopOpenRefresh":
		// 日切后可能沿预留锚点重新开窗，不能将预留本身当作已刷新。
		r.pending = name
	case "__SecretShopConfirmRefresh":
		if r.pending == "__SecretShopOpenRefresh" {
			r.pending = name
		}
	case "__SecretShopFresh":
		if r.pending == "__SecretShopConfirmRefresh" {
			r.pending = ""
			r.refreshed++
			r.sky.confirm(r.price)
			r.sky.observe(r.freshSky)
			r.freshSky = amount{}
			r.price = 0
			if r.limit > 0 && r.milestone.Reached(r.refreshed, r.limit) {
				return userlog.Message{{Style: "progress", Text: userlog.Text("progress", r.refreshed, r.limit, r.refreshed*100/r.limit)}}
			}
		}
	case "__SecretShopPurchased":
		// Flow.json:587 要求 SecretShopOffer 锚定行售罄且货架可见。
		paid := r.pending
		r.pending = ""
		for i, p := range products {
			if paid == p.pay {
				r.items[i] += p.quantity
				r.gold.confirm(r.price)
				r.price = 0
				return userlog.Message{{Style: "gain", Text: userlog.Text("bought", userlog.Text(p.key), p.quantity)}}
			}
		}
	default:
		for _, p := range products {
			switch name {
			case p.buy:
				r.pending = name
				r.price = 0
			case p.pay:
				if r.pending == p.buy {
					r.pending = name
				} else if r.pending != name {
					r.pending = ""
				}
			}
		}
	}
	return nil
}

// Finish returns one summary at a successful outer leaf or an unrecoverable
// navigation failure. A failed purchase or swipe can still unwind or recover.
func (r *report) Finish(name string, success bool) userlog.Message {
	var title userlog.Line
	if success {
		switch name {
		case "__SecretShopFinish":
			key := "done"
			if r.refreshed < r.limit {
				key = "end"
			}
			title = userlog.Title("SecretShop", key, true)
		case "__SecretShopStopRed", "__SecretShopRedAbove":
			title = userlog.Line{Bold: true, Style: "warn", Text: userlog.Text("red")}
		default:
			return nil
		}
	} else {
		switch name {
		case "SecretShopStart", "SecretShop", "__SecretShopReenter", "__SecretShopRestart", "__SecretShopFinish":
			title = userlog.Title("SecretShop", "failed", false)
		default:
			return nil
		}
	}
	return append(userlog.Message{title}, r.totals(true)...)
}

// Partial keeps only text for diagnostics when no Focus context remains.
func (r *report) Partial() userlog.Message { return r.totals(false) }

func (r *report) totals(display bool) userlog.Message {
	progress := userlog.Line{Text: userlog.Text("refresh", r.refreshed)}
	if r.limit > 0 {
		progress = userlog.Line{Style: "progress", Text: userlog.Text("total", r.refreshed, r.limit, r.refreshed*100/r.limit)}
	}
	msg := userlog.Message{progress}
	if r.items != [len(products)]uint64{} {
		msg = append(msg, userlog.Line{Bold: true, Text: userlog.Text("items")})
		for i, n := range r.items {
			if n == 0 {
				continue
			}
			key := products[i].key
			line := userlog.Line{Style: "gain", Text: fmt.Sprintf("%s ×%d", userlog.Text(key), n)}
			if display {
				line.Icon = key
			}
			msg = append(msg, line)
		}
	}
	if r.gold.spent != 0 {
		msg = append(msg, userlog.Line{Text: userlog.Text("goldSpent", grouped(r.gold.spent))})
	}
	if r.sky.spent != 0 {
		msg = append(msg, userlog.Line{Text: userlog.Text("skySpent", grouped(r.sky.spent))})
	}
	if display && r.gold.balance.known {
		msg = append(msg, userlog.Line{Text: userlog.Text("goldBalance", grouped(r.gold.balance.value))})
	}
	if display && r.sky.balance.known {
		msg = append(msg, userlog.Line{Text: userlog.Text("skyBalance", grouped(r.sky.balance.value))})
	}
	return msg
}

func grouped(n uint64) string {
	s := strconv.FormatUint(n, 10)
	for i := len(s) - 3; i > 0; i -= 3 {
		s = s[:i] + "," + s[i:]
	}
	return s
}
