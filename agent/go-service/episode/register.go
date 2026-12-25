// Package episode provides task-local observations for the EP pipeline.
package episode

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register registers the EP detectors.
func Register() {
	maa.AgentServerRegisterCustomAction("EpisodeResetView", &resetView{})
	maa.AgentServerRegisterCustomRecognition("EpisodeCheckedProgress", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeAutoSwitch", &autoSwitch{})
	maa.AgentServerRegisterCustomRecognition("EpisodeSpeedSwitch", &speedSwitch{})
	maa.AgentServerRegisterCustomRecognition("EpisodeStoryMotion", &storyMotion{})
	maa.AgentServerRegisterCustomRecognition("EpisodeSeekUp", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeSeekDown", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeRemember", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeProgress", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeEnough", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeShort", &tracker{})
	maa.AgentServerRegisterCustomRecognition("EpisodeWarnOnce", &tracker{})
}
