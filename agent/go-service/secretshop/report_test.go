package secretshop

import (
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"testing"

	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func action(r *report, name string) userlog.Message {
	r.Action(name, true)
	return r.Action(name, false)
}

func TestShopPayments(t *testing.T) {
	var r report
	for _, index := range []int{0, 0, 1} {
		p := products[index]
		r.price = p.price
		action(&r, p.buy)
		action(&r, p.pay)
		receipt := action(&r, "__SecretShopPurchased")
		if len(receipt) != 1 || receipt[0].Icon != p.key || action(&r, "__SecretShopPurchased") != nil {
			t.Fatal("receipt did not consume one payment")
		}
	}
	if r.items != [3]uint64{10, 50, 0} || grouped(r.gold.spent) != "648,000" {
		t.Fatalf("items %v gold %d", r.items, r.gold.spent)
	}
	action(&r, products[2].buy)
	action(&r, products[2].pay) // 无价格证据，数量另计。
	if receipt := action(&r, "__SecretShopPurchased"); len(receipt) != 1 || receipt[0].Icon != "points" {
		t.Fatalf("unexpected points receipt: %+v", receipt)
	}
	if r.items[2] != 50 || r.gold.spent != 648000 || r.gold.canRead() {
		t.Fatal("missing price should not change known costs or certify the balance")
	}
	msg := r.Finish("__SecretShopFinish", true)
	if len(msg) != 7 || msg[3].Icon != "book" || msg[4].Icon != "medal" || msg[5].Icon != "points" {
		t.Fatalf("unexpected shop summary: %+v", msg)
	}
	for _, line := range r.Partial() {
		if line.Icon != "" {
			t.Fatal("diagnostic contains icon")
		}
	}
}

func TestShopPaymentAfterNetworkWait(t *testing.T) {
	for _, p := range products {
		for _, wait := range []string{"SceneWaitNetworkExit", "__ScenePrivateDiamond", "__ScenePrivateRetry", "__ScenePrivateNetworkWait"} {
			var r report
			r.gold.observe(amount{3104674, true})
			r.price = p.price
			action(&r, p.buy)
			r.Recovery(wait)
			action(&r, p.pay)
			action(&r, wait)
			if r.gold.before.known || r.gold.balance.known || r.gold.spent != 0 {
				t.Fatalf("%s %s: stale balance or early charge", p.buy, wait)
			}
			action(&r, "__SecretShopPurchased")
			action(&r, "__SecretShopPurchased")
			if r.gold.spent != p.price || r.price != 0 || r.gold.canRead() {
				t.Errorf("%s %s: gold = %+v, want %d once", p.buy, wait, r.gold, p.price)
			}
		}
	}
}

func TestLostTarget(t *testing.T) {
	for _, name := range []string{"__ScenePrivateLoginContinue", "__ScenePrivateDateClose", "__ScenePrivateLoginPrompt", "__ScenePrivateLoginNetworkError"} {
		var r report
		r.gold.balance, r.sky.balance = amount{100, true}, amount{0, true}
		r.Recovery(name)
		if r.gold.balance.known || r.sky.balance.known {
			t.Fatal("stale balance after nested return-home interruption", name)
		}
	}
	for _, interrupt := range []string{"__SecretShopDateExitPurchase", "__SecretShopDateChange", "SecretShop",
		"__SecretShopUnconfirmedDate", "__SecretShopTopReady", products[1].buy, products[1].pay} {
		var r report
		action(&r, products[0].buy)
		r.price = products[0].price
		action(&r, products[0].pay)
		action(&r, interrupt)
		action(&r, "__SecretShopPurchased")
		if r.gold.spent != 0 || r.items != [3]uint64{} {
			t.Errorf("%s retained payment", interrupt)
		}
	}
}

func TestRefreshReceipt(t *testing.T) {
	r := report{limit: 5}
	r.sky.observe(amount{10, true})
	action(&r, "__SecretShopRefresh")
	action(&r, "__SecretShopFresh")
	if r.refreshed != 0 {
		t.Fatal("reservation counted")
	}
	r.price = refresh.price
	action(&r, "__SecretShopOpenRefresh")
	if len(action(&r, "__SecretShopConfirmRefresh")) != 1 || r.Action("__SecretShopConfirmRefresh", false) != nil || r.submitted != 1 {
		t.Fatal("submission must advance progress exactly once")
	}
	if r.sky.balance.known || r.refreshed != 0 || r.sky.spent != 0 {
		t.Fatal("unconfirmed refresh")
	}
	r.freshSky = amount{7, true}
	if action(&r, "__SecretShopFresh") != nil || action(&r, "__SecretShopFresh") != nil ||
		r.refreshed != 1 || r.sky.spent != 3 || r.sky.balance != (amount{7, true}) {
		t.Fatalf("bad refresh receipt: %+v", r)
	}
	for _, interrupt := range []string{"__SecretShopDateChange", "__SecretShopUnconfirmedDate"} {
		r.price = refresh.price
		action(&r, "__SecretShopOpenRefresh")
		action(&r, "__SecretShopConfirmRefresh")
		action(&r, interrupt)
		action(&r, "__SecretShopFresh")
	}
	action(&r, "__SecretShopOpenRefresh")
	action(&r, "__SecretShopConfirmRefresh")
	action(&r, "__SecretShopFresh")
	if r.submitted != 4 || r.refreshed != 2 || r.sky.spent != 3 || r.sky.balance.known {
		t.Fatal("stale price, duplicate refresh or old balance")
	}
}

func TestRefreshAfterNetworkWait(t *testing.T) {
	r := report{limit: 5}
	r.sky.observe(amount{100, true})
	for i := 1; i <= 5; i++ {
		action(&r, "__SecretShopRefresh")
		r.price = refresh.price
		action(&r, "__SecretShopOpenRefresh")
		if i == 1 {
			r.Recovery("__ScenePrivateDiamond")
		}
		action(&r, "__SecretShopConfirmRefresh")
		if i == 1 || i == 4 {
			r.freshSky = amount{97, true}
			action(&r, "SceneWaitNetworkExit")
			r.Recovery("__ScenePrivateRetry")
			if r.sky.before.known || r.freshSky.known || r.sky.spent != uint64(i-1)*refresh.price {
				t.Fatalf("stale reading or premature charge at %d: %+v", i, r)
			}
		}
		action(&r, "__SecretShopFresh")
		action(&r, "__SecretShopFresh")
	}
	if r.refreshed != 5 || r.sky.spent != 15 || r.sky.balance.known {
		t.Fatalf("refresh totals after network wait: %+v", r)
	}
}

func TestBalances(t *testing.T) {
	for _, s := range []string{"", "00", "3,000", "-1", "+3", "1a", " 3", "9223372036854775808"} {
		if parseAmount(s).known {
			t.Errorf("unexpected valid amount %q", s)
		}
	}
	var r report
	r.sky.observe(parseAmount("0"))
	if !r.sky.balance.known || len(r.Finish("__SecretShopFinish", true)) != 3 {
		t.Fatal("zero should display independently")
	}
	for _, c := range []*currency{&r.gold, &r.sky} {
		c.observe(parseAmount("184100"))
		c.begin()
		c.confirm(184000)
		for _, old := range []string{"184100", "101", "99", ""} {
			c.observe(parseAmount(old))
			if c.balance.known {
				t.Fatalf("trusted stale or incomplete balance %q", old)
			}
		}
		c.observe(parseAmount("100"))
		if c.balance != (amount{100, true}) {
			t.Fatal("already debited balance changed")
		}
		c.begin()
		c.observe(parseAmount("100"))
		if c.balance.known {
			t.Fatal("second payment not yet settled")
		}
		c.confirm(100)
		c.observe(parseAmount("0"))
		if c.balance != (amount{0, true}) {
			t.Fatal("confirmed zero missing")
		}
	}
	r.Recovery("SceneWaitNetworkExit")
	if r.gold.balance.known || r.sky.balance.known || r.gold.spent != 184100 || r.sky.spent != 184100 {
		t.Fatal("recovery should drop old readings and retain spending")
	}
	if len((&report{}).Finish("__SecretShopFinish", true)) != 2 {
		t.Fatal("new task inherited results")
	}
}

func TestShopExits(t *testing.T) {
	r := report{limit: 13, submitted: 2, refreshed: 2}
	for _, name := range []string{"__SecretShopPurchased", "__SecretShopMarkRed", "__SecretShopBookPay", "__SecretShopSlide", "__SecretShopRetrySlide", "__SecretShopLastSlide", "__SecretShopFresh"} {
		if r.Finish(name, true) != nil || r.Finish(name, false) != nil {
			t.Errorf("premature exit %s", name)
		}
	}
	for _, name := range []string{"__SecretShopStopRed", "__SecretShopRedAbove"} {
		if msg := r.Finish(name, true); len(msg) != 2 || msg[0].Style != "warn" || msg[1].Style != "progress" {
			t.Errorf("red stop %s: %+v", name, msg)
		}
	}
	for _, name := range []string{"__SecretShopPrepare", "__SecretShopFinish"} {
		if msg := r.Finish(name, false); len(msg) != 2 || msg[0].Style != "failure" {
			t.Errorf("missing failure summary for %s: %+v", name, msg)
		}
	}
}

func TestUnconfirmedExit(t *testing.T) {
	for _, name := range []string{"__SecretShopDateExitPurchase", "__SecretShopUnconfirmedDate", "FailedNode"} {
		r := report{limit: 5, submitted: 1, refreshed: 1}
		action(&r, products[0].buy)
		r.price = products[0].price
		action(&r, products[0].pay)
		action(&r, "__SecretShopPurchased")
		action(&r, "__SecretShopOpenRefresh")
		r.price = refresh.price
		action(&r, "__SecretShopConfirmRefresh")
		r.freshSky = amount{7, true}
		if name != "FailedNode" {
			if action(&r, name) != nil || r.pending != "" || r.price != 0 || r.freshSky.known {
				t.Fatalf("%s retained an unconfirmed refresh", name)
			}
		}
		if r.Finish(name, true) != nil {
			t.Fatalf("%s reported success", name)
		}
		msg := r.Finish(name, false)
		if len(msg) != 6 || msg[0].Style != "failure" || msg[2].Style != "warn" || msg[4].Icon != "book" ||
			r.submitted != 2 ||
			r.pending != "" || r.price != 0 || r.freshSky.known || r.gold.spent != products[0].price {
			t.Fatalf("%s lost confirmed totals or retained a pending request: %+v", name, msg)
		}
		if action(&r, "__SecretShopFresh") != nil || r.refreshed != 1 || r.sky.spent != 0 {
			t.Fatalf("%s counted a late refresh", name)
		}
	}
}

func TestPriceEvidence(t *testing.T) {
	for _, name := range []string{"__SecretShopOpenRefresh", "__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy"} {
		q := priceFor(name)
		raw, err := os.ReadFile(filepath.Join("..", "..", "..", "assets", "resource", "image", "SecretShop", q.file))
		if err != nil || fmt.Sprintf("%x", sha256.Sum256(raw)) != q.hash {
			t.Fatalf("recheck %s price against current template: %v", name, err)
		}
	}
	hit := maa.TemplateMatchResult{Box: maa.Rect{80, 637, 72, 45}, Score: 0.9}
	if refresh.verifiedHit(hit) {
		t.Fatal("shelf alone was taken as a price")
	}
	hit.Score = 0.999956
	if !refresh.verifiedHit(hit) {
		t.Fatal("verified button price missed")
	}
}

func TestShelfPriceHit(t *testing.T) {
	for _, p := range products {
		q := priceFor(p.buy)
		if q == nil || priceFor(p.pay) != nil {
			t.Fatalf("%s: expected the shelf as the only quote source", p.key)
		}
		hit := maa.TemplateMatchResult{Box: maa.Rect{1122, 603, 112, 30}, Score: 0.9998}
		if !q.verifiedHit(hit) {
			t.Fatalf("%s: missing shelf price", p.key)
		}
		hit.Score = 0.975
		if q.verifiedHit(hit) {
			t.Fatalf("%s: low score accepted", p.key)
		}
		hit = maa.TemplateMatchResult{Box: maa.Rect{647, 495, 82, 29}, Score: 1}
		if q.verifiedHit(hit) {
			t.Fatalf("%s: payment box used as shelf price", p.key)
		}
	}
}

func TestPriceHit(t *testing.T) {
	best := &maa.RecognitionResult{}
	price := &maa.RecognitionDetail{Results: &maa.RecognitionResults{Best: best}}
	for _, name := range []string{"__SecretShopBookBuy", "__SecretShopOpenRefresh"} {
		q := priceFor(name)
		group := &maa.RecognitionDetail{Name: q.node, Algorithm: "And", CombinedResult: []*maa.RecognitionDetail{price, nil}}
		root := &maa.RecognitionDetail{Name: name, Hit: true, Algorithm: "And", CombinedResult: []*maa.RecognitionDetail{group}}
		if q != &refresh {
			group.CombinedResult = append(group.CombinedResult, nil, nil, nil)
			root.CombinedResult = append(root.CombinedResult, &maa.RecognitionDetail{Name: "InBusinessInputClear"})
		} else {
			if q.priceHit(root, name) != nil {
				t.Fatal("refresh without bottom layout")
			}
			layout := &maa.RecognitionDetail{Name: "__SecretShopBottomLayout", CombinedResult: make([]*maa.RecognitionDetail, 5)}
			root.CombinedResult[0] = layout
			layout.CombinedResult[4] = group
		}
		if q.priceHit(root, name) != best || q.priceHit(root, "other") != nil {
			t.Fatalf("%s: wrong action or price result", name)
		}
		group.CombinedResult[0] = nil
		if q.priceHit(root, name) != nil {
			t.Fatalf("%s: missing price accepted", name)
		}
		root.CombinedResult = nil
		if q.priceHit(root, name) != nil {
			t.Fatalf("%s: missing child accepted", name)
		}
	}
}

func TestPriceNode(t *testing.T) {
	for _, q := range []*quote{&refresh, priceFor("__SecretShopBookBuy")} {
		p := maa.TemplateMatchParam{Template: []string{"SecretShop/" + q.file}, Method: maa.TemplateMatchMethodCCOEFF_NORMED}
		wrong := maa.TemplateMatchMethodSQDIFF_NORMED_Inverted
		if q == &refresh {
			p.Method, wrong = wrong, p.Method
		}
		valid := func() bool {
			if q == &refresh {
				return q.verifiedNode(&maa.Node{Recognition: maa.RecAnd(maa.Inline(maa.RecTemplateMatch(p)), maa.Ref("other"))})
			}
			return q.verifiedNode(&maa.Node{Recognition: maa.RecAnd(maa.Inline(maa.RecTemplateMatch(p)), maa.Ref("icon"), maa.Ref("available"), maa.Ref("target"), maa.Ref("shelf"))})
		}
		if !valid() {
			t.Fatalf("%s: expected original configuration", q.node)
		}
		p.GreenMask = true
		if valid() {
			t.Fatalf("%s: green mask accepted", q.node)
		}
		p.GreenMask, p.Method = false, wrong
		if valid() {
			t.Fatalf("%s: wrong method accepted", q.node)
		}
	}
}
