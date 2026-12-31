package repeataction

import (
	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

func Register() {
	maaregister.OnFrame("BusinessInputClear", func(hit func(string) bool) bool { return !hit("InBusinessInputBlocked") && !hit("InSceneOverlay") })
	maaregister.OnFrame("SceneGeneralNotice", func(hit func(string) bool) bool { return !hit("__ScenePrivateSpecificNotice") })
	maaregister.OnFrame("SceneHomeLoading", func(hit func(string) bool) bool { return !hit("InHomeArrived") && !hit("InSceneOverlay") })
	maaregister.OnFrame("SceneEpisodeClear", func(hit func(string) bool) bool {
		return !hit("InSceneOverlay") && !hit("InBusinessInputBlocked") && !hit("InSkippableTutorial")
	})
	if maa.AgentServerAddContextSink(recogtarget.Rounds) == 0 || maa.AgentServerAddTaskerSink(recogtarget.Rounds) == 0 {
		log.Error().Msg("注册候选列表事件失败，无法复核输入")
	}
	maaregister.Recognition("BattleAutoConfirmed", &battleauto.Confirmed{})
	maaregister.Recognition("SceneNoticeStable", &sceneNoticeStable{})
	maaregister.Action("StartupWait", &startupWait{})
	maaregister.Action("BusinessRelogin", &businessRelogin{})
	maaregister.Action("NetworkRecovered", &networkRecovered{})
	maaregister.Action("SceneInput", &SceneInput{})
	maaregister.Action("RepeatUntilFoundAction", &RepeatUntilFoundAction{})
	maaregister.Action("RepeatUntilNotFoundAction", &RepeatUntilNotFoundAction{})
}
