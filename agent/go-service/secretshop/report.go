package secretshop

import (
	"fmt"
	"strconv"

	"e7m/agent/go-service/taskersink/userlog"
)

// 金币按选货时命中的货架标价统计，只有原付款路径的同行售罄才记账。
var products = [...]struct {
	buy, pay, key string
	quantity      uint64
	quote
}{
	{"__SecretShopBookBuy", "__SecretShopBookPay", "book", 5,
		quote{"__SecretShopBookOffer", "PriceBook.png", 184000, "82e32e3ce8ba41b5774502481da087021e6e23824a94f0d3b8492132cd2958ee"}},
	{"__SecretShopMedalBuy", "__SecretShopMedalPay", "medal", 50,
		quote{"__SecretShopMedalOffer", "PriceMedal.png", 280000, "bd3f49324a7da629be873d606ceda7befbeea7a79b53934d82120272cda2f5ae"}},
	{"__SecretShopPointsBuy", "__SecretShopPointsPay", "points", 50,
		quote{"__SecretShopPointsOffer", "PricePoints.png", 18000, "3e2355cbe0176de7dcaa519bf506699b80974a1d6de3159cc94b332b63aafd31"}},
}

type report struct {
	entered                     bool
	limit, submitted, refreshed uint64
	milestone                   userlog.Milestone
	pending                     string
	items                       [len(products)]uint64
	price                       uint64
	gold, sky                   currency
	freshSky                    amount
}

var _ userlog.Reporter = (*report)(nil)

func (r *report) invalidate() {
	r.price = 0
	r.invalidateBalances()
}

func (r *report) invalidateBalances() {
	r.freshSky = amount{}
	r.gold.invalidate()
	r.sky.invalidate()
}

// Recovery invalidates observations even when the interruption was handled by
// the nested return-home task. A network wait can still resume the same row.
func (r *report) Recovery(name string) {
	switch name {
	case "SceneWaitNetworkExit", "__ScenePrivateDiamond", "__ScenePrivateRetry", "__ScenePrivateNetworkWait":
		// 同一笔刷新沿用开窗时核实的单价，等 Fresh 回执再记账。旧余额仍作废。
		if r.pending != "__SecretShopOpenRefresh" && r.pending != "__SecretShopConfirmRefresh" {
			r.price = 0
		}
		r.invalidateBalances()
	case "__ScenePrivateLoginPrompt", "__ScenePrivateLoginNetworkError":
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
		case "SecretShop", "__SecretShopDateChange", "__SecretShopDateExitPurchase", "__SecretShopUnconfirmedDate":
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
		// 预留额度和开窗都不代表刷新已完成。
		r.pending = name
	case "__SecretShopConfirmRefresh":
		if r.pending == "__SecretShopOpenRefresh" {
			// 一次外层确认只占一次额度。日切可能中断新货架回执，支出仍在 Fresh 记账。
			r.pending = name
			r.submitted++
			if r.limit > 0 && r.milestone.Reached(r.submitted, r.limit) {
				return userlog.Message{{Style: "progress", Text: userlog.Text("progress", r.submitted, r.limit, r.submitted*100/r.limit)}}
			}
		}
	case "__SecretShopFresh":
		if r.pending == "__SecretShopConfirmRefresh" {
			r.pending = ""
			r.refreshed++
			r.sky.confirm(r.price)
			r.sky.observe(r.freshSky)
			r.freshSky = amount{}
			r.price = 0
		}
	case "__SecretShopPurchased":
		// 仅在 SecretShopOffer 锚定行售罄且货架可见时记账。
		paid := r.pending
		r.pending = ""
		for i, p := range products {
			if paid == p.pay {
				r.items[i] += p.quantity
				r.gold.confirm(r.price)
				r.price = 0
				return userlog.Message{{Style: "gain", Icon: p.key, Text: userlog.Text("bought", userlog.Text(p.key), p.quantity)}}
			}
		}
	default:
		for _, p := range products {
			switch name {
			case p.buy:
				r.pending = name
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

// Finish reports submitted refreshes separately from confirmed spending.
func (r *report) Finish(name string, success bool) userlog.Message {
	var title userlog.Line
	if success {
		switch name {
		case "__SecretShopFinish":
			key := "done"
			if r.submitted < r.limit {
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
		case "SecretShopStart", "__SecretShopPrepare", "SecretShop", "__SecretShopFinish", "FailedNode",
			"__SecretShopDateExitPurchase", "__SecretShopUnconfirmedDate":
			r.pending = ""
			r.invalidate()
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
	progress := userlog.Line{Text: userlog.Text("refresh", r.submitted)}
	if r.limit > 0 {
		progress = userlog.Line{Style: "progress", Text: userlog.Text("total", r.submitted, r.limit, r.submitted*100/r.limit)}
	}
	msg := userlog.Message{progress}
	if r.submitted > r.refreshed {
		msg = append(msg, userlog.Line{Style: "warn", Text: userlog.Text("refreshUnconfirmed", r.submitted-r.refreshed)})
	}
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
