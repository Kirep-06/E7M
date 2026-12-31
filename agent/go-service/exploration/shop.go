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
		if s.Payment || s.Cancel || !f.has("BuyTitle") {
			break
		}
		// A cold dialog is only dismissible. Reject a different item or a red
		// price before reading digits, as in EAB _purchase_future_investment.
		reason, cost := "Resumed", -1
		if s.Price != 0 {
			if !c.Shop || s.Price < 0 || s.Offer < s.Price {
				break
			}
			area := box{680, 489, 48, 34}
			item := len(f.rewardMatches("ShopInvestmentConfirmItem", .1, box{})) > 0
			reason = purchaseMismatch(item, f.forbidden(), f.redPrice(area), cost, s.Price)
			if reason == "" {
				cost = f.shopNumber("PayCost", area)
				if cost < 0 {
					break
				}
				reason = purchaseMismatch(true, nil, false, cost, s.Price)
			}
		}
		if k == "CancelPurchase" && reason != "" {
			return evidence{Box: f.find("BuyCancel"), Kind: reason, Value: cost, Picture: f.sample(box{480, 300, 320, 115})}
		}
		if k == "Buy" && reason == "" && cost == s.Price {
			return evidence{Box: f.find("BuyControl"), Value: cost, Kind: "Investment"}
		}
	case "ClosePurchase":
		if c.Shop && s.Payment && s.Offer >= s.Price && s.Price > 0 && !f.has("Modal") && f.has("EventLootClose") && !f.has("RankResultArrow") {
			p := f.lootPopup(lootClose{})
			if p.Box != (box{}) && len(p.Card.Text) > 0 && len(f.all("ShopName", box{524, 281, 232, 58})) == 1 && s.Results.layer("CloseLoot", false) {
				p.Kind = "Investment"
				p.Value = s.Price
				return p
			}
		}
	case "PurchaseShelf":
		if s.Payment && s.Results.Layers > 0 && f.shopLeave() != (box{}) {
			return mark()
		}
	case "CheckBalance", "ExitBought":
		if !s.Payment || s.Price <= 0 || s.Results.Layers != 0 {
			break
		}
		leave := f.shopLeave()
		if leave == (box{}) {
			break
		}
		if k == "ExitBought" {
			return tap(leave)
		}
		if f.insufficientNotice() {
			break
		}
		if after := f.currencyMask(); currencyMatch(s.Currency, after, true) {
			p := mark()
			p.Digits = after
			return p
		}
	case "OpenOffer", "ExitShop":
		leave := f.shopLeave()
		if leave == (box{}) {
			break
		}
		if f.insufficientNotice() || !c.Shop || s.Price != 0 && s.Cancel {
			if k == "ExitShop" {
				return tap(leave)
			}
			break
		}
		if s.Price == 0 {
			return f.investment(k, s, leave)
		}
	}
	return evidence{}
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
