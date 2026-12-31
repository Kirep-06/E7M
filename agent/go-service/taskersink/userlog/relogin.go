package userlog

// ReserveRelogin shares one budget across the root execution and its nested tasks.
func ReserveRelogin(id int64) bool {
	active.Lock()
	defer active.Unlock()
	r := active.tasks[id]
	if r == nil {
		return false
	}
	if r.standalone || r.loggingIn {
		return true
	}
	if r.relogins >= 3 {
		return false
	}
	r.loggingIn = true
	r.relogins++
	return true
}

// Navigation, opening a panel and sending an input are not business progress.
func businessProgress(name string) bool {
	switch name {
	case "__SecretShopFresh", "__SecretShopPurchased",
		"__ArenaWon", "__ArenaQuickWon", "__ArenaLost", "EpisodeAdvanced",
		"__ForgeSold", "__ForgeClaimed", "__ForgeFeverStarted", "__ForgeAdvanced", "__ForgeWin", "__ForgeLoss",
		"__SummonLogHero", "__SummonLogArtifact",
		"__ShopEnergyFriendshipReward", "__ShopEnergyConquestReward", "__ShopEnergyCloseReward",
		"__MailboxSettled", "__WorldBossFirstReceipt", "__WorldBossLastReceipt", "__ExploreAgain",
		"__ForestClosePenguin", "__ForestCloseFlower", "__ForestCloseMola",
		"__ForestCareTo1", "__ForestCareTo2", "__ForestCareTo3":
		return true
	}
	return false
}

// LoginEpoch advances on a completed login, never on an ordinary trip home.
func LoginEpoch(id int64) uint64 {
	active.Lock()
	defer active.Unlock()
	if r := active.tasks[id]; r != nil {
		return r.loginEpoch
	}
	return 0
}
