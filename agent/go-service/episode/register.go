// Package episode provides task-local observations for the EP pipeline.
package episode

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Register registers the EP detectors.
func Register() {
	maa.AgentServerRegisterCustomAction("EpisodeResetView", &resetView{})
	maa.AgentServerRegisterCustomRecognition("EpisodeCheckedProgress", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeAutoSwitch", &autoSwitch{})
	maa.AgentServerRegisterCustomRecognition("EpisodeSpeedSwitch", &speedSwitch{})
	motion := &storyMotion{observations: make(map[int64]storyObservation)}
	if maa.AgentServerAddContextSink(motion) == 0 || maa.AgentServerAddTaskerSink(motion) == 0 {
		log.Error().Str("component", "EpisodeStoryMotion").Msg("failed to register story observation sinks")
	} else if err := maa.AgentServerRegisterCustomRecognition("EpisodeStoryMotion", motion); err != nil {
		log.Error().Err(err).Str("component", "EpisodeStoryMotion").Msg("failed to register story motion recognition")
	}
	maa.AgentServerRegisterCustomRecognition("EpisodeSeekUp", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeSeekDown", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeRemember", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeProgress", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeEnough", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeShort", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeWarnOnce", &tracker{})
}
