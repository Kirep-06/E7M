// Package episode provides task-local observations for the EP pipeline.
package episode

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Register registers the EP detectors.
func Register() {
	maaregister.Recognition("EpisodeVideoInput", maa.CustomRecognitionFunc(videoInput))
	maaregister.OnFrame("EpisodeStoryInput", func(hit func(string) bool) bool {
		return hit("EpisodeStoryPrompt") && !hit("EpisodeSettlementVisible") && !hit("__EpisodeBattleOrResult")
	})
	maaregister.OnFrame("EpisodeDialogueOnly", func(hit func(string) bool) bool {
		return !hit("EpisodeStorySkip") && !hit("EpisodeSkipBlocked")
	})
	maaregister.OnFrame("EpisodeSkipInput", func(hit func(string) bool) bool { return !hit("EpisodeSkipBlocked") })
	maaregister.OnFrame("EpisodeGoldResult", func(hit func(string) bool) bool { return !hit("EpisodeAnyMission") && !hit("EpisodeSettlementVisible") })
	maaregister.OnFrame("EpisodeMissionList", func(hit func(string) bool) bool {
		return !hit("EpisodeAlbum") && !hit("EpisodeSettlementVisible") && !hit("InSkippableTutorial")
	})
	maaregister.OnFrame("EpisodeSupportReady", func(hit func(string) bool) bool { return hit("EpisodeSupportTitle") && !hit("EpisodeSupportLoading") })
	maaregister.OnFrame("EpisodeTeamReady", func(hit func(string) bool) bool {
		return !hit("EpisodeEnergyTitle") && !hit("EpisodePowerWarning") && !hit("InBattleTeamWarning")
	})
	maaregister.OnFrame("EpisodeStageComplete", func(hit func(string) bool) bool { return hit("EpisodeClearedMark") && !hit("EpisodeStageLock") })
	maaregister.OnFrame("EpisodeStageLocked", func(hit func(string) bool) bool { return !hit("EpisodeStageCheck") && !hit("EpisodeClearedMark") })
	maaregister.OnFrame("EpisodeStagePlayable", func(hit func(string) bool) bool {
		return !hit("EpisodeStageCheck") && !hit("EpisodeClearedMark") && !hit("EpisodeStageLock")
	})
	maaregister.OnFrame("EpisodeVictoryInput", func(hit func(string) bool) bool { return hit("EpisodeClear") && !hit("EpisodeSettlementVisible") })
	maaregister.OnFrame("EpisodeMvpInput", func(hit func(string) bool) bool {
		return hit("EpisodeMvpLit") && !hit("EpisodeSupporterTitle") && !hit("InBattleFriendshipTitle")
	})
	userlog.RegisterEntry("EpisodePushStart", func() userlog.Reporter { return &stageReport{} }, nil)
	maaregister.Action("EpisodeResetView", &resetView{})
	maaregister.Recognition("EpisodeStarterSkill", &starterSkill{})
	maaregister.Recognition("EpisodeButtonText", &buttonText{})
	maaregister.Recognition("EpisodeClearArea", &clearArea{})
	maaregister.Recognition("EpisodeAutoSwitch", &autoSwitch{})
	maaregister.Recognition("EpisodeSpeedSwitch", &speedSwitch{})
	motion := &storyMotion{observations: make(map[int64]storyObservation)}
	if maa.AgentServerAddContextSink(motion) == 0 || maa.AgentServerAddTaskerSink(motion) == 0 {
		log.Error().Str("component", "EpisodeStoryMotion").Msg("failed to register story observation sinks")
	} else if err := maa.AgentServerRegisterCustomRecognition("EpisodeStoryMotion", motion); err != nil {
		log.Error().Err(err).Str("component", "EpisodeStoryMotion").Msg("failed to register story motion recognition")
	} else {
		maaregister.Recognition("EpisodeVideoMotion", motion)
	}
	maaregister.Recognition("EpisodeSeekUp", &tracker{})
	maaregister.Recognition("EpisodeSeekDown", &tracker{})
	maaregister.Recognition("EpisodeRemember", &tracker{})
	maaregister.Recognition("EpisodeProgress", &tracker{})
	maaregister.Recognition("EpisodeSubmitExpired", &submission{})
	maaregister.Recognition("EpisodeSubmitStable", &submission{})
}
