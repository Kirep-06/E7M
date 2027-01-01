package repeataction

import (
	"time"

	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/pkg/recogtarget"
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

func Register() {
	maaregister.Recognition("SceneHome", &sceneHome{})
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
	maaregister.Action("HomeBack", maa.CustomActionFunc(homeBack))
	maaregister.Action("ObserveUnknown", &observeUnknown{})
	maaregister.Action("CheckRecoveryDeadline", maa.CustomActionFunc(func(ctx *maa.Context, arg *maa.CustomActionArg) bool {
		if arg == nil || ctx == nil {
			return false
		}
		if active, ok := homeLoading(ctx); active {
			return ok
		}
		if userlog.RecoveryExpired(arg.TaskID, time.Now()) {
			log.Warn().Str("stage", arg.CurrentTaskName).Msg("加载期间恢复时限耗尽")
			return false
		}
		return true
	}))
	maaregister.Action("StartupWait", &startupWait{})
	maaregister.Action("BusinessRelogin", &businessRelogin{})
	maaregister.Action("NetworkRecovered", &networkRecovered{})
	maaregister.Action("SceneInput", &SceneInput{})
	maaregister.Action("RepeatUntilFoundAction", &RepeatUntilFoundAction{})
	maaregister.Action("RepeatUntilNotFoundAction", &RepeatUntilNotFoundAction{})
}
