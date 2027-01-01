// Package arena compares opponent lists without controlling battles.
package arena

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Register registers the list comparison recognizers.
func Register() {
	maaregister.OnFrame("ArenaFriendCurrency", func(hit func(string) bool) bool { return hit("__ArenaFriendSelected") && !hit("__ArenaSkySelected") })
	maaregister.OnFrame("ArenaSkyCurrency", func(hit func(string) bool) bool { return hit("__ArenaSkyOffer") && !hit("__ArenaFriendSelected") })
	maaregister.OnFrame("ArenaIdleList", func(hit func(string) bool) bool { return !hit("__ArenaSelectionVisible") })
	maaregister.OnFrame("ArenaWeeklyChoice", func(hit func(string) bool) bool {
		return hit("__ScenePrivateArenaWeeklyTitle") && !hit("SceneArenaWeeklyFrame")
	})
	for _, task := range []string{"ArenaNpc", "ArenaPvp"} {
		userlog.RegisterEntry(task+"Start", func() userlog.Reporter { return &battleReport{task: task} }, nil)
	}
	o := &opponents{}
	if maa.AgentServerAddTaskerSink(o) == 0 {
		log.Error().Msg("竞技场刷新任务清理注册失败")
	}
	maaregister.Action("ArenaRefreshWatch", maa.CustomActionFunc(o.watch))
	maaregister.Action("ArenaRefreshReceipt", maa.CustomActionFunc(o.receipt))
	maaregister.Recognition("ArenaOpponentAim", o)
	maaregister.Recognition("ArenaRefreshInTime", o)
	maaregister.Recognition("ArenaPvpTab", tabCheck(true))
	maaregister.Recognition("ArenaNpcTab", tabCheck(false))
	maaregister.Recognition("ArenaAutoSwitch", &autoSwitch{})
	maaregister.Recognition("ArenaStableNpcList", &stableNPCList{})
	maaregister.Recognition("ArenaRefreshTarget", o)
	maaregister.Recognition("ArenaNewOpponents", o)
}
