package daily

import "e7m/agent/go-service/pkg/maaregister"

// Register 注册只读判据，不执行记名或调量动作。
func Register() {
	maaregister.OnFrame("SummonHeroResult", func(hit func(string) bool) bool { return !hit("__SummonVoice") })
	maaregister.OnFrame("SummonTabMissing", func(hit func(string) bool) bool {
		return !hit("__SummonTab") && !hit("__SummonSelected")
	})
	maaregister.OnFrame("SummonFreeSingle", func(hit func(string) bool) bool { return hit("__SummonFreeLabel") && !hit("__SummonDrawBlocked") })
	maaregister.OnFrame("ForestFinished", func(hit func(string) bool) bool { return !hit("__ForestPending") })
	maaregister.OnFrame("ForestMolaAvailable", func(hit func(string) bool) bool {
		return !hit("__ForestMolaRestText") && !hit("__ForestReceiptVisible")
	})
	maaregister.OnFrame("ForestCareCooling", func(hit func(string) bool) bool { return !hit("__ForestCareGreen") && !hit("__ForestReceiptVisible") })
	maaregister.OnFrame("MailboxSettled", func(hit func(string) bool) bool { return !hit("__MailboxClaimTransition") })
	maaregister.OnFrame("ShopEnergyFreeOffer", func(hit func(string) bool) bool {
		return !hit("__ShopEnergyReward") && !hit("__ShopEnergyFreeSoldSource")
	})
	maaregister.Recognition("SummonSameHero", &summonResult{voice: true})
	maaregister.Recognition("SummonSameResult", &summonResult{})
	maaregister.Recognition("ShopEnergyAfterPlus", &quantity{prior: "__ShopEnergyPlus"})
	maaregister.Recognition("ShopEnergyAfterMax", &quantity{prior: "__ShopEnergyMax"})
}

type summonResult struct{ voice bool }
type quantity struct{ prior string }
