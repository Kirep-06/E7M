package forge

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"
)

// Register 注册铁匠铺跨帧识别和画面缓存重置，页面操作与跳转由 Pipeline 执行。
func Register() {
	maaregister.OnFrame("ForgeHomeVisible", func(hit func(string) bool) bool { return !hit("__ForgeRetryOverlay") })
	maaregister.OnFrame("ForgeMissingRequirements", func(hit func(string) bool) bool { return hit("ForgeIncomplete") && !hit("ForgeRequirements") })
	userlog.RegisterEntry("ArtenaForgeStart", func() userlog.Reporter { return &timeReport{} }, nil)
	maaregister.Action("ForgeResetView", &resetView{})
	maaregister.Recognition("ForgeAdvanced", &recognition{})
	maaregister.Recognition("ForgeBelowThreshold", &recognition{})
	maaregister.Recognition("ForgeBoxDue", &recognition{})
	maaregister.Recognition("ForgeCanChallenge", &recognition{})
	maaregister.Recognition("ForgeChecked", &recognition{})
	maaregister.Recognition("ForgeClaimable", &recognition{})
	maaregister.Recognition("ForgeClaimed", &recognition{})
	maaregister.Recognition("ForgeFeverInterval", &recognition{})
	maaregister.Recognition("ForgeFreshHints", &recognition{})
	maaregister.Recognition("ForgeInput", &input{})
	maaregister.Recognition("ForgeLost", &recognition{})
	maaregister.Recognition("ForgeProgress", &recognition{})
	maaregister.Recognition("ForgeSaleDue", &recognition{})
	maaregister.Recognition("ForgeSaleReady", &recognition{})
	maaregister.Recognition("ForgeSameHints", &recognition{})
	maaregister.Recognition("ForgeSamePanel", &recognition{})
	maaregister.Recognition("ForgeSold", &recognition{})
	maaregister.Recognition("ForgeStableCards", &recognition{})
	maaregister.Recognition("ForgeTimeUp", &recognition{})
	maaregister.Recognition("ForgeUpgradeTarget", &recognition{})
}
