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
		action(&r, p.buy)
		r.price = p.price
		action(&r, p.pay)
		if len(action(&r, "__SecretShopPurchased")) != 1 || action(&r, "__SecretShopPurchased") != nil {
			t.Fatal("receipt did not consume one payment")
		}
	}
	if r.items != [3]uint64{10, 50, 0} || grouped(r.gold.spent) != "648,000" {
		t.Fatalf("items %v gold %d", r.items, r.gold.spent)
	}
	action(&r, products[2].buy)
	action(&r, products[2].pay) // 无价格证据，数量另计。
	action(&r, "__SecretShopPurchased")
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
		"__SecretShopReenter", "__SecretShopRestart", "__SecretShopTopReady", products[1].buy, products[1].pay} {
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
	action(&r, "__SecretShopConfirmRefresh")
	if r.sky.balance.known || r.refreshed != 0 || r.sky.spent != 0 {
		t.Fatal("unconfirmed refresh")
	}
	r.freshSky = amount{7, true}
	if len(action(&r, "__SecretShopFresh")) != 1 || action(&r, "__SecretShopFresh") != nil ||
		r.refreshed != 1 || r.sky.spent != 3 || r.sky.balance != (amount{7, true}) {
		t.Fatalf("bad refresh receipt: %+v", r)
	}
	for _, interrupt := range []string{"__SecretShopDateChange", "__SecretShopReenter", "__SecretShopRestart"} {
		r.price = refresh.price
		action(&r, "__SecretShopOpenRefresh")
		action(&r, "__SecretShopConfirmRefresh")
		action(&r, interrupt)
		action(&r, "__SecretShopFresh")
	}
	action(&r, "__SecretShopOpenRefresh")
	action(&r, "__SecretShopConfirmRefresh")
	action(&r, "__SecretShopFresh")
	if r.refreshed != 2 || r.sky.spent != 3 || r.sky.balance.known {
		t.Fatal("stale price, duplicate refresh or old balance")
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
	r := report{limit: 13, refreshed: 2}
	for _, name := range []string{"__SecretShopPurchased", "__SecretShopMarkRed", "__SecretShopBookPay", "__SecretShopSlide", "__SecretShopFresh"} {
		if r.Finish(name, true) != nil || r.Finish(name, false) != nil {
			t.Errorf("premature exit %s", name)
		}
	}
	for _, name := range []string{"__SecretShopStopRed", "__SecretShopRedAbove"} {
		if msg := r.Finish(name, true); len(msg) != 2 || msg[0].Style != "warn" || msg[1].Style != "progress" {
			t.Errorf("red stop %s: %+v", name, msg)
		}
	}
	if msg := r.Finish("__SecretShopFinish", false); len(msg) != 2 || msg[0].Style != "failure" {
		t.Fatal("return-home failure presented as success")
	}
}

func TestPriceEvidence(t *testing.T) {
	for _, name := range []string{"__SecretShopOpenRefresh", "__SecretShopBookPay", "__SecretShopMedalPay", "__SecretShopPointsPay"} {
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
