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
	}
	maaregister.Recognition("EpisodeSeekUp", &tracker{})
	maaregister.Recognition("EpisodeSeekDown", &tracker{})
	maaregister.Recognition("EpisodeRemember", &tracker{})
	maaregister.Recognition("EpisodeProgress", &tracker{})
	maaregister.Recognition("EpisodeEnough", &tracker{})
	maaregister.Recognition("EpisodeShort", &tracker{})
	maaregister.Recognition("EpisodeSubmitExpired", &submission{})
	maaregister.Recognition("EpisodeSubmitStable", &submission{})
}
