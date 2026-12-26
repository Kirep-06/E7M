package forge

import (
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Register 注册铁匠铺跨帧识别和画面缓存重置，页面操作与跳转由 Pipeline 执行。
func Register() {
	userlog.RegisterEntry("ArtenaForgeStart", func() userlog.Reporter { return &timeReport{} }, nil)
	maa.AgentServerRegisterCustomAction("ForgeResetView", &resetView{})
	maa.AgentServerRegisterCustomRecognition("ForgeAdvanced", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeBelowThreshold", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeBoxDue", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeCanChallenge", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeChecked", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeClaimable", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeClaimed", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeFeverInterval", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeFreshHints", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeLost", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeProgress", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeSaleDue", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeSold", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeStableCards", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeTimeUp", &recognition{})
	maa.AgentServerRegisterCustomRecognition("ForgeUpgradeTarget", &recognition{})
}
