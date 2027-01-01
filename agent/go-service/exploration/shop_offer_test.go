package exploration

import "testing"

func TestInvestmentActualAmount(t *testing.T) {
	for _, tc := range []struct {
		text  string
		score float64
		want  int
	}{
		{"40", .9, 40}, {"1,234", .97, 1234}, {"99999", 1, 99999}, {"0", 1, 0}, {"123456", 1, -1}, {"", 1, -1}, {"-50", 1, -1}, {"50", .899, -1}, {"5O", 1, -1},
	} {
		if got := shopAmount(tc.text, tc.score); got != tc.want {
			t.Errorf("%q: got %d, want %d", tc.text, got, tc.want)
		}
	}
	for _, price := range []int{40, 71, 100} {
		target := evidence{Kind: "Investment", Box: box{786, 482, 73, 46}, Value: price}
		r := request{Step: "Buy", Serial: 3, Target: target}
		s := journal{Request: &r, Route: "Shop", Payment: true, Price: price, Offer: price}
		if !s.accepts("Buy", r.retryTarget(target)) || purchaseMismatch(true, nil, false, price, price) != "" {
			t.Fatalf("rejected %d", price)
		}
		target.Value = 50
		if s.accepts("Buy", r.retryTarget(target)) || purchaseMismatch(true, nil, false, 50, price) != "PriceChanged" {
			t.Fatalf("ignored changed price %d", price)
		}
		s.Offer--
		if s.accepts("Buy", r.retryTarget(r.Target)) {
			t.Fatal("unaffordable offer")
		}
	}
}

func TestInvestmentCurrencyReceipt(t *testing.T) {
	const dir = "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"
	before := readTestFrame(t, dir+"Clip48Shelf.png").currencyMask()
	after := readTestFrame(t, dir+"Clip48Paid.png").currencyMask()
	if !currencyMatch(before, after, true) || currencyMatch(before, before, true) || currencyMatch(before, nil, true) {
		t.Fatal("receipt must show changed digits")
	}
	p := mark()
	p.Digits = after
	q := p
	q.Digits = before
	if !p.sameForStep("CheckBalance", p) || p.sameForStep("CheckBalance", q) {
		t.Fatal("receipt requires two stable readings")
	}
	for _, name := range []string{"InvestmentSold.png", "ShopInsufficient.png"} {
		f := readTestFrame(t, dir+name)
		if !f.active() || f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit) != (box{938, 628, 300, 64}) {
			t.Errorf("%s: shop exit not verified", name)
		}
		if f.redPrice(box{472, 290, 45, 29}) != (name == "ShopInsufficient.png") {
			t.Errorf("%s: unexpected red-price classification", name)
		}
	}
}

func TestInvestmentAndBattleLayers(t *testing.T) {
	const dir = "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"
	level := readTestFrame(t, dir+"InvestmentLevel.png")
	if !level.levelRing(levelRefs[0]) || !level.restColor(box{626, 658, 28, 23}, levelRefs[0].arrow, .1) {
		t.Fatal("EAB masked level ring or arrow missing")
	}
	loot := readTestFrame(t, dir+"InvestmentLoot.png")
	card := loot.visibleCard()
	if !card.same(card) || loot.levelRing(levelRefs[0]) {
		t.Fatal("loot card must be distinct from level")
	}
	s := journal{Results: rewardSequence{Opened: true}, Route: "Shop", Payment: true}
	if !s.Results.layer("CloseLoot", false) || s.Results.layer("CloseLoot", false) || !s.Results.layer("CloseLevel", false) || !s.Results.layer("CloseRank", false) || s.Results.layer("CloseLevel", false) {
		t.Fatal("only three distinct consecutive layers may be dismissed")
	}
	for _, k := range []string{"ReadLoot", "Map", "ContinueBattle", "ChooseEvent"} {
		if p := loot.evaluate(k, settings{}, &s); p.Box != (box{}) {
			t.Fatalf("unconfirmed purchase reached %s", k)
		}
	}
}

func TestInvestmentPopupGroups(t *testing.T) {
	r := rewardSequence{Opened: true}
	for group := 1; group <= 4; group++ {
		if r.returned() || !r.layer("CloseLoot", false) || r.layer("CloseLoot", false) || !r.layer("CloseRank", false) || !r.layer("CloseLoot", false) || r.layer("CloseLevel", false) {
			t.Fatalf("invalid sequence %d: %+v", group, r)
		}
		if r.returned() != (group < 4) {
			t.Fatalf("wrong outer limit for group %d", group)
		}
	}
	if r.layer("CloseLevel", false) {
		t.Fatal("unexpected fifth observation")
	}
}

func TestInvestmentPopupIdentity(t *testing.T) {
	for _, step := range []string{"SupplyPopup", "CloseLoot", "ClosePurchase"} {
		s := journal{Route: "Shop", Payment: true, Results: rewardSequence{Opened: true, Layers: 1}, Request: &request{Step: step, Serial: 2}}
		if s.identity(step, evidence{}) != "2" || !s.Results.returned() || s.identity(step, evidence{}) != "3" {
			t.Fatalf("wrong group identity for %s", step)
		}
	}
}

// On the reference frames even the dim card still reaches 0.956. Exercise
// the independent title path with only the measured title detections.
func TestInvestmentTitleOnly(t *testing.T) {
	for key, title := range map[string]box{"ShopName": {433, 106, 96, 34}, "ShopNameKR": {431, 111, 108, 30}} {
		card := locateInvestment(func(k string, limit float64) box {
			if k == key && limit == .1 {
				return title
			}
			return box{}
		})
		if card != (box{401, 97, 164, 240}) {
			t.Fatalf("%s recovered %v", key, card)
		}
	}
	if card := locateInvestment(func(string, float64) box { return box{} }); card != (box{}) {
		t.Fatalf("unexpected absent product: %v", card)
	}
}
