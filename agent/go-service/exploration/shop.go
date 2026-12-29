package exploration

// The same cost appears on other items. Bind icon, title, price and buy
// button to one tile. Do not infer a purchase from a dismissed dialog.
func (f *frame) shop(k string, c settings, s *journal) evidence {
	if s.Route != "Shop" {
		return evidence{}
	}
	switch k {
	case "ConfirmExit":
		if f.has("ExitPrompt") && !f.has("DiscardPrompt") {
			return tap(f.find("Confirm"))
		}
	case "CancelPurchase", "Buy":
		if !f.has("BuyTitle") || !f.has("BuyControl") || !f.has("BuyCancel") {
			break
		}
		// A resumed dialog predates our selection. After payment only a receipt
		// or the same verified offer can advance the original transaction.
		if s.Price != 0 && (!c.Shop || s.Price != 50 || s.Offer < s.Price) {
			break
		}
		area := box{680, 489, 48, 34}
		if k == "CancelPurchase" {
			if s.Payment || s.Cancel {
				break
			}
			// Read digits without PayCost's exact-50 filter to distinguish a
			// changed amount from an unreadable price.
			cost := f.number("Balance", area)
			reason := "Resumed"
			if s.Price != 0 {
				reason = purchaseMismatch(f.has("ShopInvestmentConfirmItem"), f.forbidden(), f.redPrice(area), cost, s.Price)
			}
			if reason != "" {
				p := evidence{Box: f.find("BuyCancel"), Kind: reason, Value: cost, Picture: f.sample(box{480, 300, 320, 115})}
				return p
			}
		} else if s.Price == 50 && !s.Cancel && !s.Payment && f.has("Investment") {
			cost := f.number("PayCost")
			if cost == s.Price && purchaseMismatch(f.has("ShopInvestmentConfirmItem"), f.forbidden(), f.redPrice(area), cost, s.Price) == "" {
				return evidence{Box: f.find("BuyControl"), Value: s.Price, Kind: "Investment"}
			}
		}
	case "ClosePurchase":
		if c.Shop && s.Offer >= 50 && s.Price == 50 && !f.has("Modal") && f.has("EventLootClose") && !f.has("RankResultArrow") {
			p := f.lootPopup(lootClose{})
			if p.Box != (box{}) && len(p.Card.Text) > 0 && len(f.all("ShopName", box{524, 281, 232, 58})) == 1 {
				p.Kind = "Investment"
				p.Value = s.Price
				return p
			}
		}
	case "CheckBalance", "ExitBought":
		if s.Price != 50 || !f.active() || !f.has("Shop") || f.has("Modal") || f.has("EventLootClose") {
			break
		}
		after := f.number("Balance")
		if after < 0 || after == s.Offer {
			break
		}
		if k == "CheckBalance" {
			p := mark()
			p.Value = after
			return p
		}
		return evidence{Box: f.find("Leave"), Value: after}
	case "OpenOffer", "ExitShop":
		if !f.active() || !f.has("Shop") || f.has("Modal") {
			break
		}
		// Cancellation of our own offer returns to the shelf solely to leave.
		if s.Price != 0 {
			if k == "ExitShop" && !s.Payment {
				return tap(f.find("Leave"))
			}
			break
		}
		if !c.Shop {
			if k == "ExitShop" {
				return tap(f.find("Leave"))
			}
			break
		}
		icons := f.all("ShopIcon")
		titles := f.all("ShopName")
		if len(icons) == 0 && len(titles) == 0 && k == "ExitShop" {
			return tap(f.find("Leave"))
		}
		if len(icons) != 1 || len(titles) != 1 {
			break
		}
		x, y := center(icons[0])
		tx, ty := center(titles[0])
		if abs(tx-x) > 18 || abs(y-ty-86) > 15 {
			break
		}
		cost := box{x - 4, y + 77, 38, 34}
		blocked := f.redPrice(cost)
		for _, b := range f.forbidden() {
			bx, by := center(b)
			if abs(x-bx) < 80 && abs(y-by) < 89 {
				blocked = true
			}
		}
		// Red digits or a forbidden product already settle the decision.
		balance := -1
		if !blocked {
			balance = f.number("Balance")
			if balance < 0 {
				break
			}
		}
		if blocked || balance < 50 {
			if k == "ExitShop" {
				return evidence{Box: f.find("Leave"), Value: balance}
			}
			break
		}
		if k == "OpenOffer" && f.hasPrice(cost) {
			s.Cancel = false
			s.Price = 50
			s.Offer = balance
			return evidence{Box: point(x, y+94), Anchor: icons[0], Kind: "Investment", Value: balance}
		}
	}
	return evidence{}
}
func (f *frame) hasPrice(b box) bool {
	return f.read("ShopPrice", box{b[0] - 7, b[1] - 7, b[2] + 14, b[3] + 14}) != nil && f.number("OfferCost", b) == 50
}

// EAB 7d08d2e exploration.py confirms the item, forbidden icons inside the
// dialog and the original price before either paying or dismissing the offer.
func purchaseMismatch(item bool, forbidden []box, red bool, cost, price int) string {
	if !item {
		return "OtherItem"
	}
	for _, b := range forbidden {
		x, y := center(b)
		if x >= 480 && x <= 800 && y >= 300 && y <= 415 {
			return "Forbidden"
		}
	}
	if red {
		return "Unaffordable"
	}
	if cost >= 0 && cost != price {
		return "PriceChanged"
	}
	return ""
}

// EAB node_observer.py shop_price_unaffordable, restricted to this price's
// digits. Red is within 20 degrees of hue zero, S >= 150 and V >= 140.
func (f *frame) redPrice(area box) bool {
	count := 0
	for y := area[1]; y < area[1]+area[3]; y++ {
		for x := area[0]; x < area[0]+area[2]; x++ {
			r, g, b := f.rgb(x, y)
			delta := r - min(g, b)
			if r >= 140 && delta*255 >= 150*r && 3*abs(g-b) <= delta {
				count++
			}
		}
	}
	return count >= max(8, area[2]*area[3]*15/1000)
}
