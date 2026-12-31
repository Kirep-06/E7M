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
	maaregister.OnFrame("ArenaFirstOnly", func(hit func(string) bool) bool { return hit("__ArenaCanFirst") && !hit("__ArenaOtherFirst") })
	maaregister.OnFrame("ArenaSecondOnly", func(hit func(string) bool) bool { return hit("__ArenaCanSecond") && !hit("__ArenaOtherSecond") })
	maaregister.OnFrame("ArenaThirdOnly", func(hit func(string) bool) bool { return hit("__ArenaCanThird") && !hit("__ArenaOtherThird") })
	maaregister.OnFrame("ArenaWeeklyChoice", func(hit func(string) bool) bool {
		return hit("__ScenePrivateArenaWeeklyTitle") && !hit("SceneArenaWeeklyFrame")
	})
	for _, task := range []string{"ArenaNpc", "ArenaPvp"} {
		userlog.RegisterEntry(task+"Start", func() userlog.Reporter { return &battleReport{task: task} }, nil)
	}
	o := &opponents{}
	maaregister.Recognition("ArenaAutoSwitch", &autoSwitch{})
	maaregister.Recognition("ArenaStableNpcList", &stableNPCList{})
	maaregister.Recognition("ArenaNpcTarget", &listTarget{})
	maaregister.Recognition("ArenaRefreshTarget", &listTarget{})
	maaregister.Recognition("ArenaSameOpponents", o)
	maaregister.Recognition("ArenaRosterUnconfirmed", o)
	maaregister.Recognition("ArenaNewOpponents", o)
	if maa.AgentServerAddTaskerSink(o) == 0 {
		log.Error().Msg("竞技场无法监听任务结束，停止注册选人识别")
		return
	}
	if err := maa.AgentServerRegisterCustomRecognition("ArenaObserveSelection", o); err != nil {
		log.Error().Err(err).Msg("竞技场选中状态观察注册失败，禁用玩家选人和挑战")
		return
	}
	maaregister.Recognition("ArenaSelectionAllowed", o)
	maaregister.Recognition("ArenaSelectionRejected", o)
}
