package repeataction

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

func Register() {
	if maa.AgentServerAddContextSink(recogtarget.Rounds) == 0 || maa.AgentServerAddTaskerSink(recogtarget.Rounds) == 0 {
		log.Error().Msg("注册候选列表事件失败，无法复核输入")
	} else {
		maaregister.Recognition("VerifyTarget", &verifyTarget{})
		maaregister.Recognition("VerifyRound", &verifyRound{})
	}
	maaregister.Recognition("SceneNoticeStable", &sceneNoticeStable{})
	maaregister.Action("StartupWait", &startupWait{})
	maaregister.Action("NetworkRecovered", &networkRecovered{})
	maaregister.Action("SceneInput", &SceneInput{})
	maaregister.Action("RepeatUntilFoundAction", &RepeatUntilFoundAction{})
	maaregister.Action("RepeatUntilNotFoundAction", &RepeatUntilNotFoundAction{})
}
